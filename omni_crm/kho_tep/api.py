"""API của kho tệp mã hóa (ADR 0037). Không có đường gửi tin; mỗi lời gọi MỘT bản lưu hay MỘT tệp, có kiểm quyền.

Tệp Lead/Deal không mở qua đây mà qua `/kho-tep/<mã>` (`tep_lead_deal.KhoTepRenderer`).
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.utils import cint
from werkzeug.wrappers import Response

from omni_crm.kho_tep import cau_hinh, chinh_sach, kho, luu_bai, tep_lead_deal

ADMIN_ROLES = {"Omni Admin", "System Manager"}


def _chi_admin() -> None:
	if not (ADMIN_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Chỉ Omni Admin được kiểm kho tệp"), frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def kiem_kho() -> dict[str, Any]:
	"""Nút "Kiểm kho": với từng bucket, ghi một object thử đã mã hóa, đọc, giải, xóa. Không in khóa."""
	_chi_admin()
	out = []
	for muc in (kho.LUU_TRU, kho.FILES):
		try:
			out.append(kho.kiem(muc))
		except (kho.KhoLoi, kho.GiaiMaLoi, cau_hinh.CauHinhLoi) as e:
			bucket = cau_hinh.BUCKET_MAC_DINH[muc]
			out.append({"ok": False, "bucket": bucket, "loi": str(e)})
	return {"ok": all(x["ok"] for x in out), "ket_qua": out}


@frappe.whitelist()
def trang_thai() -> dict[str, Any]:
	"""Số liệu chỉ đọc cho IT: số bản lưu, số tệp chờ lên MinIO, kid đang dùng (không có khóa)."""
	_chi_admin()
	cfg = cau_hinh.doc(bat_buoc=False)
	return {
		"cau_hinh": cau_hinh.duong_dan() if cfg else _("chưa có hoặc sai"),
		"kid": cfg.kid if cfg else "",
		"luu_bai": {"bat": luu_bai.bat(), **luu_bai.dem()},
		"tep_lead_deal": {"bat": tep_lead_deal.bat(), **tep_lead_deal.dem()},
	}


def _ban_luu(name: str):
	if not frappe.db.exists(luu_bai.ARCHIVE, name):
		frappe.throw(_("Không có bản lưu này"), frappe.DoesNotExistError)
	doc = frappe.get_doc(luu_bai.ARCHIVE, name)
	doc.check_permission("read")
	return doc


@frappe.whitelist()
def xem_ban_luu(name: str) -> dict[str, Any]:
	"""Trang bản lưu: tải JSON từ MinIO, giải mã, so với bản chụp trong CRM."""
	import json

	doc = _ban_luu(name)
	try:
		data = luu_bai.doc_ban_luu(doc.name)
	except kho.GiaiMaLoi as e:
		frappe.log_error(
			title="Omni: bản lưu bài không giải mã được",
			message=f"ban_luu={doc.name} object={doc.object_key}\n{e}",
		)
		frappe.throw(_("Bản lưu bị hỏng hoặc không đọc được"))
	except (kho.KhoLoi, cau_hinh.CauHinhLoi) as e:
		frappe.throw(_("Chưa đọc được kho: {0}").format(e))
	try:
		khop = data == json.loads(doc.noi_dung_json or "{}")
	except ValueError:
		khop = False
	for t in data.get("tep") or []:  # nhãn cảnh báo cho giao diện (sau khi so, không làm lệch phép so)
		muc = t.get("canh_bao") or (chinh_sach.CHAY_MA if chinh_sach.la_nguy_hiem(t.get("ten_tep")) else "")
		t["nhan_canh_bao"] = chinh_sach.nhan(muc)
	return {"noi_dung": data, "khop_csdl": khop}


@frappe.whitelist()
def tai_tep_ban_luu(name: str, stt: int | str = 0):
	"""Mở một tệp của bản lưu (đã giải mã), theo chính sách phát tệp chung."""
	doc = _ban_luu(name)
	rows = doc.tep or []
	i = cint(stt)
	if i < 0 or i >= len(rows) or rows[i].trang_thai != luu_bai.DA_LUU or not rows[i].object_key:
		frappe.throw(_("Tệp này không có trong bản lưu"), frappe.DoesNotExistError)
	row = rows[i]
	try:
		data = kho.giai_ma(kho.get(kho.LUU_TRU, row.object_key), row.object_key)
	except kho.GiaiMaLoi as e:
		frappe.log_error(
			title="Omni: tệp của bản lưu bài không giải mã được",
			message=f"ban_luu={doc.name} object={row.object_key}\n{e}",
		)
		frappe.throw(_("Tệp bị hỏng hoặc không đọc được"))
	except (kho.KhoLoi, cau_hinh.CauHinhLoi) as e:
		frappe.throw(_("Chưa đọc được kho: {0}").format(e))
	headers = chinh_sach.tieu_de_phat(
		row.loai, row.ten_tep, mo_pdf=tep_lead_deal.mo_pdf(), canh_bao=row.get("canh_bao") or None
	)
	ctype = headers.pop("Content-Type")
	return Response(data, status=200, content_type=ctype, headers=headers)
