"""Khởi tạo một lần nhiệt độ khách cho view Phễu (ADR 0037): New/Contacted -> Lạnh, Nurture -> Ấm, Qualified -> Nóng.

Fixtures chỉ được nạp SAU các patch, nên patch tự tạo hai trường (cùng định nghĩa với fixtures) trước khi điền.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

LEAD = "CRM Lead"
BY_STATUS = {"Nurture": "Ấm", "Qualified": "Nóng"}
FIELDS = {
	LEAD: [
		{
			"fieldname": "omni_temperature",
			"fieldtype": "Select",
			"label": "Nhiệt độ khách (phễu)",
			"options": "Lạnh\nẤm\nNóng",
			"default": "Lạnh",
			"insert_after": "omni_first_channel",
			"description": "Cột của Lead trong view Phễu: Lạnh, Ấm, Nóng",
			"module": "Omni CRM",
		},
		{
			"fieldname": "omni_estimated_value",
			"fieldtype": "Currency",
			"label": "Dự toán đơn (VND)",
			"non_negative": 1,
			"insert_after": "omni_temperature",
			"module": "Omni CRM",
		},
	]
}


def execute():
	create_custom_fields(FIELDS, update=True)
	frappe.db.sql(f"update `tab{LEAD}` set omni_temperature = 'Lạnh' where ifnull(omni_temperature, '') = ''")
	for status, temperature in BY_STATUS.items():
		frappe.db.sql(
			f"update `tab{LEAD}` set omni_temperature = %s where status = %s and omni_temperature = 'Lạnh'",
			(temperature, status),
		)
