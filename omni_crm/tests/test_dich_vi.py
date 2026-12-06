"""Bản dịch tiếng Việt của omni_crm ghi đè đúng các chuỗi dịch sai của crm/frappe."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.translate import get_translation_dict_from_file, get_translations_from_apps

# crm/locale/vi.po và frappe/locale/vi.po dịch "Delete" thành "Đã cập nhật giá trị mặc định": nút xóa màu đỏ
# trên /crm (và trên Desk) mang nhãn sai nghĩa. Khóa có ngữ cảnh là dạng "chuỗi:ngữ cảnh" của frappe.
DELETE_KEYS = ("Delete", "Delete:Button in list view actions menu", "Delete:Button in web form")

# Bảng thông báo trống của /crm (docs/12 UIUX-K-1): crm có bản dịch tiêu đề, chưa có câu mô tả.
THONG_BAO_TRONG = {
	"No New Notifications": "Không có thông báo mới nào",
	"You have no new notifications": "Bạn không có thông báo mới",
}


class TestDichVi(FrappeTestCase):
	def test_vi_csv_translates_delete_as_xoa(self):
		path = frappe.get_app_path("omni_crm", "translations", "vi.csv")
		table = get_translation_dict_from_file(path, "vi", "omni_crm")
		for key in DELETE_KEYS:
			self.assertEqual(table.get(key), "Xóa", key)

	def test_omni_crm_wins_over_crm_and_frappe_for_delete(self):
		apps = frappe.get_installed_apps()
		self.assertGreater(apps.index("omni_crm"), apps.index("crm"))
		merged = get_translations_from_apps("vi")
		for key in DELETE_KEYS:
			self.assertEqual(merged.get(key), "Xóa", key)

	def test_empty_notifications_panel_is_translated(self):
		merged = get_translations_from_apps("vi")
		for key, vi in THONG_BAO_TRONG.items():
			self.assertEqual(merged.get(key), vi, key)
