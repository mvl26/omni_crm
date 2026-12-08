"""Xóa tài liệu Kho tri thức từ trang /crm (gọi `frappe.client.delete`): quyền, dọn đoạn chỉ mục, tệp nguồn."""

from __future__ import annotations

import frappe
from frappe import client
from frappe.tests.utils import FrappeTestCase

from omni_crm.marketing import api, kb, roles

PREFIX = "TM336KB"
USERS = {"mgr": (f"{PREFIX.lower()}-mgr@example.com", roles.MANAGER), "usr": (f"{PREFIX.lower()}-usr@example.com", roles.USER)}


def cleanup() -> None:
	frappe.db.rollback()
	frappe.set_user("Administrator")
	for name in frappe.get_all(kb.DOCUMENT, filters={"title": ["like", f"{PREFIX}%"]}, pluck="name"):
		frappe.db.delete(kb.CHUNK, {"document": name})
		frappe.db.delete(kb.DOCUMENT, {"name": name})
	frappe.db.delete("File", {"file_name": ["like", f"{PREFIX.lower()}%"]})
	frappe.db.commit()


class TestKbDelete(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		roles.ensure_roles()
		for email, role in USERS.values():
			if not frappe.db.exists("User", email):
				frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": PREFIX, "send_welcome_email": 0, "roles": [{"role": role}]}
				).insert(ignore_permissions=True)
		frappe.db.commit()

	def setUp(self):
		cleanup()
		self.addCleanup(cleanup)

	def doc(self, with_file: bool = False) -> str:
		data = {"doctype": kb.DOCUMENT, "title": f"{PREFIX} tài liệu", "content": "Miyano cung ứng vật tư y tế.\n\nSPD gom về một đầu mối."}
		if with_file:
			f = frappe.get_doc(
				{"doctype": "File", "file_name": f"{PREFIX.lower()}-nguon.txt", "content": b"Miyano SPD", "is_private": 1}
			).insert(ignore_permissions=True)
			data = {"doctype": kb.DOCUMENT, "title": f"{PREFIX} tệp", "source_file": f.file_url}
		name = frappe.get_doc(data).insert(ignore_permissions=True).name
		kb.index_document(name)
		frappe.db.commit()
		return name

	def test_manager_deletes_document_and_chunks(self):
		name = self.doc()
		self.assertGreater(frappe.db.count(kb.CHUNK, {"document": name}), 0)
		frappe.set_user(USERS["mgr"][0])
		self.assertTrue(api.kb_overview()["can_delete"])
		client.delete(kb.DOCUMENT, name)
		frappe.set_user("Administrator")
		self.assertFalse(frappe.db.exists(kb.DOCUMENT, name))
		self.assertEqual(frappe.db.count(kb.CHUNK, {"document": name}), 0)

	def test_marketing_user_cannot_delete(self):
		name = self.doc()
		frappe.set_user(USERS["usr"][0])
		self.assertFalse(api.kb_overview()["can_delete"])
		with self.assertRaises(frappe.PermissionError):
			client.delete(kb.DOCUMENT, name)
		frappe.set_user("Administrator")
		self.assertTrue(frappe.db.exists(kb.DOCUMENT, name))

	def test_source_file_removed_with_document(self):
		name = self.doc(with_file=True)
		url = frappe.db.get_value(kb.DOCUMENT, name, "source_file")
		self.assertTrue(frappe.db.exists("File", {"file_url": url, "attached_to_name": name}))
		client.delete(kb.DOCUMENT, name)
		self.assertFalse(frappe.db.exists("File", {"file_url": url}))

	def test_deleted_document_no_longer_searchable(self):
		name = self.doc()
		self.assertTrue(any(p.document == name for p in kb.search("SPD đầu mối")))
		client.delete(kb.DOCUMENT, name)
		self.assertFalse(any(p.document == name for p in kb.search("SPD đầu mối")))
