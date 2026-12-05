"""Lưu bài ĐÃ ĐĂNG lên kho crm-luu-tru, mã hóa MYE1 (ADR 0037, spd/docs/40 mục 3; câu 5 và câu 8 ngày 26/11/2026).

- "Đã đăng" = có ít nhất một nền tảng `Đăng thành công` THẬT: không tính Chế độ thử (mã bài `dryrun-…`), không tính
  bài nháp trên website (`wp_draft`, ADR 0036). Bài Nháp, Chờ duyệt, Đã lên lịch, Đã hủy chưa đăng không bao giờ được lưu.
- Mỗi lần lưu là một phiên bản (`Omni Content Archive`): JSON gồm nội dung chữ, tiêu đề, chiến dịch, kênh, thời điểm
  đăng, mã và link bài trên từng nền tảng, người soạn, người duyệt, danh sách tệp; và mỗi tệp (ảnh, video, PDF...) một
  bản mã riêng. JSON cũng mã hóa, chứa khóa object của các tệp, nên chỉ cần khóa chủ là đọc lại được cả bài.
- Sửa bài sau khi đăng (nội dung, tệp, thêm nền tảng, link bài mới) thì dấu nội dung đổi: thêm phiên bản mới. Số liệu
  (tiếp cận, lượt thích...) không tính vào dấu, đổi số liệu không thêm phiên bản.
- Kích hoạt: `on_update` của Omni Content Item (bộ đăng bài lưu bài sau mỗi lần đăng) và job 10 phút `quet` (bắt các
  lần đăng không lưu bài, lượt MinIO lỗi, thay đổi ghi thẳng vào DB). Tệp lớn hơn 25 MB hay loại không cho phép thì
  ghi "Bỏ qua" kèm lý do trong JSON (bản gốc vẫn ở crm-media / đĩa CRM).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, now_datetime

from omni_crm.kho_tep import cau_hinh, chinh_sach, kho
from omni_crm.marketing import rules

ITEM = "Omni Content Item"
TARGET = "Omni Content Target"
ARCHIVE = "Omni Content Archive"
SETTINGS = "Omni Kho Tep Settings"
DA_LUU, CHO_LUU, BO_QUA = "Đã lưu", "Chờ lưu", "Bỏ qua"
DINH_DANG = "omni-bai-da-dang/1"
KHONG_CONG_KHAI = {"wp_draft"}  # nền tảng thành công nhưng bài chưa công khai (nháp WordPress, ADR 0036)
LO_QUET = 50


def bat() -> bool:
	row = frappe.db.sql(
		"select value from `tabSingles` where doctype=%s and field='luu_bai_bat'", (SETTINGS,)
	)
	return bool(row and cint(row[0][0]))


def _str(v) -> str:
	return "" if v is None else str(v)


# ---------------------------------------------------------------- bài đã đăng


def nen_tang_da_dang(item: str) -> list:
	rows = frappe.get_all(
		TARGET,
		filters={"content_item": item, "status": rules.T_SUCCESS},
		fields=[
			"name",
			"platform",
			"channel_account",
			"post_format",
			"external_post_id",
			"permalink",
			"published_at",
			"tracking_url",
			"modified",
		],
		order_by="published_at asc, name asc",
	)
	return [
		r
		for r in rows
		if r.post_format not in KHONG_CONG_KHAI and not _str(r.external_post_id).startswith("dryrun-")
	]


def da_dang(item: str) -> bool:
	return bool(nen_tang_da_dang(item))


def _tep_cua_bai(doc) -> list[dict]:
	"""(vai trò, File) của mọi tệp thuộc bài: ảnh chính, ảnh thêm, video, tài liệu PDF, tệp ở thanh Đính kèm."""
	refs: list[tuple[str, str]] = []
	if doc.media:
		refs.append(("anh_chinh", doc.media))
	refs += [("anh_them", m.image) for m in doc.get("media_items") or [] if m.image]
	for field, vai in (("video", "video"), ("document", "tai_lieu")):
		if doc.get(field):
			refs.append((vai, doc.get(field)))
	out, seen = [], set()
	for vai, url in refs:
		row = frappe.db.get_value(
			"File",
			{"file_url": url, "is_folder": 0},
			["name", "file_name", "file_size", "is_private"],
			as_dict=True,
			order_by="creation asc",
		)
		key = row.name if row else url
		if key in seen:
			continue
		seen.add(key)
		out.append(
			{
				"vai_tro": vai,
				"file": row.name if row else "",
				"ten_tep": (row.file_name if row else url.rsplit("/", 1)[-1]),
				"co": cint(row.file_size) if row else 0,
			}
		)
	for f in frappe.get_all(
		"File",
		filters={"attached_to_doctype": ITEM, "attached_to_name": doc.name, "is_folder": 0},
		fields=["name", "file_name", "file_size", "is_private"],
		order_by="creation asc",
	):
		if f.name in seen:
			continue
		seen.add(f.name)
		out.append({"vai_tro": "dinh_kem", "file": f.name, "ten_tep": f.file_name, "co": cint(f.file_size)})
	return out


def ban_chup(item: str) -> dict[str, Any] | None:
	"""Bản chụp bài (chưa có khóa object của tệp). None nếu bài chưa đăng thật."""
	targets = nen_tang_da_dang(item)
	if not targets:
		return None
	doc = frappe.get_doc(ITEM, item)
	camp = (
		frappe.db.get_value(
			"Omni Campaign", doc.campaign, ["name", "campaign_name", "utm_campaign"], as_dict=True
		)
		or {}
	)
	kenh = {}
	for t in targets:
		if t.channel_account and t.channel_account not in kenh:
			kenh[t.channel_account] = (
				frappe.db.get_value("Omni Channel", t.channel_account, "channel_name") or t.channel_account
			)
	return {
		"dinh_dang": DINH_DANG,
		"bai": {
			"ma": doc.name,
			"tieu_de": doc.title or "",
			"noi_dung": doc.caption or "",
			"chien_dich": {
				"ma": _str(camp.get("name")),
				"ten": _str(camp.get("campaign_name")),
				"utm_campaign": _str(camp.get("utm_campaign")),
			},
			"tru_cot": doc.get("pillar") or "",
			"giai_doan_pheu": doc.get("funnel_stage") or "",
			"trang_dich": doc.get("landing_page") or "",
			"ma_bai_utm": doc.get("utm_content") or "",
			"nguoi_soan": doc.owner,
			"tao_luc": _str(doc.creation),
			"nguoi_duyet": doc.get("approved_by") or "",
			"duyet_luc": _str(doc.get("approved_at")),
			"trang_thai": doc.status,
		},
		"dang_tren": [
			{
				"nen_tang": t.platform,
				"kenh": kenh.get(t.channel_account, t.channel_account or ""),
				"dinh_dang": t.post_format,
				"ma_bai_tren_nen_tang": t.external_post_id or "",
				"link": t.permalink or "",
				"dang_luc": _str(t.published_at),
				"link_theo_doi": t.tracking_url or "",
			}
			for t in targets
		],
		"tep": _tep_cua_bai(doc),
	}


def dau_noi_dung(snap: dict) -> str:
	"""Dấu của phần nội dung (không có trạng thái bài, không có khóa object): đổi thì thêm phiên bản."""
	core = {
		"bai": {k: v for k, v in snap["bai"].items() if k != "trang_thai"},
		"dang_tren": snap["dang_tren"],
		"tep": [{k: t.get(k) for k in ("vai_tro", "file", "ten_tep", "co")} for t in snap["tep"]],
	}
	return hashlib.sha256(json.dumps(core, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _hmac_tep(noi_dung: bytes) -> str:
	"""Dấu nội dung tệp để không lưu lại tệp không đổi giữa hai phiên bản. HMAC bằng khóa dẫn từ khóa chủ (spd/docs/29
	quy tắc 3): chỉ nằm trong CSDL CRM, không trên MinIO."""
	cfg = cau_hinh.doc()
	k = hmac.new(cfg.kek, b"omni-luu-bai:dau-tep", hashlib.sha256).digest()
	return hmac.new(k, noi_dung, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- lưu


def _ban_cuoi(item: str):
	rows = frappe.get_all(
		ARCHIVE,
		filters={"content_item": item},
		fields=["name", "phien_ban", "trang_thai", "dau_van_tay", "luu_luc"],
		order_by="phien_ban desc",
		limit=1,
	)
	return rows[0] if rows else None


def luu_bai(item: str, ly_do: str = "Đăng thành công") -> str | None:
	"""Lưu (hoặc lưu tiếp) bản mới nhất của bài nếu bài đã đăng thật và nội dung khác bản trước; trả tên bản lưu."""
	if not bat() or not frappe.db.exists(ITEM, item):
		return None
	snap = ban_chup(item)
	if not snap:
		return None
	dau = dau_noi_dung(snap)
	cuoi = _ban_cuoi(item)
	if cuoi and cuoi.dau_van_tay == dau:
		if cuoi.trang_thai == DA_LUU:
			return None
		_day_len(cuoi.name)
		return cuoi.name
	doc = frappe.get_doc(
		{
			"doctype": ARCHIVE,
			"content_item": item,
			"campaign": snap["bai"]["chien_dich"]["ma"] or None,
			"title": (snap["bai"]["tieu_de"] or item)[:140],
			"phien_ban": (cint(cuoi.phien_ban) if cuoi else 0) + 1,
			"trang_thai": CHO_LUU,
			"ly_do": "Sửa hoặc đăng thêm sau khi đăng" if cuoi else ly_do,
			"dau_van_tay": dau,
			"noi_dung_json": json.dumps(snap, ensure_ascii=False, indent=1),
			"tep": [{**t, "trang_thai": CHO_LUU} for t in snap["tep"]],
		}
	)
	doc.insert(ignore_permissions=True)
	frappe.db.commit()
	_day_len(doc.name)
	return doc.name


def _tep_cu(file_name: str, dau: str) -> dict | None:
	"""Bản mã của đúng tệp này (cùng File, cùng nội dung) trong một phiên bản trước: dùng lại, không ghi lần nữa."""
	rows = frappe.get_all(
		"Omni Content Archive File",
		filters={"parenttype": ARCHIVE, "file": file_name, "dau_van_tay": dau, "trang_thai": DA_LUU},
		fields=["object_key", "kid"],
		limit=1,
	)
	return rows[0] if rows else None


def _luu_mot_tep(row) -> None:
	from omni_crm.marketing import s3_media

	if not row.file or not frappe.db.exists("File", row.file):
		row.update({"trang_thai": BO_QUA, "ly_do": _("không còn tệp trong CRM")})
		return
	f = frappe.get_doc("File", row.file)
	if cint(f.file_size) > chinh_sach.TOI_DA:
		row.update({"trang_thai": BO_QUA, "ly_do": _("lớn hơn 25 MB, bản gốc ở kho ảnh/máy CRM")})
		return
	try:
		noi_dung = (
			s3_media.file_content(f) if not f.get("file_url", "").startswith("/kho-tep/") else f.get_content()
		)
	except Exception as e:
		if isinstance(e, kho.KhoLoi | s3_media.S3Error):
			raise
		row.update({"trang_thai": BO_QUA, "ly_do": _("không đọc được tệp ({0})").format(type(e).__name__)})
		return
	if isinstance(noi_dung, str):
		noi_dung = noi_dung.encode()
	kq = chinh_sach.kiem(row.ten_tep or f.file_name, noi_dung)
	if not kq.ok:
		row.update({"trang_thai": BO_QUA, "ly_do": kq.ly_do[:140]})
		return
	dau = _hmac_tep(noi_dung)
	cu = _tep_cu(row.file, dau)
	if cu:
		row.update(
			{
				"trang_thai": DA_LUU,
				"object_key": cu.object_key,
				"kid": cu.kid,
				"dau_van_tay": dau,
				"loai": kq.loai,
				"canh_bao": kq.canh_bao or "",
				"co": len(noi_dung),
				"ly_do": kq.ly_do if kq.canh_bao else "",
			}
		)
		return
	key = kho.khoa_moi()
	blob, kid = kho.ma_hoa(noi_dung, key)
	kho.put(kho.LUU_TRU, key, blob)
	row.update(
		{
			"trang_thai": DA_LUU,
			"object_key": key,
			"kid": kid,
			"dau_van_tay": dau,
			"loai": kq.loai,
			"canh_bao": kq.canh_bao or "",
			"co": len(noi_dung),
			"ly_do": kq.ly_do if kq.canh_bao else "",
		}
	)


def _day_len(name: str) -> bool:
	"""Ghi tệp còn chờ và JSON của một bản lưu lên kho. MinIO lỗi thì để Chờ lưu (job 10 phút thử lại)."""
	from omni_crm.marketing import s3_media

	doc = frappe.get_doc(ARCHIVE, name)
	try:
		for row in doc.tep:
			if row.trang_thai == CHO_LUU:
				_luu_mot_tep(row)
				row.db_update()  # ghi tiến độ từng tệp: lượt sau không ghi lại tệp đã lên kho
				frappe.db.commit()
		snap = json.loads(doc.noi_dung_json or "{}")
		snap["phien_ban"] = doc.phien_ban
		snap["luu_luc"] = _str(now_datetime())
		snap["ly_do"] = doc.ly_do
		snap["site"] = frappe.local.site
		snap["tep"] = [
			{
				"vai_tro": r.vai_tro,
				"file": r.file,
				"ten_tep": r.ten_tep,
				"loai": r.loai or "",
				"canh_bao": r.canh_bao or "",
				"co": cint(r.co),
				"trang_thai": r.trang_thai,
				"ly_do": r.ly_do or "",
				"khoa_object": r.object_key or "",
				"kid": r.kid or "",
			}
			for r in doc.tep
		]
		body = json.dumps(snap, ensure_ascii=False, indent=1).encode("utf-8")
		key = doc.object_key or kho.khoa_moi()
		blob, kid = kho.ma_hoa(body, key)
		kho.put(kho.LUU_TRU, key, blob)
	except (kho.KhoLoi, s3_media.S3Error, cau_hinh.CauHinhLoi) as e:
		frappe.db.rollback()
		frappe.db.set_value(ARCHIVE, name, "loi_gan_nhat", str(e)[:500], update_modified=False)
		frappe.db.commit()
		return False
	doc.update(
		{
			"trang_thai": DA_LUU,
			"object_key": key,
			"kid": kid,
			"co_json": len(body),
			"luu_luc": now_datetime(),
			"so_tep": sum(1 for r in doc.tep if r.trang_thai == DA_LUU),
			"so_tep_bo_qua": sum(1 for r in doc.tep if r.trang_thai == BO_QUA),
			"loi_gan_nhat": "",
			"noi_dung_json": body.decode("utf-8"),
		}
	)
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()
	return True


# ---------------------------------------------------------------- hook, job, chép bù


def on_item_update(doc, method=None) -> None:
	"""Hook `on_update` của Omni Content Item: bài có nền tảng đăng thành công thì xếp hàng lưu (sau khi DB ghi)."""
	if not bat():
		return
	if not frappe.db.exists(TARGET, {"content_item": doc.name, "status": rules.T_SUCCESS}):
		return
	frappe.enqueue(
		"omni_crm.kho_tep.luu_bai.luu_bai",
		queue="long",
		job_id=f"oc-luu-bai-{doc.name}",
		deduplicate=True,
		enqueue_after_commit=True,
		item=doc.name,
	)


def quet(limit: int = LO_QUET) -> dict:
	"""Job 10 phút: bài đã đăng chưa có bản lưu, có thay đổi sau bản cuối, hoặc bản cuối còn Chờ lưu."""
	out = {"xet": 0, "luu": 0}
	if not bat():
		return out
	items = frappe.db.sql(
		"""select t.content_item, max(t.modified) as tm, max(i.modified) as im
		from `tabOmni Content Target` t join `tabOmni Content Item` i on i.name = t.content_item
		where t.status = %s and coalesce(t.external_post_id, '') not like 'dryrun-%%'
		group by t.content_item order by max(t.modified) desc""",
		(rules.T_SUCCESS,),
		as_dict=True,
	)
	for row in items:
		if out["xet"] >= cint(limit):
			break
		cuoi = _ban_cuoi(row.content_item)
		if cuoi and cuoi.trang_thai == DA_LUU and cuoi.luu_luc:
			moc = get_datetime(cuoi.luu_luc)
			if get_datetime(row.tm) <= moc and get_datetime(row.im) <= moc:
				continue
		out["xet"] += 1
		try:
			if luu_bai(row.content_item):
				out["luu"] += 1
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="Omni: chưa lưu được bài đã đăng", message=f"item={row.content_item}")
	return out


def chep_bu(dry_run: int | bool = 1, limit: int = 0) -> dict:
	"""Lưu bù các bài đã đăng trước khi bật tính năng. Mặc định chỉ liệt kê.
	`bench --site miyano execute omni_crm.kho_tep.luu_bai.chep_bu`, rồi `--kwargs "{'dry_run': 0}"`."""
	names = [
		r[0]
		for r in frappe.db.sql(
			"""select distinct content_item from `tabOmni Content Target`
			where status=%s and coalesce(external_post_id,'') not like 'dryrun-%%'""",
			(rules.T_SUCCESS,),
		)
	]
	chua = [n for n in names if da_dang(n) and not _ban_cuoi(n)]
	out = {
		"chay_thu": bool(cint(dry_run)),
		"bai_da_dang": len(names),
		"chua_luu": len(chua),
		"bai": chua[:50],
		"da_luu": 0,
		"loi": [],
	}
	if cint(dry_run):
		return out
	if not bat():
		frappe.throw(_('Bật "Lưu bài đã đăng lên kho" trong Omni Kho Tep Settings trước khi chép bù'))
	for n in chua[: cint(limit) or None]:
		try:
			if luu_bai(n, "Chép bù"):
				out["da_luu"] += 1
		except Exception as e:
			frappe.db.rollback()
			out["loi"].append(f"{n}: {type(e).__name__}")
	return out


def doc_ban_luu(name: str) -> dict:
	"""Tải JSON của bản lưu từ MinIO và giải mã; ném GiaiMaLoi / KhoLoi."""
	key = frappe.db.get_value(ARCHIVE, name, "object_key")
	if not key:
		raise kho.KhoLoi(_("Bản lưu chưa lên kho"))
	return json.loads(kho.giai_ma(kho.get(kho.LUU_TRU, key), key).decode("utf-8"))


def dem() -> dict:
	return {
		"ban_luu": frappe.db.count(ARCHIVE),
		"cho_luu": frappe.db.count(ARCHIVE, {"trang_thai": CHO_LUU}),
		"bai_da_luu": len(frappe.get_all(ARCHIVE, distinct=True, pluck="content_item")),
	}
