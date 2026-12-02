"""Ảnh thêm của bài đăng (bảng con, V3-10)."""

from frappe.model.document import Document

from omni_crm.marketing import s3_content


class OmniContentMedia(Document):
	# ADR 0036: chú thích ảnh của bài đã ở kho S3 không ghi vào database
	def db_insert(self, *args, **kwargs) -> None:
		with s3_content.stripped_child(self):
			super().db_insert(*args, **kwargs)

	def db_update(self) -> None:
		with s3_content.stripped_child(self):
			super().db_update()
