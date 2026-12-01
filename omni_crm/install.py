"""Thiết lập khi cài app."""

import frappe


def after_install() -> None:
	"""Lưu Omni Settings với mặc định an toàn (sandbox_mode = 1); tạo dữ liệu mà site đang chạy có nhờ migrate.

	Khi cài app, Frappe đánh dấu mọi patch là đã chạy mà không chạy, và không gọi after_migrate. Site mới (CI, máy thử)
	vì thế thiếu giai đoạn B2B (patch v2.add_b2b_sales_stages) và phiên bản câu lệnh bot được ghim. Cả hai hàm dưới đây
	chỉ THÊM phần còn thiếu, chạy lại được.
	"""
	settings = frappe.get_doc("Omni Settings")
	settings.sandbox_mode = 1
	settings.flags.ignore_permissions = True
	settings.save()

	from omni_crm.prospect.stages import ensure_stages

	ensure_stages()
	after_migrate()


def after_migrate() -> None:
	"""Ghi phiên bản câu lệnh bot mới nhất vào Omni Settings (trường chỉ đọc)."""
	from omni_crm.bot.prompts.loader import sync_settings

	sync_settings()
