"""Lớp File của omni_crm (`override_doctype_class`, ADR 0037): thêm tệp trong kho mã hóa `/kho-tep/<mã>`.

Frappe v15 có hook ghi (`write_file`) và xóa (`delete_file_data_content`) nhưng KHÔNG có hook đọc: `get_content()` luôn
mở tệp trên đĩa. Thư CRM gửi kèm tệp đính kèm của Lead/Deal đọc tệp bằng `get_content()` (Email Queue), nên phải ghi đè
lớp File. Mọi hàm ở đây chỉ đổi hành vi khi `file_url` là `/kho-tep/...` hoặc khi tệp mới được `tep_lead_deal`
nhận vào kho; mọi File khác (Data Import, tệp Messenger/Zalo/intake, ảnh marketing, /omni-media/) đi đúng đường cũ của
Frappe (`super()`).

Tệp kho được Frappe coi như "tệp từ xa" (`is_remote_file`): không kiểm đường trên đĩa, không chuyển thư mục khi đổi
riêng tư/công khai, không tính lại hash từ đĩa, không gộp với tệp trùng nội dung.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.core.doctype.file.file import File

from omni_crm.kho_tep import tep_lead_deal as tl


class OmniKhoFile(File):
	@property
	def is_remote_file(self):
		if tl.la_kho(self.file_url):
			return True
		return File.is_remote_file.fget(self)

	def before_insert(self):
		# Bản chép (ghi chú, thư) trỏ vào tệp kho có sẵn: không gộp với tệp trùng, không đọc đĩa
		if tl.la_kho(self.file_url):
			self.flags.ignore_duplicate_entry_error = True
		return super().before_insert()

	def save_file(self, content=None, decode=False, ignore_existing_file_check=False, overwrite=False):
		if tl.la_kho(self.file_url) and content is not None:
			# Ghi đè nội dung tệp kho (ví dụ nút "Optimize" ảnh của Desk) sẽ để lại bản rõ trên đĩa: không cho.
			frappe.throw(_("Tệp trong kho mã hóa không sửa nội dung được: tải tệp mới lên"))
		if self.flags.get("omni_kho") is None and not self.file_url:
			self.flags.omni_kho = tl.nhan_tep_moi(self)
			if self.flags.omni_kho and content:
				from frappe.core.doctype.file.utils import decode_file_content

				tl.kiem_loai(self.file_name, decode_file_content(content) if decode else content)
		if self.flags.get("omni_kho"):
			self.flags.ignore_duplicate_entry_error = True
			ignore_existing_file_check = True  # không dùng lại tệp trùng nội dung đang nằm trên đĩa
		return super().save_file(
			content=content,
			decode=decode,
			ignore_existing_file_check=ignore_existing_file_check,
			overwrite=overwrite,
		)

	def save_file_on_filesystem(self):
		if not self.flags.get("omni_kho"):
			return super().save_file_on_filesystem()
		if isinstance(self._content, str):
			self._content = self._content.encode()
		# Không gọi check_content của Frappe: theo chính sách chung, PDF có JavaScript vẫn lưu nhưng thành "có thể chạy
		# mã" (chỉ tải về, có cảnh báo), do chinh_sach.kiem kiểm kỹ hơn pdf_contains_js của Frappe.
		self.file_url = tl.luu(self, self._content)
		# Bỏ content_hash: khi ai đó đổi riêng tư/công khai một tệp TRÊN ĐĨA trùng nội dung, Frappe
		# (update_existing_file_docs) trỏ mọi File cùng content_hash sang đường đĩa của tệp đó: tệp kho sẽ bị kéo theo.
		self.content_hash = None
		self.flags.omni_kho_tin_cay = True
		return {"file_name": self.file_name, "file_url": self.file_url}

	def validate(self):
		super().validate()
		if (
			tl.la_kho(self.file_url)
			and self.has_value_changed("file_url")
			and not self.flags.get("omni_kho_tin_cay")
		):
			tl.kiem_quyen_tham_chieu(self)

	def get_content(self) -> bytes:
		if tl.la_kho(self.file_url) and not self.get("content"):
			data = tl.doc_noi_dung(self.file_url)
			self._content = data
			try:  # giống Frappe: tệp chữ trả str, tệp nhị phân trả bytes
				self._content = data.decode()
			except UnicodeDecodeError:
				pass
			return self._content
		return super().get_content()

	def get_full_path(self):
		if tl.la_kho(self.file_url):
			return self.file_url  # không có đường trên đĩa
		return super().get_full_path()

	def exists_on_disk(self):
		if tl.la_kho(self.file_url):
			return False
		return super().exists_on_disk()

	def validate_file_on_disk(self):
		if tl.la_kho(self.file_url):
			return True
		return super().validate_file_on_disk()

	def delete_file_data_content(self, only_thumbnail=False):
		if tl.la_kho(self.file_url):
			tl.giai_phong(self)
			return
		return super().delete_file_data_content(only_thumbnail=only_thumbnail)
