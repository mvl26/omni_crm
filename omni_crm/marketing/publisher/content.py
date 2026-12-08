"""Dữ liệu một lần đăng (thuần + đọc DB), dùng chung cho mọi adapter."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import quote, urlparse

import frappe
from frappe import _
from frappe.utils import get_url

from omni_crm.marketing import s3_media
from omni_crm.marketing.publisher.errors import ProviderError, PublishValidationError
from omni_crm.marketing.s3_content import ContentUnavailable

ZALO_TITLE_MAX = 150
ZALO_DESC_MAX = 300


@dataclass
class Payload:
	target: str
	platform: str
	post_format: str
	channel: str | None
	title: str
	caption: str
	tracking_url: str
	images: list[str] = field(default_factory=list)  # URL công khai tuyệt đối, ảnh chính trước
	video: str = ""  # URL công khai tuyệt đối của video đăng kèm (fb_video, ADR 0035)
	document: str = ""  # URL công khai tuyệt đối của PDF đăng kèm (fb_pdf_link, zalo_pdf_link, ADR 0035)
	video_file: str = ""  # địa chỉ tệp video trong CRM (zalo_video: đọc tệp rồi tải lên Zalo)

	@property
	def marker(self) -> str:
		"""Chuỗi duy nhất của lần đăng nằm trong nội dung bài (để đối chiếu sau khi hết giờ chờ)."""
		return urlparse(self.tracking_url).query

	def message(self) -> str:
		"""Caption kèm link theo dõi ở cuối (mọi định dạng Facebook, kể cả ảnh, để đối chiếu được)."""
		caption = (self.caption or "").strip()
		return f"{caption}\n\n{self.tracking_url}" if self.tracking_url else caption


# Facebook nhận nhiều loại hơn; giữ hai loại phổ biến mà máy quay và điện thoại đều ra
VIDEO_EXTS = (".mp4", ".mov")
ZALO_VIDEO_EXTS = (".mp4",)  # Zalo nhận MP4 (thử thật 23/11/2026; nguồn cộng đồng ghi thêm AVI)
PDF_EXTS = (".pdf",)
ZALO_FORMATS = ("zalo_article", "zalo_video", "zalo_pdf_link")


def public_file_url(file_url: str | None, exts: tuple[str, ...], label: str) -> str:
	"""URL tuyệt đối của tệp đăng kèm (video, PDF) trong CRM: đúng đuôi, công khai, còn trên đĩa hoặc trên kho S3.
	Ném PublishValidationError. Kiểm như ảnh (`public_image_url`), thêm kiểm đuôi."""
	file_url = str(file_url or "").strip()
	if not file_url:
		raise PublishValidationError(_("Thiếu {0} đăng kèm").format(_(label)))
	path = urlparse(file_url).path if file_url.startswith(("http://", "https://")) else file_url
	if os.path.splitext(path)[1].lower() not in exts:
		big = _(label)[:1].upper() + _(label)[1:]
		raise PublishValidationError(
			_("{0} phải là tệp {1}").format(big, ", ".join(e.lstrip(".").upper() for e in exts))
		)
	return public_image_url(file_url, what=label)


def public_image_url(file_url: str | None, what: str = "ảnh") -> str:
	"""URL tuyệt đối của ảnh trong CRM; ném PublishValidationError nếu ảnh riêng tư / không có trên đĩa / không phải File.
	`what`: tên loại tệp trong thông báo lỗi (ảnh, video, tài liệu PDF)."""
	file_url = str(file_url or "").strip()
	what = _(what)
	big = what[:1].upper() + what[1:]
	if not file_url:
		raise PublishValidationError(_("Thiếu {0}").format(what))
	if file_url.startswith(("http://", "https://")):
		if not file_url.startswith("https://"):
			raise PublishValidationError(_("{0} phải dùng https").format(big))
		return file_url
	if s3_media.is_public_url(file_url):  # ADR 0033: ảnh đã chuyển sang kho S3, CRM phát lại ở /omni-media/
		try:
			return s3_media.absolute_public_url(file_url)
		except s3_media.S3Error as e:
			raise PublishValidationError(str(e)) from None
	if file_url.startswith("/private/files/"):
		raise PublishValidationError(
			_("{0} {1} là tệp riêng tư: nền tảng không tải được. Tải lại {2} ở chế độ công khai").format(
				big, os.path.basename(file_url), what
			)
		)
	if not file_url.startswith("/files/"):
		raise PublishValidationError(_("Đường dẫn {0} không hợp lệ").format(what))
	row = frappe.db.get_value("File", {"file_url": file_url}, ["name", "is_private"], as_dict=True)
	if not row or row.is_private:
		raise PublishValidationError(
			_("Không tìm thấy {0} công khai {1}").format(what, os.path.basename(file_url))
		)
	path = frappe.get_site_path("public", file_url.lstrip("/"))
	if not os.path.exists(path):
		raise PublishValidationError(
			_("Tệp {0} {1} không còn trên máy chủ").format(what, os.path.basename(file_url))
		)
	return get_url(quote(file_url))  # tên tệp có dấu cách/tiếng Việt: mã hóa để nền tảng tải được


def build(target_name: str) -> Payload:
	"""Payload của một nền tảng đăng (đọc bài, ảnh); kiểm dữ liệu chung."""
	t = frappe.get_doc("Omni Content Target", target_name)
	try:
		item = frappe.get_doc("Omni Content Item", t.content_item)
	except ContentUnavailable as e:  # ADR 0036: MinIO ngừng là lỗi tạm, bộ đăng thử lại sau 1, 5, 15 phút
		frappe.clear_messages()
		raise ProviderError(str(e)) from None
	raw_images = [item.media] if item.media else []
	raw_images += [m.image for m in item.get("media_items") or [] if m.image]
	needs_images = t.post_format in ("fb_photo", "fb_multi_photo", *ZALO_FORMATS)
	images = [public_image_url(u) for u in raw_images] if needs_images else []
	video = ""
	if t.post_format == "fb_video":
		video = public_file_url(item.get("video"), VIDEO_EXTS, "video")
	elif t.post_format == "zalo_video":
		video = public_file_url(item.get("video"), ZALO_VIDEO_EXTS, "video")
	document = (
		public_file_url(item.get("document"), PDF_EXTS, "tài liệu PDF")
		if t.post_format in ("fb_pdf_link", "zalo_pdf_link")
		else ""
	)
	payload = Payload(
		target=t.name,
		platform=t.platform,
		post_format=t.post_format,
		channel=t.channel_account,
		title=(item.title or "").strip(),
		caption=(item.caption or "").strip(),
		tracking_url=t.tracking_url or "",
		images=images,
		video=video,
		document=document,
		video_file=str(item.get("video") or "") if t.post_format == "zalo_video" else "",
	)
	validate(payload)
	return payload


def validate(p: Payload) -> None:
	"""Kiểm trước khi đăng (Prompt 2 mục 5): caption rỗng, ảnh thiếu, tiêu đề Zalo quá dài."""
	if not p.caption:
		raise PublishValidationError(_("Caption rỗng"))
	if "[cần bổ sung]" in f"{p.title or ''} {p.caption}":
		raise PublishValidationError(_("Bài còn chỗ [cần bổ sung]"))
	if p.post_format == "fb_photo" and not p.images:
		raise PublishValidationError(_("Bài ảnh Facebook chưa có ảnh"))
	if p.post_format == "fb_multi_photo" and len(p.images) < 2:
		raise PublishValidationError(_("Bài nhiều ảnh cần ít nhất 2 ảnh"))
	if p.post_format == "fb_video" and not p.video:
		raise PublishValidationError(_("Bài video Facebook chưa có video"))
	if p.post_format == "fb_pdf_link" and not p.document:
		raise PublishValidationError(_("Bài PDF Facebook chưa có tài liệu PDF"))
	if p.post_format == "zalo_video" and not p.video:
		raise PublishValidationError(_("Bài viết video Zalo OA chưa có video"))
	if p.post_format == "zalo_pdf_link" and not p.document:
		raise PublishValidationError(_("Bài viết Zalo OA có link PDF chưa có tài liệu PDF"))
	if p.post_format in ZALO_FORMATS:
		if not p.images:
			raise PublishValidationError(_("Bài viết Zalo OA thiếu ảnh bìa"))
		if not p.title:
			raise PublishValidationError(_("Bài viết Zalo OA thiếu tiêu đề"))
		if len(p.title) > ZALO_TITLE_MAX:
			raise PublishValidationError(
				_("Tiêu đề Zalo dài {0} ký tự, tối đa {1}").format(len(p.title), ZALO_TITLE_MAX)
			)
