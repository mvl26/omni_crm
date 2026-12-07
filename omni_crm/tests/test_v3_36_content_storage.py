"""ADR 0036: nội dung bài marketing (Omni Content Item) trên kho S3, database chỉ giữ chỉ mục.

Dùng kho S3 giả trong bộ nhớ của `test_v3_33_media_storage` (không gọi MinIO thật).
"""

from __future__ import annotations

import json

import frappe

from omni_crm.marketing import s3_content, s3_media
from omni_crm.marketing.publisher import content
from omni_crm.marketing.publisher.errors import ProviderError
from omni_crm.omni_crm.report.kho_ảnh_minio import kho_ảnh_minio as report
from omni_crm.tests.test_v3_33_media_storage import ITEM, MediaCase, configure

CAPTION = "Miyano giới thiệu SPD"


def db_row(name: str) -> frappe._dict:
	"""Giá trị đang nằm trong database của bài (không qua document)."""
	return frappe.db.get_value(
		ITEM, name, ["caption", "quality_note", "landing_page", "title", "content_key", "content_hash"], as_dict=True
	)


class ContentCase(MediaCase):
	def setUp(self):
		super().setUp()
		s3_content.forget()
		self.addCleanup(s3_content.forget)

	def on(self) -> None:
		configure(enabled=1, content_on_s3=1)

	def off(self) -> None:
		configure(enabled=1, content_on_s3=0)

	def content_keys(self, name: str) -> list[str]:
		return sorted(k for k in self.s3.objects if k.startswith(f"omni-content-item/{name}/content/"))

	def stored(self, key: str) -> dict:
		return json.loads(self.s3.objects[key][0].decode())


class TestSwitchOff(ContentCase):
	def test_content_stays_in_database(self):
		self.off()
		name = self.item()
		row = db_row(name)
		self.assertEqual(row.caption, CAPTION)
		self.assertFalse(row.content_key)
		self.assertEqual(self.content_keys(name), [])
		self.assertEqual(frappe.get_doc(ITEM, name).caption, CAPTION)

	def test_not_configured_switch_ignored(self):
		configure(enabled=0, content_on_s3=1, endpoint_url="")
		name = self.item()
		self.assertEqual(db_row(name).caption, CAPTION)
		self.assertEqual(self.s3.objects, {})


class TestSaveAndRead(ContentCase):
	def test_insert_moves_content_out_of_database(self):
		self.on()
		name = self.item()
		row = db_row(name)
		self.assertIsNone(row.caption)
		self.assertIsNone(row.quality_note)
		self.assertIsNone(row.landing_page)
		self.assertEqual(row.title, "Bài thử ảnh")  # chỉ mục ở lại
		keys = self.content_keys(name)
		self.assertEqual(keys, [row.content_key])
		data = self.stored(keys[0])
		self.assertEqual(data["caption"], CAPTION)
		self.assertEqual(data["item"], name)
		self.assertEqual(data["schema"], s3_content.SCHEMA)
		self.assertEqual(self.s3.objects[keys[0]][1], "application/json")

	def test_get_doc_returns_content(self):
		self.on()
		name = self.item()
		s3_content.forget()
		doc = frappe.get_doc(ITEM, name)
		self.assertEqual(doc.caption, CAPTION)

	def test_edit_writes_new_object_and_keeps_old(self):
		self.on()
		name = self.item()
		first = db_row(name).content_key
		doc = frappe.get_doc(ITEM, name)
		doc.caption = "Bản sửa lần hai"
		doc.landing_page = "/spd/"
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		row = db_row(name)
		self.assertNotEqual(row.content_key, first)
		self.assertIsNone(row.caption)
		self.assertIsNone(row.landing_page)
		self.assertEqual(len(self.content_keys(name)), 2)
		self.assertEqual(self.stored(first)["caption"], CAPTION)
		s3_content.forget()
		again = frappe.get_doc(ITEM, name)
		self.assertEqual(again.caption, "Bản sửa lần hai")
		self.assertEqual(again.landing_page, "/spd/")

	def test_save_without_content_change_writes_nothing(self):
		self.on()
		name = self.item()
		doc = frappe.get_doc(ITEM, name)
		doc.funnel_stage = "Cân nhắc"
		before = dict(self.s3.objects)
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		self.assertEqual(len(self.content_keys(name)), 2)  # funnel_stage nằm trong bản chụp chỉ mục
		doc = frappe.get_doc(ITEM, name)
		doc.save(ignore_permissions=True)
		self.assertEqual(len(self.content_keys(name)), 2)
		self.assertTrue(set(before) <= set(self.s3.objects))

	def test_child_alt_text(self):
		self.on()
		a, b = self.upload().file_url, self.upload().file_url
		name = self.item(extra=[a, b])
		doc = frappe.get_doc(ITEM, name)
		doc.media_items[0].alt_text = "Kho vật tư"
		doc.media_items[1].alt_text = "Tủ SPD"
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		in_db = frappe.get_all("Omni Content Media", {"parent": name}, pluck="alt_text")
		self.assertEqual([v for v in in_db if v], [])
		s3_content.forget()
		doc = frappe.get_doc(ITEM, name)
		self.assertEqual([m.alt_text for m in doc.media_items], ["Kho vật tư", "Tủ SPD"])

	def test_score_reset_still_works(self):
		self.on()
		name = self.item()
		doc = frappe.get_doc(ITEM, name)
		doc.flags.score_via_ai = True
		doc.quality_score = 80
		doc.quality_note = "Tốt"
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		s3_content.forget()
		doc = frappe.get_doc(ITEM, name)
		self.assertEqual(doc.quality_note, "Tốt")
		doc.caption = "Nội dung khác"
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.quality_score, 0)
		self.assertIn("Chấm điểm lại", doc.quality_note)
		self.assertIsNone(db_row(name).quality_note)


class TestStorageDown(ContentCase):
	def test_save_refused_when_storage_down(self):
		self.on()
		self.s3.down = True
		with self.assertRaises(frappe.ValidationError):
			self.item()
		frappe.db.rollback()
		self.assertEqual(frappe.db.count(ITEM, {"title": "Bài thử ảnh", "caption": CAPTION}), 0)

	def test_edit_refused_keeps_old_content(self):
		self.on()
		name = self.item()
		key = db_row(name).content_key
		doc = frappe.get_doc(ITEM, name)
		doc.caption = "Không lưu được"
		self.s3.down = True
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
		frappe.db.rollback()
		self.s3.down = False
		s3_content.forget()
		self.assertEqual(db_row(name).content_key, key)
		self.assertEqual(frappe.get_doc(ITEM, name).caption, CAPTION)

	def test_read_raises_content_unavailable(self):
		self.on()
		name = self.item()
		s3_content.forget()
		self.s3.down = True
		with self.assertRaises(s3_content.ContentUnavailable):
			frappe.get_doc(ITEM, name)

	def test_publisher_treats_it_as_temporary(self):
		self.on()
		name = self.item()
		target = self.target(name, "Đã lên lịch")
		s3_content.forget()
		self.s3.down = True
		with self.assertRaises(ProviderError):
			content.build(target)

	def test_publisher_reads_caption_from_storage(self):
		self.on()
		name = self.item(media=self.upload().file_url)
		target = self.target(name, "Đã lên lịch")
		s3_content.forget()
		self.assertEqual(content.build(target).caption, CAPTION)


class TestNoCopyInDatabase(ContentCase):
	def test_version_has_no_content(self):
		self.on()
		name = self.item(extra=[self.upload().file_url])
		doc = frappe.get_doc(ITEM, name)
		doc.caption = "Câu rất riêng XYZ-0036"
		doc.title = "Tiêu đề mới"
		doc.media_items[0].alt_text = "Chú thích ABC-0036"
		doc.save(ignore_permissions=True, ignore_version=False)  # Frappe tắt ghi lịch sử khi chạy test
		frappe.db.commit()
		self.assertEqual(doc.caption, "Câu rất riêng XYZ-0036")  # document trả lại nội dung sau khi ghi lịch sử
		versions = frappe.get_all("Version", {"ref_doctype": ITEM, "docname": name}, pluck="data")
		self.assertTrue(versions)
		joined = " ".join(json.dumps(json.loads(v), ensure_ascii=False) for v in versions)
		self.assertIn("Tiêu đề mới", joined)  # chỉ mục vẫn có lịch sử
		self.assertIn("content_key", joined)
		self.assertNotIn("XYZ-0036", joined)
		self.assertNotIn("ABC-0036", joined)
		self.assertNotIn(CAPTION, joined)
		frappe.db.delete("Version", {"ref_doctype": ITEM, "docname": name})

	def test_deleted_document_has_no_content(self):
		self.on()
		name = self.item()
		key = db_row(name).content_key
		frappe.delete_doc(ITEM, name, ignore_permissions=True)
		frappe.db.commit()
		data = frappe.db.get_value("Deleted Document", {"deleted_doctype": ITEM, "deleted_name": name}, "data")
		self.assertTrue(data)
		self.assertNotIn(CAPTION, data)
		self.assertIn(key, self.s3.objects)  # object giữ lại làm thùng rác
		frappe.db.delete("Deleted Document", {"deleted_doctype": ITEM, "deleted_name": name})


class TestSwitchBackOff(ContentCase):
	def test_read_still_works_and_next_save_returns_to_database(self):
		self.on()
		name = self.item()
		self.off()
		s3_content.forget()
		doc = frappe.get_doc(ITEM, name)
		self.assertEqual(doc.caption, CAPTION)
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		row = db_row(name)
		self.assertEqual(row.caption, CAPTION)
		self.assertFalse(row.content_key)
		self.assertFalse(row.content_hash)


class TestMigration(ContentCase):
	def test_push_all_and_pull_back(self):
		self.off()
		a, b = self.item(), self.item()
		self.assertEqual(s3_content.push_all(dry_run=1, item=a)["found"], 1)
		self.assertEqual(db_row(a).caption, CAPTION)
		with self.assertRaises(frappe.ValidationError):
			s3_content.push_all(dry_run=0, item=a)  # công tắc còn tắt
		self.on()
		out = s3_content.push_all(dry_run=0, item=a)
		self.assertEqual((out["moved"], out["failed"]), (1, []))
		self.assertIsNone(db_row(a).caption)
		self.assertEqual(db_row(b).caption, CAPTION)  # chỉ bài được chọn
		s3_content.forget()
		self.assertEqual(frappe.get_doc(ITEM, a).caption, CAPTION)

		with self.assertRaises(frappe.ValidationError):
			s3_content.pull_back(dry_run=0, item=a)  # công tắc còn bật
		self.off()
		self.assertEqual(s3_content.pull_back(dry_run=1, item=a)["found"], 1)
		out = s3_content.pull_back(dry_run=0, item=a)
		self.assertEqual((out["restored"], out["failed"]), (1, []))
		row = db_row(a)
		self.assertEqual(row.caption, CAPTION)
		self.assertFalse(row.content_key)
		self.assertEqual(len(self.content_keys(a)), 1)  # object giữ nguyên

	def test_push_all_stops_when_storage_down(self):
		self.off()
		a = self.item()
		self.on()
		self.s3.down = True
		out = s3_content.push_all(dry_run=0, item=a)
		self.assertEqual(out["moved"], 0)
		self.assertEqual(len(out["failed"]), 1)
		self.assertEqual(db_row(a).caption, CAPTION)

	def test_pending_count(self):
		self.off()
		base = s3_content.pending_count()
		self.item()
		self.on()
		self.item()
		now = s3_content.pending_count()
		self.assertEqual(now["in_db"] - base["in_db"], 1)
		self.assertEqual(now["on_s3"] - base["on_s3"], 1)


class TestReport(ContentCase):
	def rows(self, name: str) -> dict[str, dict]:
		objects = [{"key": k, "size": len(v[0]), "modified": None} for k, v in self.s3.objects.items()]
		return {r["key"]: r for r in report.build_rows(objects) if r["content_item"] == name or name in r["key"]}

	def test_current_old_and_missing(self):
		self.on()
		name = self.item()
		first = db_row(name).content_key
		doc = frappe.get_doc(ITEM, name)
		doc.caption = "Bản hai"
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		current = db_row(name).content_key
		rows = self.rows(name)
		self.assertEqual(rows[current]["status"], report.OK)
		self.assertEqual(rows[first]["status"], report.OLD)
		self.assertNotIn(report.ORPHAN, {r["status"] for r in rows.values()})
		del self.s3.objects[current]
		self.assertEqual(self.rows(name)[current]["status"], report.MISSING)
