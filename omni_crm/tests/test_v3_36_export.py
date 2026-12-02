"""Xuất chiến dịch marketing ra Excel kèm ảnh (nội dung và ảnh đọc từ kho S3 giả)."""

from __future__ import annotations

import io

import frappe
from openpyxl import load_workbook

from omni_crm.marketing import api, export, s3_content, s3_media
from omni_crm.tests.test_v3_33_media_storage import ITEM, MediaCase, configure

CAPTION = "Miyano giới thiệu SPD"


class ExportCase(MediaCase):
	def setUp(self):
		super().setUp()
		s3_content.forget()
		self.addCleanup(s3_content.forget)
		configure(enabled=1, content_on_s3=1)

	def book(self, campaign: str):
		return load_workbook(io.BytesIO(export.to_xlsx(export.campaign_data(campaign))))

	def campaign_of(self, item: str) -> str:
		return frappe.db.get_value(ITEM, item, "campaign")

	def offloaded_item(self, extra=0) -> str:
		"""Bài có ảnh bìa (và ảnh thêm) đã chuyển lên kho S3 giả, nội dung cũng ở kho."""
		name = self.item(media=self.upload().file_url, extra=[self.upload().file_url for _ in range(extra)])
		s3_media.offload_item(name)
		frappe.db.commit()
		s3_content.forget()
		return name


class TestExport(ExportCase):
	def test_rows_content_and_embedded_image(self):
		name = self.offloaded_item()
		self.assertTrue(frappe.db.get_value(ITEM, name, "media").startswith("/omni-media/"))
		self.assertIsNone(frappe.db.get_value(ITEM, name, "caption"))  # nội dung không còn trong database
		self.target(name, "Đã lên lịch")
		wb = self.book(self.campaign_of(name))
		self.assertEqual(wb.sheetnames, ["Chien dich", "Bai dang"])
		ws = wb["Bai dang"]
		self.assertEqual(ws.max_row, 2)
		row = [c.value for c in ws[2]]
		self.assertEqual(row[0], name)
		self.assertEqual(row[1], "Bài thử ảnh")
		self.assertEqual(row[7], CAPTION)
		self.assertIn("Zalo", row[6])
		self.assertIn("Đã lên lịch", row[6])
		self.assertIn("/omni-media/", row[10])
		self.assertEqual(len(ws._images), 1)
		info = wb["Chien dich"]
		self.assertEqual(info["B1"].value, frappe.db.get_value("Omni Campaign", self.campaign_of(name), "campaign_name"))

	def test_extra_images_up_to_limit(self):
		name = self.offloaded_item(extra=5)
		ws = self.book(self.campaign_of(name))["Bai dang"]
		self.assertEqual(len(ws._images), export.MAX_IMAGES)
		self.assertEqual(str(ws[2][10].value).count("\n") + 1, 6)  # liên kết đủ cả 6 ảnh

	def test_missing_image_does_not_break_export(self):
		name = self.offloaded_item()
		for key in [k for k in self.s3.objects if not s3_content.is_content_key(k)]:
			del self.s3.objects[key]
		ws = self.book(self.campaign_of(name))["Bai dang"]
		self.assertEqual(len(ws._images), 0)
		self.assertIn("không tải được ảnh", ws[2][len(export.POST_HEADERS)].value)
		self.assertEqual(ws[2][7].value, CAPTION)

	def test_post_without_image(self):
		name = self.item()
		ws = self.book(self.campaign_of(name))["Bai dang"]
		self.assertEqual(len(ws._images), 0)
		self.assertEqual(ws[2][7].value, CAPTION)

	def test_storage_down_fails_clearly(self):
		name = self.item()
		campaign = self.campaign_of(name)
		s3_content.forget()
		self.s3.down = True
		with self.assertRaises(s3_content.ContentUnavailable):
			export.campaign_data(campaign)


class TestExportApi(ExportCase):
	def test_download_response(self):
		name = self.offloaded_item()
		api.export_campaign(self.campaign_of(name))
		res = frappe.local.response
		self.assertEqual(res.type, "binary")
		self.assertTrue(res.filename.endswith(".xlsx"))
		self.assertTrue(res.filename.isascii())
		self.assertEqual(res.filecontent[:2], b"PK")

	def test_unknown_campaign(self):
		with self.assertRaises(frappe.DoesNotExistError):
			api.export_campaign("khong-co-chien-dich-nay")

	def test_user_without_role_refused(self):
		name = self.item()
		campaign = self.campaign_of(name)
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				api.export_campaign(campaign)
		finally:
			frappe.set_user("Administrator")


class TestWord(ExportCase):
	def word(self, campaign: str):
		from docx import Document

		return Document(io.BytesIO(export.to_docx(export.campaign_data(campaign))))

	def text(self, doc) -> str:
		cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
		return "\n".join([p.text for p in doc.paragraphs] + cells)

	def test_content_and_images(self):
		name = self.offloaded_item(extra=1)
		self.target(name, "Đã lên lịch")
		campaign = self.campaign_of(name)
		doc = self.word(campaign)
		text = self.text(doc)
		self.assertIn(frappe.db.get_value("Omni Campaign", campaign, "campaign_name"), text)
		self.assertIn("1. Bài thử ảnh", text)
		self.assertIn(CAPTION, text)
		self.assertIn("Đã lên lịch", text)
		self.assertIn("/omni-media/", text)
		self.assertEqual(len(doc.inline_shapes), 2)

	def test_missing_image_and_no_image(self):
		name = self.offloaded_item()
		for key in [k for k in self.s3.objects if not s3_content.is_content_key(k)]:
			del self.s3.objects[key]
		doc = self.word(self.campaign_of(name))
		self.assertEqual(len(doc.inline_shapes), 0)
		self.assertIn("không tải được ảnh", self.text(doc))
		self.assertIn(CAPTION, self.text(doc))

	def test_api_formats(self):
		name = self.item()
		campaign = self.campaign_of(name)
		api.export_campaign(campaign, fmt="docx")
		res = frappe.local.response
		self.assertTrue(res.filename.endswith(".docx"))
		self.assertEqual(res.filecontent[:2], b"PK")
		api.export_campaign(campaign)
		self.assertTrue(frappe.local.response.filename.endswith(".xlsx"))
		with self.assertRaises(frappe.ValidationError):
			api.export_campaign(campaign, fmt="pdf")
