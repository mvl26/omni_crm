"""Chính sách loại tệp CHUNG cho ERP và CRM (giống spd/docs/39, spd/docs/40 mục 6). Thuần Python, không cần Frappe.

Đây là danh sách CHO PHÉP: tệp phải có đuôi trong `CHO_PHEP` VÀ chữ ký đầu tệp đúng loại đó. Mọi loại khác bị chặn,
nhất là tệp chạy được hay script, HTML/SVG, Office có macro, Office kiểu cũ (.doc/.xls/.ppt), tệp nén, thư .eml/.msg.

Khác nhau duy nhất giữa hai bên: ERP cho `xml` (chỉ để nhận hóa đơn điện tử), CRM không (`cho_xml=False`).
Sửa danh sách thì sửa CẢ HAI bên cùng lúc, và ghi vào cả tài liệu 39 lẫn 40.

Khi phát tệp: chỉ PDF và ảnh raster mở ngay trên trình duyệt (`inline`), loại khác luôn tải về (`attachment`).
Luôn có `X-Content-Type-Options: nosniff`; khi mở inline thì thêm `Content-Security-Policy: sandbox` (`tieu_de_phat`).
"""

from __future__ import annotations

import io
import os
import zipfile
from dataclasses import dataclass

MB = 1024 * 1024
TOI_DA = 25 * MB  # MYE1 mã hóa nguyên tệp trong bộ nhớ (spd/docs/29 mục 5.4)

# đuôi -> (Content-Type, tên bộ kiểm chữ ký)
CHO_PHEP: dict[str, tuple[str, str]] = {
	".pdf": ("application/pdf", "pdf"),
	".jpg": ("image/jpeg", "jpeg"),
	".jpeg": ("image/jpeg", "jpeg"),
	".png": ("image/png", "png"),
	".gif": ("image/gif", "gif"),
	".webp": ("image/webp", "webp"),
	".heic": ("image/heic", "heif"),
	".heif": ("image/heif", "heif"),
	".docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "ooxml"),
	".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "ooxml"),
	".pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "ooxml"),
	".odt": ("application/vnd.oasis.opendocument.text", "odf"),
	".ods": ("application/vnd.oasis.opendocument.spreadsheet", "odf"),
	".odp": ("application/vnd.oasis.opendocument.presentation", "odf"),
	".txt": ("text/plain; charset=utf-8", "text"),
	".csv": ("text/csv; charset=utf-8", "text"),
	".md": ("text/markdown; charset=utf-8", "text"),
	".mp4": ("video/mp4", "ftyp"),
	".mov": ("video/quicktime", "ftyp"),
	".m4a": ("audio/mp4", "ftyp"),
	".mp3": ("audio/mpeg", "id3"),
}
CHI_ERP = {".xml": ("application/xml", "xml")}  # chỉ ERP, để nhận hóa đơn điện tử

# Mở ngay trên trình duyệt: PDF và ảnh raster. HEIC đa số trình duyệt không hiện: tải về.
INLINE = frozenset({"application/pdf", "image/jpeg", "image/png", "image/gif", "image/webp"})

# Chỉ để báo lỗi rõ hơn; tệp không có trong CHO_PHEP đều bị chặn dù có trong đây hay không.
CHAN_CHAY = {
	".exe", ".msi", ".bat", ".cmd", ".com", ".ps1", ".vbs", ".js", ".jar", ".apk", ".sh", ".py", ".php",
	".dll", ".scr", ".lnk", ".bin", ".iso",
}  # fmt: skip
CHAN_WEB = {".html", ".htm", ".svg", ".xhtml"}
CHAN_MACRO = {".docm", ".xlsm", ".pptm", ".dotm", ".xlam"}
CHAN_OFFICE_CU = {".doc", ".xls", ".ppt"}  # mặc định chặn (câu hỏi cho người dùng, tài liệu 40 mục 9)
CHAN_NEN = {".zip", ".rar", ".7z", ".tar", ".gz"}  # mặc định chặn (câu hỏi cho người dùng)
CHAN_THU = {".eml", ".msg"}

ODF_MIME = {
	".odt": "application/vnd.oasis.opendocument.text",
	".ods": "application/vnd.oasis.opendocument.spreadsheet",
	".odp": "application/vnd.oasis.opendocument.presentation",
}
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs", b"mif1", b"msf1"}
ZIP_TOI_DA_MUC = 10000  # tệp Office bình thường vài trăm mục; nhiều hơn coi là bất thường


@dataclass(frozen=True)
class KetQua:
	ok: bool
	duoi: str  # ".pdf"
	loai: (
		str  # Content-Type sẽ dùng khi phát tệp (đã chọn theo đuôi + chữ ký, không theo trình duyệt gửi lên)
	)
	ly_do: str = ""  # câu tiếng Việt khi bị chặn
	inline: bool = False


def duoi_tep(ten_tep: str | None) -> str:
	return os.path.splitext(str(ten_tep or "").strip().lower())[1]


def _ly_do_chan(duoi: str) -> str:
	if not duoi:
		return "Tệp không có đuôi (ví dụ .pdf): không nhận"
	if duoi in CHAN_CHAY:
		return f"Tệp chạy được hoặc script ({duoi}) không được tải lên"
	if duoi in CHAN_WEB:
		return f"Tệp trang web hoặc ảnh SVG ({duoi}) không được tải lên: có thể chứa mã chạy trên trình duyệt"
	if duoi in CHAN_MACRO:
		return f"Tệp Office có macro ({duoi}) không được tải lên: lưu lại thành .docx, .xlsx hoặc .pptx"
	if duoi in CHAN_OFFICE_CU:
		return f"Tệp Office kiểu cũ ({duoi}) đang bị chặn: lưu lại thành .docx, .xlsx hoặc .pptx rồi tải lên"
	if duoi in CHAN_NEN:
		return f"Tệp nén ({duoi}) đang bị chặn: giải nén rồi tải từng tệp lên"
	if duoi in CHAN_THU:
		return f"Tệp thư ({duoi}) không được tải lên: lưu nội dung thư thành PDF"
	return f"Loại tệp {duoi} không có trong danh sách được phép"


def _zip(noi_dung: bytes) -> zipfile.ZipFile | None:
	if not noi_dung.startswith(b"PK\x03\x04"):
		return None
	try:
		z = zipfile.ZipFile(io.BytesIO(noi_dung))
		if len(z.infolist()) > ZIP_TOI_DA_MUC:
			return None
		return z
	except (zipfile.BadZipFile, ValueError, OSError):
		return None


def _kiem_ooxml(noi_dung: bytes) -> str:
	z = _zip(noi_dung)
	if z is None:
		return "Tệp không phải tài liệu Office hợp lệ (không đọc được dạng ZIP)"
	ten = [i.filename for i in z.infolist()]
	if "[Content_Types].xml" not in ten:
		return "Tệp không phải tài liệu Office hợp lệ (thiếu [Content_Types].xml)"
	if any(t.lower().rsplit("/", 1)[-1] == "vbaproject.bin" for t in ten):
		return "Tệp Office có macro (vbaProject.bin) không được tải lên, dù đuôi là .docx/.xlsx/.pptx"
	return ""


def _kiem_odf(noi_dung: bytes, duoi: str) -> str:
	z = _zip(noi_dung)
	if z is None:
		return "Tệp không phải tài liệu OpenDocument hợp lệ"
	try:
		info = z.getinfo("mimetype")
		mime = z.read(info).decode("ascii", "replace").strip() if info.file_size < 200 else ""
	except (KeyError, zipfile.BadZipFile, OSError, RuntimeError):
		mime = ""
	if mime != ODF_MIME[duoi]:
		return "Tệp không phải tài liệu OpenDocument đúng loại"
	if any(i.filename.startswith(("Basic/", "Scripts/")) for i in z.infolist()):
		return "Tài liệu OpenDocument có macro không được tải lên"
	return ""


def _kiem_text(noi_dung: bytes) -> str:
	if b"\x00" in noi_dung:
		return "Tệp chữ có byte NUL: không phải tệp chữ thường"
	try:
		noi_dung.decode("utf-8-sig")
	except UnicodeDecodeError:
		return "Tệp chữ phải mã UTF-8 (lưu lại bằng UTF-8 rồi tải lên)"
	return ""


def _kiem_chu_ky(bo_kiem: str, noi_dung: bytes, duoi: str) -> str:
	"""Chuỗi rỗng khi chữ ký đầu tệp đúng loại; ngược lại câu lỗi."""
	sai = f"Nội dung tệp không đúng loại {duoi} (chữ ký đầu tệp sai)"
	if bo_kiem == "pdf":
		return "" if noi_dung.startswith(b"%PDF-") else sai
	if bo_kiem == "jpeg":
		return "" if noi_dung.startswith(b"\xff\xd8\xff") else sai
	if bo_kiem == "png":
		return "" if noi_dung.startswith(b"\x89PNG\r\n\x1a\n") else sai
	if bo_kiem == "gif":
		return "" if noi_dung[:6] in (b"GIF87a", b"GIF89a") else sai
	if bo_kiem == "webp":
		return "" if noi_dung[:4] == b"RIFF" and noi_dung[8:12] == b"WEBP" else sai
	if bo_kiem == "heif":
		return "" if noi_dung[4:8] == b"ftyp" and noi_dung[8:12] in HEIF_BRANDS else sai
	if bo_kiem == "ftyp":
		return "" if noi_dung[4:8] == b"ftyp" else sai
	if bo_kiem == "id3":
		return "" if noi_dung.startswith(b"ID3") else sai
	if bo_kiem == "ooxml":
		return _kiem_ooxml(noi_dung)
	if bo_kiem == "odf":
		return _kiem_odf(noi_dung, duoi)
	if bo_kiem == "text":
		return _kiem_text(noi_dung)
	if bo_kiem == "xml":
		head = noi_dung.lstrip(b"\xef\xbb\xbf \t\r\n")[:200].lower()
		if b"<!doctype" in head or b"<html" in head or b"<svg" in head:
			return sai
		return "" if head.startswith(b"<?xml") or head.startswith(b"<") else sai
	return sai


def kiem(ten_tep: str | None, noi_dung: bytes | str, cho_xml: bool = False, toi_da: int = TOI_DA) -> KetQua:
	"""Kiểm một tệp trước khi nhận. `ok=False` thì `ly_do` là câu báo người dùng (tiếng Việt)."""
	duoi = duoi_tep(ten_tep)
	bang = {**CHO_PHEP, **(CHI_ERP if cho_xml else {})}
	if duoi not in bang:
		return KetQua(False, duoi, "", _ly_do_chan(duoi))
	if isinstance(noi_dung, str):
		noi_dung = noi_dung.encode("utf-8")
	noi_dung = noi_dung or b""
	if not noi_dung:
		return KetQua(False, duoi, "", "Tệp rỗng")
	if toi_da and len(noi_dung) > toi_da:
		return KetQua(False, duoi, "", f"Tệp lớn hơn {toi_da // MB} MB: chưa lưu được vào kho mã hóa")
	loai, bo_kiem = bang[duoi]
	loi = _kiem_chu_ky(bo_kiem, noi_dung, duoi)
	if loi:
		return KetQua(False, duoi, loai, loi)
	return KetQua(True, duoi, loai, "", loai in INLINE)


def tieu_de_phat(loai: str, ten_tep: str, mo_pdf: bool = True) -> dict[str, str]:
	"""Header khi phát tệp đã giải mã: inline chỉ cho PDF và ảnh raster (kèm CSP sandbox), loại khác luôn tải về."""
	from urllib.parse import quote

	ten = os.path.basename(str(ten_tep or "tep")).replace("\r", "").replace("\n", "") or "tep"
	ascii_ten = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\;' else "_" for ch in ten)
	inline = loai in INLINE and (mo_pdf or loai != "application/pdf")
	kieu = "inline" if inline else "attachment"
	h = {
		"Content-Type": loai or "application/octet-stream",
		"Content-Disposition": f"{kieu}; filename=\"{ascii_ten}\"; filename*=UTF-8''{quote(ten, safe='')}",
		"X-Content-Type-Options": "nosniff",
		"Cache-Control": "private, no-store",
		"Referrer-Policy": "no-referrer",
	}
	if inline:
		h["Content-Security-Policy"] = "sandbox"
	return h
