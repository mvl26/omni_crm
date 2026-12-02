"""Xuất một chiến dịch marketing ra tệp Excel hoặc Word: thông tin chiến dịch, từng bài (nội dung, lịch đăng, link
bài) kèm ảnh.

Nội dung bài đọc qua `frappe.get_doc` (từ kho S3 khi bật ADR 0036), ảnh đọc qua `s3_media.file_content` (kho S3 hoặc
đĩa). Chỉ đọc, không sửa dữ liệu. Ảnh nhúng là bản thu nhỏ (Excel) hoặc bản vừa trang (Word); bản gốc có ở liên kết.
"""

from __future__ import annotations

import io
import os
from typing import Any

import frappe
from frappe import _
from frappe.utils import get_url

from omni_crm.marketing import s3_media

CAMPAIGN = "Omni Campaign"
ITEM = s3_media.ITEM
TARGET = s3_media.TARGET
MAX_IMAGES = 4  # ảnh nhúng cho mỗi bài (ảnh bìa trước, rồi ảnh thêm); ảnh còn lại chỉ có liên kết
THUMB = 220  # cạnh dài của ảnh thu nhỏ trong Excel, pixel
DOC_IMAGE = 1200  # cạnh dài của ảnh trong Word, pixel
DOC_IMAGE_CM = 12  # bề ngang ảnh trên trang Word
DOC_MAX_IMAGES = 10  # ảnh nhúng cho mỗi bài trong Word
FORMATS = {
	"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
	"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
POST_HEADERS = (
	"Mã bài",
	"Tiêu đề",
	"Trạng thái",
	"Trụ cột",
	"Giai đoạn phễu",
	"Điểm chất lượng",
	"Kênh và lịch đăng",
	"Caption",
	"Trang đích",
	"Link bài đã đăng",
	"Tệp của bài",
)
POST_WIDTHS = (14, 34, 14, 18, 14, 10, 38, 70, 20, 40, 50)
IMAGE_COL_WIDTH = 32  # ~ THUMB pixel


def _absolute(url: str | None) -> str:
	return get_url(url) if url else ""


def _image_urls(doc) -> list[str]:
	urls = [doc.media] if doc.media else []
	return urls + [row.image for row in doc.get("media_items") or [] if row.image]


def _file_lines(doc) -> list[str]:
	"""Liên kết tới mọi tệp của bài (ảnh bìa, ảnh thêm, video, PDF), mỗi dòng một tệp."""
	lines = [f"{_('Ảnh')} {i}: {_absolute(u)}" for i, u in enumerate(_image_urls(doc), 1)]
	if doc.get("video"):
		lines.append(f"{_('Video')}: {_absolute(doc.video)}")
	if doc.get("document"):
		lines.append(f"{_('Tài liệu')}: {_absolute(doc.document)}")
	return lines


def thumbnail(url: str, size: int = THUMB) -> bytes | None:
	"""Ảnh `url` của bài thu về cạnh dài `size` pixel, dạng PNG (Excel và Word đều đọc được, kể cả ảnh gốc WebP);
	None khi không đọc được (tệp mất, kho S3 lỗi, không phải ảnh)."""
	from PIL import Image

	if os.path.splitext(str(url).split("?")[0])[1].lower() not in s3_media.IMAGE_TYPES:
		return None
	name = frappe.db.get_value("File", {"file_url": url, "is_folder": 0, "is_private": 0}, "name")
	if not name:
		return None
	try:
		raw = s3_media.file_content(frappe.get_doc("File", name))
		img = Image.open(io.BytesIO(raw))
		img = img.convert("RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB")
		img.thumbnail((size, size))
		out = io.BytesIO()
		img.save(out, format="PNG")
		return out.getvalue()
	except (s3_media.S3Error, OSError, ValueError):
		return None


def _targets(items: list[str]) -> dict[str, list]:
	out: dict[str, list] = {}
	for t in frappe.get_all(
		TARGET,
		filters={"content_item": ["in", items or [""]]},
		fields=["content_item", "platform", "post_format", "scheduled_at", "status", "published_at", "permalink"],
		order_by="scheduled_at asc",
	):
		out.setdefault(t.content_item, []).append(t)
	return out


def campaign_data(name: str) -> dict[str, Any]:
	"""Dữ liệu để xuất: chiến dịch và các bài (document đầy đủ nội dung) kèm nền tảng đăng."""
	campaign = frappe.get_doc(CAMPAIGN, name)
	campaign.check_permission("read")
	names = frappe.get_all(ITEM, filters={"campaign": name}, pluck="name", order_by="creation asc")
	targets = _targets(names)
	return {
		"campaign": campaign,
		"posts": [{"doc": frappe.get_doc(ITEM, n), "targets": targets.get(n, [])} for n in names],
	}


def to_xlsx(data: dict[str, Any]) -> bytes:
	"""Tệp Excel 2 trang: "Chien dich" (thông tin chung) và "Bai dang" (mỗi bài một dòng, ảnh nhúng ở các cột cuối)."""
	from openpyxl import Workbook
	from openpyxl.drawing.image import Image as XlImage
	from openpyxl.styles import Alignment, Font
	from openpyxl.utils import get_column_letter

	wrap = Alignment(wrap_text=True, vertical="top")
	bold = Font(bold=True)
	wb = Workbook()
	ws = wb.active
	ws.title = "Chien dich"
	c = data["campaign"]
	for label, value in (
		(_("Chiến dịch"), c.campaign_name),
		(_("Trạng thái"), c.status),
		(_("Nền tảng"), c.platform),
		(_("Bắt đầu"), str(c.start_date or "")),
		(_("Kết thúc"), str(c.end_date or "")),
		(_("Mã UTM"), c.utm_campaign or ""),
		(_("Trang đích"), c.landing_page or ""),
		(_("Mục tiêu"), c.objective or ""),
		(_("Đối tượng"), c.audience or ""),
		(_("Thông điệp chính"), c.key_message or ""),
		(_("Số bài"), len(data["posts"])),
		(_("Xuất lúc"), frappe.utils.now_datetime().strftime("%d/%m/%Y %H:%M")),
	):
		ws.append([label, value])
	ws.column_dimensions["A"].width = 20
	ws.column_dimensions["B"].width = 90
	for row in ws.iter_rows():
		row[0].font = bold
		row[1].alignment = wrap

	ws = wb.create_sheet("Bai dang")
	headers = [_(h) for h in POST_HEADERS] + [f"{_('Ảnh')} {i}" for i in range(1, MAX_IMAGES + 1)]
	ws.append(headers)
	for cell in ws[1]:
		cell.font = bold
	for i, width in enumerate(POST_WIDTHS + (IMAGE_COL_WIDTH,) * MAX_IMAGES, 1):
		ws.column_dimensions[get_column_letter(i)].width = width
	ws.freeze_panes = "C2"
	first_image_col = len(POST_HEADERS) + 1
	for row_no, post in enumerate(data["posts"], 2):
		doc, targets = post["doc"], post["targets"]
		schedule = "\n".join(_schedule_lines(targets))
		links = "\n".join(t.permalink for t in targets if t.permalink)
		ws.append(
			[
				doc.name,
				doc.title or "",
				doc.status or "",
				doc.pillar or "",
				doc.funnel_stage or "",
				doc.quality_score or 0,
				schedule,
				doc.caption or "",
				doc.landing_page or "",
				links,
				"\n".join(_file_lines(doc)),
			]
		)
		for cell in ws[row_no]:
			cell.alignment = wrap
		height = 0
		for offset, url in enumerate(_image_urls(doc)[:MAX_IMAGES]):
			cell = ws.cell(row=row_no, column=first_image_col + offset)
			png = thumbnail(url)
			if not png:
				cell.value = _("(không tải được ảnh)")
				continue
			picture = XlImage(io.BytesIO(png))
			ws.add_image(picture, cell.coordinate)
			height = max(height, picture.height)
		if height:
			ws.row_dimensions[row_no].height = height * 0.75 + 6  # pixel -> point
	buf = io.BytesIO()
	wb.save(buf)
	return buf.getvalue()


def _schedule_lines(targets: list) -> list[str]:
	return [
		f"{t.platform} · {t.post_format} · {t.scheduled_at or _('chưa có lịch')} · {t.status}" for t in targets
	]


def to_docx(data: dict[str, Any]) -> bytes:
	"""Tệp Word: thông tin chiến dịch, rồi mỗi bài một mục (trạng thái, lịch đăng, caption, liên kết, ảnh)."""
	from docx import Document
	from docx.shared import Cm, Pt

	c = data["campaign"]
	doc = Document()
	doc.styles["Normal"].font.size = Pt(11)
	doc.add_heading(c.campaign_name or c.name, level=0)
	table = doc.add_table(rows=0, cols=2)
	table.style = "Light Grid Accent 1"
	for label, value in (
		(_("Trạng thái"), c.status),
		(_("Nền tảng"), c.platform),
		(_("Thời gian"), f"{c.start_date or '—'} → {c.end_date or '—'}"),
		(_("Mã UTM"), c.utm_campaign),
		(_("Trang đích"), c.landing_page),
		(_("Mục tiêu"), c.objective),
		(_("Đối tượng"), c.audience),
		(_("Thông điệp chính"), c.key_message),
		(_("Số bài"), len(data["posts"])),
		(_("Xuất lúc"), frappe.utils.now_datetime().strftime("%d/%m/%Y %H:%M")),
	):
		cells = table.add_row().cells
		cells[0].text = str(label)
		cells[1].text = str(value if value not in (None, "") else "—")
		cells[0].paragraphs[0].runs[0].bold = True

	def labelled(label: str, value: str) -> None:
		par = doc.add_paragraph()
		par.add_run(f"{label}: ").bold = True
		par.add_run(value)

	for number, post in enumerate(data["posts"], 1):
		item, targets = post["doc"], post["targets"]
		doc.add_heading(f"{number}. {item.title or item.name}", level=1)
		labelled(_("Mã bài"), item.name)
		labelled(_("Trạng thái"), item.status or "—")
		labelled(
			_("Trụ cột / giai đoạn / điểm"),
			f"{item.pillar or '—'} / {item.funnel_stage or '—'} / {item.quality_score or 0}",
		)
		if targets:
			doc.add_paragraph().add_run(_("Kênh và lịch đăng")).bold = True
			for line in _schedule_lines(targets):
				doc.add_paragraph(line, style="List Bullet")
		doc.add_paragraph().add_run(_("Caption")).bold = True
		for line in (item.caption or _("(chưa có caption)")).replace("\r\n", "\n").split("\n"):
			doc.add_paragraph(line)
		if item.landing_page:
			labelled(_("Trang đích"), item.landing_page)
		for t in targets:
			if t.permalink:
				labelled(_("Bài đã đăng ({0})").format(t.platform), t.permalink)
		urls = _image_urls(item)
		for url in urls[:DOC_MAX_IMAGES]:
			png = thumbnail(url, DOC_IMAGE)
			if png:
				doc.add_picture(io.BytesIO(png), width=Cm(DOC_IMAGE_CM))
			else:
				doc.add_paragraph(_("(không tải được ảnh)"))
		files = _file_lines(item)
		if files:
			doc.add_paragraph().add_run(_("Tệp của bài")).bold = True
			for line in files:
				doc.add_paragraph(line, style="List Bullet")
	buf = io.BytesIO()
	doc.save(buf)
	return buf.getvalue()


def render(data: dict[str, Any], fmt: str = "xlsx") -> bytes:
	"""Tệp xuất theo định dạng `xlsx` hoặc `docx`."""
	if fmt not in FORMATS:
		frappe.throw(_("Định dạng xuất không hỗ trợ: {0}").format(fmt))
	return to_docx(data) if fmt == "docx" else to_xlsx(data)


def filename(campaign, fmt: str = "xlsx") -> str:
	"""Tên tệp tải về, chỉ ký tự ASCII (mã UTM của chiến dịch, hoặc mã bản ghi)."""
	slug = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "-" for ch in (campaign.utm_campaign or ""))
	slug = slug.strip("-") or "chien-dich"
	return f"{slug}-{frappe.utils.nowdate()}.{fmt}"
