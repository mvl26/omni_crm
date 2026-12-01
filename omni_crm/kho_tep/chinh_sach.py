"""Lớp nối của CRM với chính sách loại tệp CHUNG ERP/CRM (spd/docs/39 mục 5, spd/docs/40 mục 7).

Quy tắc nằm NGUYÊN trong `chinh_sach_tep.py`: chép từng byte từ app ERP `miyano_kho_tep` (commit 52db6bf, sha256
cfef16ba…), không sửa, không chạy ruff format lên nó. Người phụ trách chốt 26/11/2026: KHÔNG còn chặn theo loại tệp;
mọi loại đều lưu (mã hóa MYE1), chỉ từ chối tệp rỗng, quá 25 MB hay hỏng thật. Loại có thể chứa hoặc chạy mã có mức
cảnh báo (`canh_bao`). Ở đây chỉ có:
- `kiem`: gọi `chinh_sach_tep.kiem_tep(..., cho_xml=False)` (với CRM, xml thành "có thể chạy mã"), cộng lớp kiểm PDF có
  JavaScript (`pdf_co_javascript`, chép từ ERP `luu_tru.py`; `frappe.utils.pdf.pdf_contains_js` bỏ sót JavaScript ở
  Catalog/OpenAction): PDF như vậy thành "có thể chạy mã", không mở ngay;
- `tieu_de_phat`: header khi phát tệp. Mở ngay CHỈ PDF và ảnh raster an toàn; còn lại tải về. Luôn `nosniff`,
  `Content-Security-Policy: sandbox`, không cache. "Có thể chạy mã" luôn `application/octet-stream`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from omni_crm.kho_tep import chinh_sach_tep as cs

MB = 1024 * 1024
TOI_DA = cs.GIOI_HAN_BYTE
CHO_PHEP: dict[str, tuple[str, str]] = {
	f".{d}": v for d, v in cs.LOAI_TEP_CHO_PHEP.items() if d not in cs.CHI_ERP
}
INLINE = frozenset(cs.LOAI_TEP_CHO_PHEP[d][0] for d in cs.MO_NGAY)


@dataclass(frozen=True)
class KetQua:
	ok: bool  # False chỉ khi tệp rỗng, quá 25 MB hay hỏng thật
	duoi: str  # ".pdf"
	loai: str  # Content-Type khi phát tệp (application/octet-stream với loại có thể chạy mã)
	ly_do: str = ""  # câu tiếng Việt: lý do từ chối, hoặc lý do cảnh báo
	inline: bool = False
	canh_bao: str | None = None  # None, cs.CO_THE_CHUA_MA, cs.CO_THE_CHAY_MA


CHUA_MA, CHAY_MA = cs.CO_THE_CHUA_MA, cs.CO_THE_CHAY_MA


def nhan(canh_bao: str | None) -> str:
	"""Nhãn cảnh báo cho giao diện (rỗng nếu tệp an toàn)."""
	return cs.NHAN_CANH_BAO.get(canh_bao or "", "")


def duoi_tep(ten_tep: str | None) -> str:
	d = cs.duoi_cua(str(ten_tep or "").strip())
	return f".{d}" if d else ""


def pdf_co_javascript(noi_dung: bytes, toi_da_doi_tuong: int = 200000) -> bool:
	"""PDF có JavaScript ở bất kỳ đâu (OpenAction, Names/JavaScript, AA của trang hay ô biểu mẫu…). Chép từ ERP
	`miyano_kho_tep/luu_tru.py`. PDF đặt mật khẩu mở thì không đọc được bên trong: như Frappe, coi là không có."""
	import io

	from pypdf import PdfReader
	from pypdf.generic import IndirectObject

	r = PdfReader(io.BytesIO(noi_dung), strict=False)
	if r.is_encrypted:
		try:
			if not r.decrypt(""):
				return False
		except Exception:
			return False
	ngan = [r.trailer]
	da_xem: set = set()
	dem = 0
	while ngan:
		o = ngan.pop()
		if isinstance(o, IndirectObject):
			khoa = (o.idnum, o.generation)
			if khoa in da_xem:
				continue
			da_xem.add(khoa)
			o = o.get_object()
		dem += 1
		if dem > toi_da_doi_tuong:
			raise ValueError("PDF quá nhiều đối tượng")
		if isinstance(o, dict):
			for k, v in o.items():
				if k in ("/JS", "/JavaScript") or (k == "/S" and v == "/JavaScript"):
					return True
				ngan.append(v)
		elif isinstance(o, list):
			ngan.extend(o)
	return False


def kiem(ten_tep: str | None, noi_dung: bytes | str, cho_xml: bool = False, toi_da: int = TOI_DA) -> KetQua:
	"""Phân loại một tệp trước khi lưu. `ok=False` (kèm `ly_do`) chỉ khi rỗng, quá lớn hay hỏng thật."""
	duoi = duoi_tep(ten_tep)
	if isinstance(noi_dung, str):
		noi_dung = noi_dung.encode("utf-8")
	try:
		kq = cs.kiem_tep(ten_tep, noi_dung or b"", cho_xml=cho_xml, gioi_han=toi_da)
	except cs.TepBiChan as e:
		return KetQua(False, duoi, "", str(e))
	if kq.duoi == "pdf" and kq.canh_bao is None:
		try:
			co_js = pdf_co_javascript(noi_dung)
			ly_do = "PDF có JavaScript"
		except Exception:
			co_js, ly_do = True, "PDF lỗi cấu trúc, không kiểm được JavaScript"
		if co_js:
			return KetQua(True, duoi, cs.MIME_KHONG_RO, ly_do, False, CHAY_MA)
	return KetQua(True, f".{kq.duoi}" if kq.duoi else duoi, kq.mime, kq.ly_do, kq.mo_ngay, kq.canh_bao)


def tieu_de_phat(loai: str, ten_tep: str, mo_pdf: bool = True, canh_bao: str | None = None) -> dict[str, str]:
	"""Header khi phát tệp đã giải mã. Inline CHỈ cho PDF và ảnh raster không có cảnh báo; mọi loại khác tải về. Luôn
	`nosniff`, `Content-Security-Policy: sandbox`, không cache. "Có thể chạy mã", và mọi tệp có đuôi trong `NGUY_HIEM`
	(phòng khi bản ghi cũ thiếu mức cảnh báo), luôn `application/octet-stream`: trình duyệt không chạy html, svg, js."""
	from urllib.parse import quote

	ten = os.path.basename(str(ten_tep or "tep")).replace("\r", "").replace("\n", "") or "tep"
	ascii_ten = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\;' else "_" for ch in ten)
	if canh_bao == CHAY_MA or la_nguy_hiem(ten) or not loai:
		loai = cs.MIME_KHONG_RO
	inline = (
		not canh_bao and not la_nguy_hiem(ten) and loai in INLINE and (mo_pdf or loai != "application/pdf")
	)
	kieu = "inline" if inline else "attachment"
	return {
		"Content-Type": loai,
		"Content-Disposition": f"{kieu}; filename=\"{ascii_ten}\"; filename*=UTF-8''{quote(ten, safe='')}",
		"X-Content-Type-Options": "nosniff",
		"Content-Security-Policy": "sandbox",
		"Cache-Control": "private, no-store",
		"Referrer-Policy": "no-referrer",
	}


# Lớp phòng thêm, độc lập với tệp chung: dù mức cảnh báo lưu trong CSDL thế nào, các đuôi này luôn phát dạng tải về
# với application/octet-stream và qua trang cảnh báo (`KhoTepRenderer`).
NGUY_HIEM = frozenset(
	(
		"exe msi bat cmd com ps1 vbs vbe js jse mjs wsf hta jar apk sh bash py php pl rb dll scr lnk bin iso img "
		"html htm xhtml shtml svg svgz xml xsl mht mhtml docm xlsm pptm dotm xltm xlam potm ppsm sldm"
	).split()
)


def la_nguy_hiem(ten_tep: str | None) -> bool:
	"""Tệp chạy được, script, trang web, ảnh SVG, Office có macro: phát dạng tải về, có cảnh báo."""
	return duoi_tep(ten_tep)[1:] in NGUY_HIEM
