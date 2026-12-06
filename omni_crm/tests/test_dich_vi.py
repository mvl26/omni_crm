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

# Tab trống trong trang Lead, Deal (docs/12 UIUX-N-2): crm không bọc __() nên chưa có bản dịch nào.
TAB_TRONG = {
	"No Activities Found": "Chưa có hoạt động nào",
	"There are no activities to display here. Go ahead and make some changes.": (
		"Chưa có hoạt động nào để hiển thị. Thay đổi trên bản ghi sẽ hiện ở đây."
	),
	"No Emails Found": "Chưa có email nào",
	"No emails found in your inbox. New messages will appear here soon.": "Chưa có email nào. Email mới sẽ hiện ở đây.",
	"No Comments Found": "Chưa có bình luận nào",
	"Be the first to add one.": "Hãy viết bình luận đầu tiên.",
	"No Data Fields Added Yet": "Chưa có trường dữ liệu nào",
	"No data fields have been added yet.": "Chưa thêm trường dữ liệu nào.",
	"No Call History": "Chưa có cuộc gọi nào",
	"No recent calls to display. Log a call or call someone now!": (
		"Chưa có cuộc gọi gần đây. Ghi nhật ký cuộc gọi hoặc gọi cho khách ngay!"
	),
	"No Notes Found": "Chưa có ghi chú nào",
	"Nothing here for now. Add a note to keep track of things.": "Chưa có gì ở đây. Thêm ghi chú để ghi lại điều cần nhớ.",
	"No Tasks Found": "Chưa có công việc nào",
	"Nothing to do at the moment. Start organizing by adding one here.": (
		"Hiện chưa có việc gì. Thêm công việc để bắt đầu sắp xếp."
	),
	"No Attachments Found": "Chưa có tập tin đính kèm nào",
	"No files have been attached yet. Upload files to see them here.": (
		"Chưa có tập tin nào được đính kèm. Tải tập tin lên để xem ở đây."
	),
	"No WhatsApp Messages Found": "Chưa có tin nhắn WhatsApp nào",
	"Start a conversation now!": "Bắt đầu trò chuyện ngay!",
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

	def test_empty_activity_tabs_are_translated(self):
		merged = get_translations_from_apps("vi")
		for key, vi in TAB_TRONG.items():
			self.assertEqual(merged.get(key), vi, key)
