"""Bài của Trang Facebook có bình luận khách (ADR 0038). Hệ thống ghi (channels/facebook_comment/posts.py), không sửa tay."""

from frappe.model.document import Document


class OmniFacebookPost(Document):
	"""Một bài của Trang; tên là mã bài `<page_id>_<post_id>`."""

	pass
