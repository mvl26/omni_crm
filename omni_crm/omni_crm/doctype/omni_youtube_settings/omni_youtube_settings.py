"""Kênh YouTube của Marketing Hub (Single, ADR 0039). Logic kết nối ở `omni_crm.marketing.youtube.connect`."""

import frappe
from frappe import _
from frappe.model.document import Document


class OmniYouTubeSettings(Document):
	def onload(self) -> None:
		from omni_crm.marketing.youtube import connect

		self.redirect_uri = connect.redirect_uri()

	def validate(self) -> None:
		from omni_crm.marketing.youtube import connect

		self.redirect_uri = connect.redirect_uri()
		self.client_id = (self.client_id or "").strip()
		if self.client_id and not self.client_id.endswith(".apps.googleusercontent.com"):
			frappe.throw(_("Client ID của Google có đuôi .apps.googleusercontent.com"))
		self.category_id = (self.category_id or "28").strip()
		if not self.category_id.isdigit():
			frappe.throw(_("Mã danh mục video là số, ví dụ 28"))
		self.default_language = (self.default_language or "vi").strip() or "vi"
