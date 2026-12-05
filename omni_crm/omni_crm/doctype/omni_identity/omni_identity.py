import frappe
from frappe.model.document import Document


class OmniIdentity(Document):
	pass


def on_doctype_update() -> None:
	"""Ràng buộc duy nhất ở mức DB cho identity_key.

	Trường đã khai `unique` trong DocType: nếu không, mỗi lần Frappe dựng lại bảng theo meta (lưu Custom Field của bot
	kịch bản trên Omni Identity, ở cả cài app lẫn migrate) sẽ xóa chỉ mục duy nhất vì meta nói cột không duy nhất.
	Ở đây chỉ thêm `unique_identity_key` khi cột chưa có chỉ mục duy nhất nào, để không tạo chỉ mục trùng.
	"""
	if not frappe.db.get_column_index("tabOmni Identity", "identity_key", unique=True):
		frappe.db.add_unique("Omni Identity", ["identity_key"], "unique_identity_key")
