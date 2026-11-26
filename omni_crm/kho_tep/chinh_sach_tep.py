"""Chính sách loại tệp CHUNG cho ERP và CRM (spd/docs/39 mục 5, giống tài liệu 40).

Người dùng chốt 26/11/2026: KHÔNG còn chặn theo loại tệp. Mọi loại đều nhận (vẫn mã hóa MYE1), nhưng chia mức:
- AN TOÀN: đuôi trong `LOAI_TEP_CHO_PHEP` (trừ nhóm dưới) VÀ chữ ký đầu tệp khớp đuôi. Chỉ nhóm này được mở ngay trên
  trình duyệt, và chỉ khi đuôi thuộc `MO_NGAY`.
- CÓ THỂ CHỨA MÃ (`CO_THE_CHUA_MA`): Office kiểu cũ doc/xls/ppt (có thể có macro) và tệp nén zip/rar/7z/tar/gz (có thể
  chứa tệp chạy được). Chỉ kiểm chữ ký đầu tệp, không quét bên trong.
- CÓ THỂ CHẠY MÃ (`CO_THE_CHAY_MA`): mọi loại còn lại (exe, script, html, svg, Office có macro, đuôi lạ, không đuôi),
  và tệp có nội dung không khớp đuôi, docx/odt có macro, XML có DOCTYPE, ZIP có đường dẫn ../, PDF có JavaScript.
  Luôn trả dạng TẢI VỀ với Content-Type application/octet-stream (html/svg mở trên tên miền ERP sẽ thành XSS).

Vẫn từ chối: tệp rỗng, tệp quá 25 MB, vỏ ZIP hỏng thật (không đọc được) hoặc docx/odt "bom nén".

Mô-đun thuần Python (thư viện chuẩn), không import frappe, để CRM chép nguyên tệp. ERP gọi `kiem_tep(..., cho_xml=True)`
(hóa đơn điện tử), CRM gọi với `cho_xml=False` (xml thành loại "có thể chạy mã").
"""

from __future__ import annotations

import io
import re
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass

GIOI_HAN_BYTE = 25 * 1024 * 1024  # tài liệu 29 mục 5.4: MYE1 mã hóa nguyên tệp trong bộ nhớ, tệp ≤ 25 MB

_OOXML = "application/vnd.openxmlformats-officedocument."
_ODF = "application/vnd.oasis.opendocument."

# đuôi -> (MIME trả về khi mở tệp, cách kiểm nội dung)
LOAI_TEP_CHO_PHEP: dict[str, tuple[str, str]] = {
	"pdf": ("application/pdf", "pdf"),
	"jpg": ("image/jpeg", "jpeg"),
	"jpeg": ("image/jpeg", "jpeg"),
	"png": ("image/png", "png"),
	"gif": ("image/gif", "gif"),
	"webp": ("image/webp", "webp"),
	"heic": ("image/heic", "heif"),
	"heif": ("image/heif", "heif"),
	"docx": (_OOXML + "wordprocessingml.document", "ooxml"),
	"xlsx": (_OOXML + "spreadsheetml.sheet", "ooxml"),
	"pptx": (_OOXML + "presentationml.presentation", "ooxml"),
	"odt": (_ODF + "text", "odf"),
	"ods": (_ODF + "spreadsheet", "odf"),
	"odp": (_ODF + "presentation", "odf"),
	"doc": ("application/msword", "ole"),
	"xls": ("application/vnd.ms-excel", "ole"),
	"ppt": ("application/vnd.ms-powerpoint", "ole"),
	"zip": ("application/zip", "zip"),
	"rar": ("application/vnd.rar", "rar"),
	"7z": ("application/x-7z-compressed", "7z"),
	"tar": ("application/x-tar", "tar"),
	"gz": ("application/gzip", "gz"),
	"txt": ("text/plain", "van_ban"),
	"csv": ("text/csv", "van_ban"),
	"md": ("text/markdown", "van_ban"),
	"xml": ("application/xml", "xml"),
	"mp4": ("video/mp4", "ftyp"),
	"mov": ("video/quicktime", "ftyp"),
	"m4a": ("audio/mp4", "ftyp"),
	"mp3": ("audio/mpeg", "mp3"),
}
CHI_ERP = frozenset({"xml"})  # CRM không nhận xml
# Chỉ những loại này được mở ngay trên trình duyệt (inline), và chỉ khi mức AN TOÀN; loại khác luôn tải về
MO_NGAY = frozenset({"pdf", "jpg", "jpeg", "png", "gif", "webp"})
# Nhận, nhưng có thể chứa macro hoặc tệp chạy được bên trong
NHOM_CHUA_MA = frozenset("doc xls ppt zip rar 7z tar gz".split())
CO_THE_CHUA_MA = "co_the_chua_ma"
CO_THE_CHAY_MA = "co_the_chay_ma"
NHAN_CANH_BAO = {
	CO_THE_CHUA_MA: "Có thể chứa macro hoặc tệp chạy được bên trong: chỉ mở khi tin người gửi, không bật macro.",
	CO_THE_CHAY_MA: "Tệp có thể chạy mã: chỉ mở khi tin người gửi.",
}
MIME_KHONG_RO = "application/octet-stream"

_HEIF_BRANDS = frozenset(b"heic heix hevc hevx heim heis hevm hevs mif1 msf1".split())
_OOXML_THU_MUC = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}
_ZIP_TOI_DA_MUC = 10000
_ZIP_TOI_DA_GIAI_NEN = 500 * 1024 * 1024
_KY_TU_CAM = re.compile(r'[<>:"|?*#%]')
_TEN_TOI_DA = 150


class TepBiChan(ValueError):
	"""Tệp không được nhận. `str(e)` là câu tiếng Việt để hiện cho người dùng; `ma` để test và thống kê."""

	def __init__(self, thong_diep: str, ma: str):
		super().__init__(thong_diep)
		self.ma = ma


@dataclass(frozen=True)
class KetQuaKiem:
	ten_tep: str  # tên đã làm sạch
	duoi: str  # đuôi chữ thường, không dấu chấm
	mime: str
	mo_ngay: bool  # được mở ngay trên trình duyệt
	co: int  # số byte
	canh_bao: str | None = None  # None (an toàn), CO_THE_CHUA_MA, CO_THE_CHAY_MA
	ly_do: str = ""  # vì sao có cảnh báo (tiếng Việt)


def lam_sach_ten(ten: str | None) -> str:
	"""Tên tệp an toàn: bỏ đường dẫn, ký tự điều khiển và ký tự định dạng (như đảo chiều chữ U+202E), ký tự cấm
	trên Windows và ký tự làm hỏng URL; gộp khoảng trắng; bỏ dấu chấm và dấu cách ở hai đầu; tối đa 150 ký tự (giữ
	đuôi). Tên rỗng thành "tep"."""
	ten = unicodedata.normalize("NFC", str(ten or ""))
	ten = ten.replace("\\", "/").rsplit("/", 1)[-1]
	ten = "".join(c for c in ten if not unicodedata.category(c).startswith("C"))
	ten = _KY_TU_CAM.sub("_", ten)
	ten = re.sub(r"\s+", " ", ten).strip(" .")
	if not ten:
		return "tep"
	if len(ten) > _TEN_TOI_DA:
		goc, cham, duoi = ten.rpartition(".")
		if cham and 0 < len(duoi) <= 10:
			ten = goc[: _TEN_TOI_DA - len(duoi) - 1].rstrip(" .") + "." + duoi
		else:
			ten = ten[:_TEN_TOI_DA].rstrip(" .")
	return ten or "tep"


def duoi_cua(ten: str) -> str:
	"""Đuôi chữ thường sau dấu chấm cuối cùng ("" nếu không có)."""
	goc, cham, duoi = str(ten or "").rpartition(".")
	return duoi.lower() if cham and goc else ""


def danh_sach_cho_phep(cho_xml: bool = True) -> list[str]:
	return sorted(d for d in LOAI_TEP_CHO_PHEP if cho_xml or d not in CHI_ERP)


def kiem_tep(
	ten_goc: str | None, noi_dung: bytes, *, cho_xml: bool = True, gioi_han: int = GIOI_HAN_BYTE
) -> KetQuaKiem:
	"""Kiểm một tệp trước khi lưu. Trả KetQuaKiem (có mức cảnh báo), hoặc ném TepBiChan khi tệp rỗng, quá lớn hay
	hỏng thật."""
	ten = lam_sach_ten(ten_goc)
	duoi = duoi_cua(ten)
	co = len(noi_dung or b"")
	if co == 0:
		raise TepBiChan("Tệp rỗng (0 byte).", "rong")
	if co > gioi_han:
		raise TepBiChan(
			f"Tệp lớn {co / 1048576:.1f} MB, vượt giới hạn {gioi_han // 1048576} MB mỗi tệp. "
			"Hãy nén nhỏ (ví dụ in lại PDF ở chất lượng thấp hơn) hoặc chia thành nhiều tệp.",
			"qua_lon",
		)

	def chay_ma(ly_do: str) -> KetQuaKiem:
		return KetQuaKiem(ten, duoi, MIME_KHONG_RO, False, co, CO_THE_CHAY_MA, ly_do)

	if duoi not in LOAI_TEP_CHO_PHEP or (duoi in CHI_ERP and not cho_xml):
		return chay_ma(f"loại .{duoi}" if duoi else "không có đuôi")
	mime, cach = LOAI_TEP_CHO_PHEP[duoi]
	try:
		_KIEM[cach](duoi, noi_dung)
	except _CanhBao as e:
		return chay_ma(str(e))
	except _KhongUtf8:
		# Tệp chữ không phải UTF-8 (ví dụ CSV xuất từ Excel kiểu ANSI): nhận, trả về dạng tải về không định kiểu
		return KetQuaKiem(ten, duoi, MIME_KHONG_RO, False, co, None, "không phải UTF-8")
	if duoi in NHOM_CHUA_MA:
		return KetQuaKiem(ten, duoi, mime, False, co, CO_THE_CHUA_MA, f"loại .{duoi}")
	return KetQuaKiem(ten, duoi, mime, duoi in MO_NGAY, co)


class _CanhBao(Exception):
	"""Nội dung không khớp đuôi, hoặc có thành phần chạy được: nhận nhưng xếp vào CO_THE_CHAY_MA."""


class _KhongUtf8(Exception):
	pass


def _sai(duoi: str, them: str = "") -> _CanhBao:
	return _CanhBao(f"nội dung không đúng loại .{duoi}{them}")


def _hong(duoi: str, them: str = "") -> TepBiChan:
	return TepBiChan(f"Tệp .{duoi} bị hỏng{them}, không đọc được nên không nhận.", "tep_hong")


def _kiem_pdf(duoi: str, b: bytes) -> None:
	if b"%PDF-" not in b[:1024]:
		raise _sai(duoi)


def _kiem_jpeg(duoi: str, b: bytes) -> None:
	if not b.startswith(b"\xff\xd8\xff"):
		raise _sai(duoi)


def _kiem_png(duoi: str, b: bytes) -> None:
	if not b.startswith(b"\x89PNG\r\n\x1a\n"):
		raise _sai(duoi)


def _kiem_gif(duoi: str, b: bytes) -> None:
	if not b.startswith((b"GIF87a", b"GIF89a")):
		raise _sai(duoi)


def _kiem_webp(duoi: str, b: bytes) -> None:
	if not (b[:4] == b"RIFF" and b[8:12] == b"WEBP"):
		raise _sai(duoi)


def _kiem_heif(duoi: str, b: bytes) -> None:
	if b[4:8] != b"ftyp":
		raise _sai(duoi)
	co_hop = int.from_bytes(b[:4], "big")
	hop = b[8 : max(16, min(co_hop, 256))]
	brands = {hop[i : i + 4] for i in range(0, len(hop) - 3, 4)}  # major brand, minor version, compatible brands
	if not brands & _HEIF_BRANDS:
		raise _sai(duoi)


def _kiem_ftyp(duoi: str, b: bytes) -> None:
	if b[4:8] != b"ftyp":
		raise _sai(duoi)


def _kiem_mp3(duoi: str, b: bytes) -> None:
	# Có thẻ ID3, hoặc bắt đầu ngay bằng khung MPEG audio (11 bit đồng bộ)
	if not (b.startswith(b"ID3") or (len(b) > 1 and b[0] == 0xFF and (b[1] & 0xE0) == 0xE0)):
		raise _sai(duoi)


def _utf8(duoi: str, b: bytes) -> str:
	if b"\x00" in b:
		raise _sai(duoi, " (có byte 0, không phải tệp chữ)")
	try:
		return b.decode("utf-8-sig")
	except UnicodeDecodeError:
		raise _KhongUtf8() from None


def _kiem_van_ban(duoi: str, b: bytes) -> None:
	_utf8(duoi, b)


def _kiem_xml(duoi: str, b: bytes) -> None:
	chu = _utf8(duoi, b).lower()
	if "<!doctype" in chu or "<!entity" in chu:
		raise _CanhBao("XML có DOCTYPE hoặc ENTITY")
	try:
		ET.fromstring(b)
	except ET.ParseError:
		raise _CanhBao("XML sai cú pháp") from None


def _mo_zip(duoi: str, b: bytes) -> zipfile.ZipFile:
	if not b.startswith(b"PK\x03\x04"):
		raise _sai(duoi)
	try:
		z = zipfile.ZipFile(io.BytesIO(b))
		muc = z.infolist()
	except (zipfile.BadZipFile, ValueError, OSError):
		raise _hong(duoi) from None
	if len(muc) > _ZIP_TOI_DA_MUC or sum(m.file_size for m in muc) > _ZIP_TOI_DA_GIAI_NEN:
		raise _hong(duoi, " (bom nén: giải ra quá lớn)")
	return z


def _doc_muc(z: zipfile.ZipFile, ten: str, toi_da: int) -> bytes:
	info = z.getinfo(ten)
	if info.file_size > toi_da:
		raise ValueError(ten)
	return z.read(info)


def _kiem_ole(duoi: str, b: bytes) -> None:
	# Tệp Office 97–2003 (Compound File Binary). Có thể chứa macro: chỉ cho tải về.
	if not b.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
		raise _sai(duoi)


def _kiem_zip(duoi: str, b: bytes) -> None:
	"""ZIP thường: chỉ kiểm là ZIP đọc được và không có tên mục kiểu "../" hay đường dẫn tuyệt đối (giải nén ra sẽ
	ghi đè tệp ngoài thư mục, "zip slip"). Không giới hạn cỡ giải nén, không quét các tệp bên trong."""
	if b.startswith(b"PK\x05\x06"):  # ZIP rỗng
		return
	if not b.startswith(b"PK\x03\x04"):
		raise _sai(duoi)
	try:
		ten = zipfile.ZipFile(io.BytesIO(b)).namelist()
	except (zipfile.BadZipFile, ValueError, OSError):
		raise _hong(duoi) from None
	for t in ten:
		t2 = t.replace("\\", "/")
		if t2.startswith("/") or re.match(r"^[A-Za-z]:", t2) or ".." in t2.split("/"):
			raise _CanhBao("tệp nén có đường dẫn ../ hoặc tuyệt đối (giải nén có thể ghi đè tệp khác)")


def _kiem_rar(duoi: str, b: bytes) -> None:
	if not b.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")):
		raise _sai(duoi)


def _kiem_7z(duoi: str, b: bytes) -> None:
	if not b.startswith(b"7z\xbc\xaf\x27\x1c"):
		raise _sai(duoi)


def _kiem_tar(duoi: str, b: bytes) -> None:
	if b[257:262] != b"ustar":
		raise _sai(duoi)


def _kiem_gz(duoi: str, b: bytes) -> None:
	if not b.startswith(b"\x1f\x8b\x08"):
		raise _sai(duoi)


def _kiem_ooxml(duoi: str, b: bytes) -> None:
	z = _mo_zip(duoi, b)
	ten = z.namelist()
	if "[Content_Types].xml" not in ten:
		raise _sai(duoi)
	if any(t.lower().endswith("vbaproject.bin") for t in ten):
		raise _CanhBao("có macro (vbaProject.bin)")
	try:
		ct = _doc_muc(z, "[Content_Types].xml", 2 * 1024 * 1024).lower()
	except Exception:
		raise _sai(duoi) from None
	if b"macroenabled" in ct or b"vbaproject" in ct:
		raise _CanhBao("thật ra là tệp có macro")
	if not any(t.startswith(_OOXML_THU_MUC[duoi]) for t in ten):
		raise _sai(duoi)


def _kiem_odf(duoi: str, b: bytes) -> None:
	z = _mo_zip(duoi, b)
	muc = z.infolist()
	if not muc or muc[0].filename != "mimetype":
		raise _sai(duoi)
	try:
		mt = _doc_muc(z, "mimetype", 200).strip()
	except Exception:
		raise _sai(duoi) from None
	if mt != LOAI_TEP_CHO_PHEP[duoi][0].encode():
		raise _sai(duoi)
	if any(m.filename.startswith(("Basic/", "Scripts/")) for m in muc):
		raise _CanhBao("có macro (Basic/Scripts)")


_KIEM = {
	"pdf": _kiem_pdf,
	"jpeg": _kiem_jpeg,
	"png": _kiem_png,
	"gif": _kiem_gif,
	"webp": _kiem_webp,
	"heif": _kiem_heif,
	"ooxml": _kiem_ooxml,
	"odf": _kiem_odf,
	"van_ban": _kiem_van_ban,
	"xml": _kiem_xml,
	"ftyp": _kiem_ftyp,
	"mp3": _kiem_mp3,
	"ole": _kiem_ole,
	"zip": _kiem_zip,
	"rar": _kiem_rar,
	"7z": _kiem_7z,
	"tar": _kiem_tar,
	"gz": _kiem_gz,
}
