"""Thiết lập kho tệp mã hóa của CRM (Single, ADR 0037). Chỉ có công tắc; địa chỉ, tài khoản và khóa chủ ở
/etc/miyano-kho-tep/crm.conf và crm.kek trên máy chủ CRM (`omni_crm.kho_tep.cau_hinh`)."""

import frappe
from frappe import _
from frappe.model.document import Document


class OmniKhoTepSettings(Document):
	def validate(self) -> None:
		if (self.luu_bai_bat or self.tep_bat) and self.has_value_changed_any(("luu_bai_bat", "tep_bat")):
			from omni_crm.kho_tep import cau_hinh

			try:
				cau_hinh.doc()
			except cau_hinh.CauHinhLoi as e:
				frappe.throw(_("Chưa bật được: {0}. Làm theo tài liệu 40 mục 10 trước.").format(e))

	def has_value_changed_any(self, fields) -> bool:
		return any(self.has_value_changed(f) for f in fields)
