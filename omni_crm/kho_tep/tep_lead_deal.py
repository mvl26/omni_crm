"""Tệp đính kèm CRM Lead / CRM Deal trong kho crm-files, mã hóa MYE1, không ghi đĩa site (ADR 0037, spd/docs/40).

Tệp nào đi kho (`nhan_tep_moi`): công tắc `tep_bat` bật, tệp gắn vào CRM Lead hoặc CRM Deal, tải lên qua
`upload_file` có trường `folder`. Các ô tải lên của Frappe và Frappe CRM luôn gửi `folder` (ô Đính kèm /crm, thư,
ghi chú, thanh Đính kèm của Desk). Tab Messenger/Zalo của omni_crm tự gọi `upload_file` KHÔNG có `folder`: tệp đó
ở lại đĩa như cũ, vì bộ gửi Messenger/Zalo (`media_out._lead_file`, `voice_to_mp3`) đọc thẳng tệp trên đĩa và chỉ nhận
đường /private/files/. Ảnh đại diện Lead (ô `image`) và tệp do mã tạo (chuyển tiếp, ghi âm MP3) cũng ở lại đĩa.

Đường tệp trong CRM: `/kho-tep/<mã>` (`File.file_url`). Mở tệp đi qua `KhoTepRenderer`: phải đăng nhập, phải đọc được
tài liệu mà một File có đường này gắn vào (Lead, Deal, thư, ghi chú), rồi mới giải mã. Không có URL ký sẵn.

Bản thứ hai (`giu_ban_ma_tren_may`): một bản mã ở LOCAL_DIR của crm.conf (ngoài thư mục site, nginx không phát). Đọc tệp
dùng bản này trước, hỏng hay thiếu thì đọc MinIO. MinIO ngừng lúc tải lên thì tệp vẫn nhận, job 10 phút đẩy bù.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime
from frappe.website.page_renderers.base_renderer import BaseRenderer
from werkzeug.wrappers import Response

from omni_crm.kho_tep import cau_hinh, chinh_sach, kho

DOCTYPES = ("CRM Lead", "CRM Deal")
SETTINGS = "Omni Kho Tep Settings"
KHO = "Omni Kho Tep"
ROUTE = "kho-tep"
PREFIX = f"/{ROUTE}/"
DANG_DUNG, DA_XOA, DA_KEO_VE = "Đang dùng", "Đã xóa", "Đã kéo về"
UPLOAD_PATHS = (
	"/api/method/upload_file",
	"/api/method/frappe.handler.upload_file",
	"/api/v2/method/upload_file",
)
VOICE_PREFIX = "ghi-am-"  # bản ghi âm tab Messenger tải lên (đổi MP3 bằng ffmpeg đọc từ đĩa)
_ID_RE = re.compile(rf"^/?{ROUTE}/(kt[0-9a-f]{{32}})$")
THUNG_RAC_NGAY = 30


class KhoTepLoi(frappe.ValidationError):
	"""Không lưu/đọc được tệp trong kho (câu tiếng Việt cho người dùng)."""


# ---------------------------------------------------------------- thiết lập


def _cai(field: str, mac_dinh: int) -> int:
	row = frappe.db.sql("select value from `tabSingles` where doctype=%s and field=%s", (SETTINGS, field))
	if not row or row[0][0] in (None, ""):
		return mac_dinh
	return cint(row[0][0])


def bat() -> bool:
	return bool(_cai("tep_bat", 0))


def giu_ban_ma() -> bool:
	return bool(_cai("giu_ban_ma_tren_may", 1))


def mo_pdf() -> bool:
	return bool(_cai("mo_pdf_tren_trinh_duyet", 1))


# ---------------------------------------------------------------- nhận diện


def la_kho(url: str | None) -> bool:
	return str(url or "").startswith(PREFIX)


def ma_tu_url(url: str | None) -> str | None:
	m = _ID_RE.match(str(url or "").strip())
	return m.group(1) if m else None


def _tai_len_tu_o_dinh_kem() -> bool:
	"""Đang trong lượt `upload_file` của ô tải lên Frappe/Frappe CRM (có `folder`), không phải tab Messenger/Zalo."""
	req = getattr(frappe.local, "request", None)
	if req is None:
		return False
	path = str(getattr(req, "path", "") or "").rstrip("/")
	return path in UPLOAD_PATHS and "folder" in (frappe.form_dict or {})


def la_tep_dinh_kem_lead_deal(file_doc) -> bool:
	"""File mới do người dùng đính kèm Lead/Deal bằng ô tải lên của CRM/Desk (chưa xét công tắc)."""
	return bool(
		not file_doc.is_folder
		and file_doc.attached_to_doctype in DOCTYPES
		and file_doc.attached_to_name
		and (file_doc.attached_to_field or "") != "image"
		and not str(file_doc.file_name or "").startswith(VOICE_PREFIX)
		and not file_doc.file_url
		and _tai_len_tu_o_dinh_kem()
	)


def nhan_tep_moi(file_doc) -> bool:
	"""File mới này đi kho mã hóa thay vì ghi đĩa."""
	return bat() and la_tep_dinh_kem_lead_deal(file_doc)


# ---------------------------------------------------------------- bản mã trên máy


def _local_path(cfg, key: str, rac: bool = False) -> str:
	base = os.path.realpath(cfg.local_dir)
	path = os.path.realpath(os.path.join(base, "da-xoa" if rac else "crm-files", *key.split("/")))
	if not path.startswith(base + os.sep):
		raise KhoTepLoi(_("Khóa object không hợp lệ"))
	return path


def _ghi_local(cfg, key: str, blob: bytes) -> str:
	path = _local_path(cfg, key)
	os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
	tmp = f"{path}.{secrets.token_hex(4)}.tmp"
	fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
	try:
		with os.fdopen(fd, "wb") as fh:
			fh.write(blob)
			fh.flush()
			os.fsync(fh.fileno())
		os.replace(tmp, path)
	except BaseException:
		_xoa_quiet(tmp)
		raise
	return path


def _xoa_quiet(path: str) -> None:
	try:
		os.remove(path)
	except OSError:
		pass


def _doc_local(cfg, key: str) -> bytes | None:
	try:
		with open(_local_path(cfg, key), "rb") as fh:
			return fh.read()
	except OSError:
		return None


# ---------------------------------------------------------------- lưu


def _luu_noi_dung(
	ref_doctype: str, ref_name: str, ten_tep: str, noi_dung: bytes, loai: str, canh_bao: str | None = None
) -> str:
	"""Mã hóa, ghi bản trên máy (nếu bật) và MinIO, tạo dòng Omni Kho Tep; trả đường /kho-tep/<mã>.
	Giao dịch bị hủy thì tự xóa bản mã đã ghi. Ném KhoTepLoi khi không lưu được ở đâu cả."""
	try:
		cfg = cau_hinh.doc()
	except cau_hinh.CauHinhLoi as e:
		raise KhoTepLoi(_("Kho tệp chưa sẵn sàng: {0}").format(e)) from None
	ma = f"kt{secrets.token_hex(16)}"
	key = kho.khoa_moi()
	blob, kid = kho.ma_hoa(noi_dung, key)
	local = None
	if giu_ban_ma():
		try:
			local = _ghi_local(cfg, key, blob)
		except OSError as e:
			frappe.log_error(
				title="Omni: không ghi được bản mã tệp Lead/Deal trên máy", message=f"{ma} {type(e).__name__}"
			)
	tren_minio = 0
	loi = ""
	try:
		kho.put(kho.FILES, key, blob)
		tren_minio = 1
	except kho.KhoLoi as e:
		loi = str(e)
		if not local:
			raise KhoTepLoi(_("{0}. Tệp chưa được lưu, thử lại sau.").format(e)) from None

	def don_khi_huy():
		if local:
			_xoa_quiet(local)
		if tren_minio:
			try:
				kho.delete(kho.FILES, key)
			except kho.KhoLoi:
				pass

	frappe.db.after_rollback.add(don_khi_huy)
	frappe.get_doc(
		{
			"doctype": KHO,
			"ref_doctype": ref_doctype,
			"ref_name": ref_name,
			"ten_tep": (ten_tep or "")[:140],
			"loai": loai,
			"canh_bao": canh_bao or "",
			"co": len(noi_dung),
			"trang_thai": DANG_DUNG,
			"tren_minio": tren_minio,
			"ban_tren_may": 1 if local else 0,
			"object_key": key,
			"kid": kid,
			"loi_gan_nhat": loi,
		}
	).insert(set_name=ma, ignore_permissions=True)
	if not tren_minio:
		frappe.msgprint(
			_("{0}. Tệp đã lưu (mã hóa) trên máy chủ CRM, sẽ tự đẩy lên kho trong vòng 10 phút.").format(loi),
			indicator="orange",
			alert=True,
		)
	return f"{PREFIX}{ma}"


def kiem_loai(ten_tep: str, noi_dung: bytes | str) -> chinh_sach.KetQua:
	"""Phân loại tệp (không chặn theo loại, người phụ trách chốt 26/11/2026); chỉ từ chối tệp rỗng, quá 25 MB, hỏng."""
	kq = chinh_sach.kiem(ten_tep, noi_dung, cho_xml=False)
	if not kq.ok:
		frappe.throw(_(kq.ly_do), title=_("Không nhận tệp này"))
	return kq


def luu(file_doc, noi_dung: bytes | str) -> str:
	"""Gọi từ `OmniKhoFile.save_file_on_filesystem` cho tệp mới của Lead/Deal; trả đường /kho-tep/<mã>."""
	if isinstance(noi_dung, str):
		noi_dung = noi_dung.encode("utf-8")
	kq = kiem_loai(file_doc.file_name, noi_dung)
	return _luu_noi_dung(
		file_doc.attached_to_doctype,
		file_doc.attached_to_name,
		file_doc.file_name,
		noi_dung,
		kq.loai,
		kq.canh_bao,
	)


# ---------------------------------------------------------------- đọc


def _ban_ghi(ma: str):
	return frappe.db.get_value(
		KHO,
		ma,
		[
			"name",
			"object_key",
			"trang_thai",
			"tren_minio",
			"ban_tren_may",
			"ten_tep",
			"loai",
			"canh_bao",
			"ref_doctype",
			"ref_name",
		],
		as_dict=True,
	)


def doc_noi_dung(url: str) -> bytes:
	"""Nội dung gốc của tệp /kho-tep/<mã>. Bản trên máy trước, rồi MinIO; bản nào giải lỗi thì ghi Error Log và thử bản
	kia; cả hai lỗi thì ném KhoTepLoi "Tệp bị hỏng hoặc không đọc được" (không trả byte nào)."""
	ma = ma_tu_url(url)
	rec = _ban_ghi(ma) if ma else None
	if not rec or rec.trang_thai not in (DANG_DUNG,):
		raise KhoTepLoi(_("Tệp không còn trong kho"))
	cfg = cau_hinh.doc()
	loi = []
	local = _doc_local(cfg, rec.object_key) if rec.ban_tren_may else None
	if local is not None:
		try:
			return kho.giai_ma(local, rec.object_key)
		except kho.GiaiMaLoi as e:
			loi.append(f"may: {e}")
	try:
		blob = kho.get(kho.FILES, rec.object_key)
		data = kho.giai_ma(blob, rec.object_key)
	except (kho.KhoLoi, kho.GiaiMaLoi) as e:
		loi.append(f"minio: {e}")
		frappe.log_error(
			title="Omni: tệp Lead/Deal không giải mã được",
			message=f"tep={rec.name} object={rec.object_key}\n" + "\n".join(loi),
		)
		raise KhoTepLoi(_("Tệp bị hỏng hoặc không đọc được")) from None
	if loi and rec.ban_tren_may:  # bản trên máy hỏng mà MinIO tốt: sửa lại bản trên máy
		frappe.log_error(
			title="Omni: bản mã trên máy của tệp Lead/Deal hỏng, đã lấy lại từ MinIO",
			message=f"tep={rec.name} object={rec.object_key}\n" + "\n".join(loi),
		)
		try:
			_ghi_local(cfg, rec.object_key, blob)
		except OSError:
			pass
	return data


def co_quyen(url: str, user: str | None = None, bo_qua: str | None = None) -> bool:
	"""Người dùng đọc được một tài liệu mà một File có đường `url` gắn vào (Lead, Deal, thư, ghi chú).
	Không dùng quyền của chính File: Frappe coi mọi File is_private=0 là ai cũng đọc được."""
	user = user or frappe.session.user
	if user == "Guest":
		return False
	if user == "Administrator":
		return True
	filters = {"file_url": url}
	if bo_qua:
		filters["name"] = ["!=", bo_qua]
	for f in frappe.get_all("File", filters=filters, fields=["attached_to_doctype", "attached_to_name"]):
		if not f.attached_to_doctype or not f.attached_to_name:
			continue
		try:
			if frappe.has_permission(f.attached_to_doctype, "read", f.attached_to_name, user=user):
				return True
		except Exception:
			continue
	return False


def kiem_quyen_tham_chieu(file_doc) -> None:
	"""File mới (hay File đổi đường) trỏ vào tệp kho có sẵn, ví dụ CRM chép tệp đính kèm sang ghi chú hay thư: người
	tạo phải đọc được tệp đó. Chặn việc tự tạo File trỏ vào tệp của Lead khác rồi mở hay gửi thư kèm tệp đó."""
	if not co_quyen(file_doc.file_url, bo_qua=file_doc.name):
		frappe.throw(_("Bạn không có quyền dùng tệp này"), frappe.PermissionError)


# ---------------------------------------------------------------- xóa


def giai_phong(file_doc) -> None:
	"""File có đường /kho-tep/ bị xóa: còn File khác dùng chung đường thì thôi; không thì đánh dấu Đã xóa, xóa object
	trên MinIO (versioning giữ bản cũ 30 ngày) và chuyển bản trên máy vào thùng rác 30 ngày, sau khi DB đã ghi."""
	url = file_doc.file_url
	if frappe.db.exists("File", {"file_url": url, "name": ["!=", file_doc.name]}):
		return
	ma = ma_tu_url(url)
	rec = _ban_ghi(ma) if ma else None
	if not rec or rec.trang_thai != DANG_DUNG:
		return  # giao dịch tạo tệp bị hủy (dòng đã mất), hoặc đã xử lý
	frappe.db.set_value(KHO, ma, {"trang_thai": DA_XOA, "da_xoa_luc": now_datetime()}, update_modified=False)
	frappe.db.after_commit.add(lambda: _xoa_ban_ma(ma))


def _xoa_ban_ma(ma: str) -> None:
	rec = frappe.db.get_value(KHO, ma, ["object_key", "ban_tren_may", "tren_minio"], as_dict=True)
	if not rec:
		return
	cfg = cau_hinh.doc(bat_buoc=False)
	if cfg and rec.ban_tren_may:
		src = _local_path(cfg, rec.object_key)
		if os.path.exists(src):
			dst = _local_path(cfg, rec.object_key, rac=True)
			os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
			try:
				shutil.move(src, dst)
				os.utime(dst)
			except OSError:
				pass
	if rec.tren_minio:
		try:
			kho.delete(kho.FILES, rec.object_key)
		except kho.KhoLoi as e:
			frappe.db.set_value(KHO, ma, {"cho_xoa_minio": 1, "loi_gan_nhat": str(e)}, update_modified=False)
			frappe.db.commit()


# ---------------------------------------------------------------- job


def day_cho(limit: int = 100) -> dict:
	"""Job 10 phút: đẩy lên MinIO tệp chỉ có bản trên máy (MinIO từng ngừng), xóa object còn chờ xóa."""
	out = {"day": 0, "xoa": 0, "loi": 0}
	cfg = cau_hinh.doc(bat_buoc=False)
	if not cfg:
		return out
	for rec in frappe.get_all(
		KHO,
		filters={"trang_thai": DANG_DUNG, "tren_minio": 0, "ban_tren_may": 1},
		fields=["name", "object_key"],
		limit=cint(limit),
	):
		blob = _doc_local(cfg, rec.object_key)
		if blob is None:
			frappe.db.set_value(KHO, rec.name, "loi_gan_nhat", _("Mất bản trên máy"), update_modified=False)
			out["loi"] += 1
			continue
		try:
			kho.put(kho.FILES, rec.object_key, blob)
		except kho.KhoLoi as e:
			frappe.db.set_value(KHO, rec.name, "loi_gan_nhat", str(e), update_modified=False)
			frappe.db.commit()
			out["loi"] += 1
			break  # kho đang ngừng: dừng lượt này
		frappe.db.set_value(KHO, rec.name, {"tren_minio": 1, "loi_gan_nhat": ""}, update_modified=False)
		frappe.db.commit()
		out["day"] += 1
	for rec in frappe.get_all(
		KHO, filters={"cho_xoa_minio": 1}, fields=["name", "object_key"], limit=cint(limit)
	):
		try:
			kho.delete(kho.FILES, rec.object_key)
		except kho.KhoLoi:
			out["loi"] += 1
			break
		frappe.db.set_value(KHO, rec.name, {"cho_xoa_minio": 0, "loi_gan_nhat": ""}, update_modified=False)
		frappe.db.commit()
		out["xoa"] += 1
	return out


def don_thung_rac(ngay: int = THUNG_RAC_NGAY) -> int:
	"""Job hằng ngày: xóa hẳn bản mã trên máy của tệp đã xóa quá `ngay` ngày (MinIO tự bỏ phiên bản cũ sau 30 ngày)."""
	cfg = cau_hinh.doc(bat_buoc=False)
	if not cfg:
		return 0
	root = os.path.join(cfg.local_dir, "da-xoa")
	han = now_datetime().timestamp() - int(ngay) * 86400
	n = 0
	for dirpath, _dirs, files in os.walk(root):
		for name in files:
			path = os.path.join(dirpath, name)
			try:
				if os.path.getmtime(path) < han:
					os.remove(path)
					n += 1
			except OSError:
				pass
	return n


# ---------------------------------------------------------------- phát tệp


class KhoTepRenderer(BaseRenderer):
	"""Hook `page_renderer`: /kho-tep/<mã>. Đăng nhập + quyền đọc Lead/Deal (hoặc thư, ghi chú chứa tệp), giải mã, phát
	theo chính sách loại tệp: PDF và ảnh raster mở ngay (CSP sandbox), loại khác tải về; luôn nosniff, không cache."""

	def can_render(self) -> bool:
		return self.path.startswith(f"{ROUTE}/")

	def render(self):
		ma = ma_tu_url(self.path)
		if not ma:
			return Response(_("Không có tệp này"), status=404, mimetype="text/plain")
		if frappe.session.user == "Guest":
			return Response(status=302, headers={"Location": f"/login?redirect-to={PREFIX}{ma}"})
		rec = _ban_ghi(ma)
		if not rec or rec.trang_thai != DANG_DUNG:
			return Response(_("Không có tệp này"), status=404, mimetype="text/plain")
		url = f"{PREFIX}{ma}"
		if not co_quyen(url):
			return Response(_("Bạn không có quyền mở tệp này"), status=403, mimetype="text/plain")
		canh_bao = rec.canh_bao or (chinh_sach.CHAY_MA if chinh_sach.la_nguy_hiem(rec.ten_tep) else None)
		if canh_bao and frappe.form_dict.get("tai") != "1":
			return trang_canh_bao(url, rec.ten_tep, canh_bao)
		try:
			data = doc_noi_dung(url)
		except KhoTepLoi as e:
			return Response(str(e), status=503, mimetype="text/plain")
		except cau_hinh.CauHinhLoi as e:
			frappe.log_error(title="Omni: kho tệp chưa cấu hình đúng", message=str(e))
			return Response(_("Kho tệp tạm thời không đọc được"), status=503, mimetype="text/plain")
		try:
			from frappe.core.doctype.access_log.access_log import make_access_log

			make_access_log(
				doctype=rec.ref_doctype, document=rec.ref_name, file_type=chinh_sach.duoi_tep(rec.ten_tep)[1:]
			)
		except Exception:
			pass
		headers = chinh_sach.tieu_de_phat(rec.loai, rec.ten_tep, mo_pdf=mo_pdf(), canh_bao=canh_bao)
		ctype = headers.pop("Content-Type")
		return Response(data, status=200, content_type=ctype, headers=headers)


def trang_canh_bao(url: str, ten_tep: str, canh_bao: str | None = None) -> Response:
	"""Trang cảnh báo trước khi tải tệp nguy hiểm (người phụ trách chốt 26/11/2026: cho lưu, nhưng phải cảnh báo).
	Không cần sửa giao diện /crm: bấm tệp trong tab Attachments mở trang này, bấm "Tải về" mới lấy tệp."""
	from html import escape

	ten = escape(ten_tep or "tep")
	body = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8"><title>Cảnh báo tệp</title>
<meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="font-family:sans-serif;max-width:640px;margin:40px auto;padding:0 16px;line-height:1.5">
<h2 style="color:#b42318">Cảnh báo: tệp có thể chứa mã độc</h2>
<p>Tệp <b>{ten}</b>: {escape(chinh_sach.nhan(canh_bao) or chinh_sach.nhan(chinh_sach.CHAY_MA))}</p>
<p>Chỉ tải về nếu bạn biết rõ nguồn gốc. Quét bằng phần mềm diệt virus trước khi mở. Không bật macro nếu không chắc.</p>
<p><a href="{escape(url)}?tai=1" style="display:inline-block;padding:8px 16px;background:#b42318;color:#fff;
text-decoration:none;border-radius:6px">Tôi hiểu, tải về</a></p></body></html>"""
	return Response(
		body,
		status=200,
		mimetype="text/html",
		headers={
			"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; frame-ancestors 'none'",
			"X-Content-Type-Options": "nosniff",
			"Cache-Control": "private, no-store",
			"Referrer-Policy": "no-referrer",
		},
	)


# ---------------------------------------------------------------- chép bù, kéo về


def _dang_dung_o_tin_nhan(url: str) -> bool:
	"""Tệp đang hiện hay được gửi trong tab Messenger/Zalo (tin đi có `attachment`, tin đến có trong `attachments`)."""
	if frappe.db.exists("Omni Outbound Message", {"attachment": url}):
		return True
	like = "%" + url.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
	return bool(
		frappe.db.sql("select 1 from `tabOmni Inbound Message` where attachments like %s limit 1", (like,))
	)


def _nhom_cho_chep_bu() -> dict[str, list]:
	rows = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": ["in", DOCTYPES],
			"is_folder": 0,
			"file_url": ["like", "%files/%"],
		},
		fields=[
			"name",
			"file_name",
			"file_url",
			"is_private",
			"file_size",
			"attached_to_doctype",
			"attached_to_name",
			"attached_to_field",
		],
		order_by="creation asc",
	)
	groups: dict[str, list] = {}
	for r in rows:
		if str(r.file_url or "").startswith(("/files/", "/private/files/")):
			groups.setdefault(r.file_url, []).append(r)
	return groups


def chep_bu(dry_run: int | bool = 1, limit: int = 0) -> dict:
	"""Chép tệp đính kèm Lead/Deal CŨ (đang trên đĩa) vào kho mã hóa, rồi xóa bản trên đĩa. Mặc định chỉ đếm.

	`bench --site miyano execute omni_crm.kho_tep.tep_lead_deal.chep_bu` (chạy thử), rồi
	`... --kwargs "{'dry_run': 0}"` (chạy thật, cần bật `tep_bat`). Bỏ qua và giữ trên đĩa: tệp ghi âm của tab
	Messenger, tệp đang dùng trong tin Messenger/Zalo, tệp dùng chung với tài liệu khác (marketing, nhập dữ liệu...),
	ảnh đại diện (ô `image`), tệp mất trên đĩa, tệp rỗng hoặc hỏng, quá 25 MB. Không bỏ qua theo loại tệp."""

	groups = _nhom_cho_chep_bu()
	out = {
		"chay_thu": bool(cint(dry_run)),
		"tong": len(groups),
		"se_chuyen": 0,
		"da_chuyen": 0,
		"bo_qua": {},
		"loi": [],
	}
	if not cint(dry_run) and not bat():
		frappe.throw(
			_('Bật "Tệp mới của Lead/Deal lưu vào kho" trong Omni Kho Tep Settings trước khi chép bù')
		)
	done = 0
	for url, files in groups.items():
		if cint(limit) and done >= cint(limit):
			break
		first = files[0]
		ly_do = ""
		all_refs = frappe.get_all(
			"File", filters={"file_url": url}, fields=["name", "attached_to_doctype", "attached_to_field"]
		)
		if str(first.file_name or "").startswith(VOICE_PREFIX):
			ly_do = "ghi âm của tab Messenger"
		elif any((r.attached_to_field or "") == "image" for r in all_refs):
			ly_do = "ảnh đại diện (ô image)"
		elif any(r.attached_to_doctype not in (*DOCTYPES, "Communication", "Comment") for r in all_refs):
			ly_do = "dùng chung với tài liệu khác"
		elif _dang_dung_o_tin_nhan(url):
			ly_do = "đang dùng trong tin Messenger/Zalo"
		path = ""
		if not ly_do:
			path = frappe.get_doc("File", first.name).get_full_path()
			if not os.path.isfile(path):
				ly_do = "tệp không còn trên đĩa"
			elif os.path.getsize(path) > chinh_sach.TOI_DA:
				ly_do = "lớn hơn 25 MB"
		noi_dung = b""
		kq = None
		if not ly_do:
			with open(path, "rb") as fh:
				noi_dung = fh.read()
			kq = chinh_sach.kiem(first.file_name, noi_dung)
			if not kq.ok:
				ly_do = "tệp rỗng hoặc hỏng"
		if ly_do:
			out["bo_qua"][ly_do] = out["bo_qua"].get(ly_do, 0) + 1
			continue
		out["se_chuyen"] += 1
		done += 1
		if cint(dry_run):
			continue
		try:
			new = _luu_noi_dung(
				first.attached_to_doctype,
				first.attached_to_name,
				first.file_name,
				noi_dung,
				kq.loai,
				kq.canh_bao,
			)
			for r in all_refs:
				frappe.db.set_value(
					"File",
					r.name,
					{"file_url": new, "content_hash": None},
					update_modified=False,
				)
			for f in files:
				_doi_lien_ket_binh_luan(f.attached_to_doctype, f.attached_to_name, url, new)
			frappe.db.commit()
			_xoa_quiet(path)
			out["da_chuyen"] += 1
		except Exception as e:
			frappe.db.rollback()
			out["loi"].append(f"{first.name}: {type(e).__name__}")
	return out


def _doi_lien_ket_binh_luan(doctype: str, name: str, old: str, new: str) -> None:
	"""Dòng "Đã thêm <tệp>" trên dòng thời gian trỏ đường cũ: đổi sang đường mới để liên kết không chết."""
	from urllib.parse import quote

	olds = {old, quote(frappe.safe_encode(old), safe="/:")}
	for row in frappe.get_all(
		"Comment",
		filters={"reference_doctype": doctype, "reference_name": name, "comment_type": "Attachment"},
		fields=["name", "content"],
	):
		content = row.content or ""
		for o in olds:
			content = content.replace(f"'{o}'", f"'{new}'").replace(f'"{o}"', f'"{new}"')
		if content != (row.content or ""):
			frappe.db.set_value("Comment", row.name, "content", content, update_modified=False)


def keo_ve(dry_run: int | bool = 1, limit: int = 0) -> dict:
	"""Quay lui: giải mã từng tệp trong kho, ghi lại thành tệp riêng tư /private/files/ trên đĩa, đổi đường của mọi File.
	TẮT `tep_bat` trước. Mặc định chỉ đếm. Object trên MinIO và bản trên máy được GIỮ (xóa tay sau khi kiểm)."""
	from frappe.core.doctype.file.utils import get_content_hash, get_file_name

	recs = frappe.get_all(
		KHO,
		filters={"trang_thai": DANG_DUNG},
		fields=["name", "ten_tep", "ref_doctype", "ref_name"],
		limit=cint(limit) or 0,
	)
	out = {"chay_thu": bool(cint(dry_run)), "tong": len(recs), "da_keo": 0, "loi": []}
	if cint(dry_run):
		return out
	if bat():
		frappe.throw(_('Tắt "Tệp mới của Lead/Deal lưu vào kho" trước khi kéo tệp về đĩa'))
	for rec in recs:
		url = f"{PREFIX}{rec.name}"
		try:
			data = doc_noi_dung(url)
			base = rec.ten_tep or f"{rec.name}.bin"
			name = get_file_name(base, frappe.generate_hash(length=6))
			path = frappe.get_site_path("private", "files", name)
			while os.path.exists(path):
				name = get_file_name(base, frappe.generate_hash(length=6))
				path = frappe.get_site_path("private", "files", name)
			with open(path, "wb") as fh:
				fh.write(data)
			local = f"/private/files/{name}"
			for f in frappe.get_all("File", filters={"file_url": url}, pluck="name"):
				frappe.db.set_value(
					"File",
					f,
					{"file_url": local, "is_private": 1, "content_hash": get_content_hash(data)},
					update_modified=False,
				)
			_doi_lien_ket_binh_luan(rec.ref_doctype, rec.ref_name, url, local)
			frappe.db.set_value(KHO, rec.name, "trang_thai", DA_KEO_VE, update_modified=False)
			frappe.db.commit()
			out["da_keo"] += 1
		except Exception as e:
			frappe.db.rollback()
			out["loi"].append(f"{rec.name}: {e if isinstance(e, KhoTepLoi) else type(e).__name__}")
	return out


def dem() -> dict:
	"""Số liệu cho IT (chỉ đọc)."""
	return {
		"dang_dung": frappe.db.count(KHO, {"trang_thai": DANG_DUNG}),
		"chua_len_minio": frappe.db.count(KHO, {"trang_thai": DANG_DUNG, "tren_minio": 0}),
		"cho_xoa_minio": frappe.db.count(KHO, {"cho_xoa_minio": 1}),
		"da_xoa_30_ngay": frappe.db.count(
			KHO, {"trang_thai": DA_XOA, "da_xoa_luc": [">", add_to_date(now_datetime(), days=-30)]}
		),
		"tep_lead_deal_tren_dia": len(_nhom_cho_chep_bu()),
	}
