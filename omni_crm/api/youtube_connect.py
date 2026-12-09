"""API mỏng cho Omni YouTube Settings (ADR 0039): chuyển trình duyệt sang Google và về, kiểm tra, ngắt kết nối.

Logic ở `omni_crm.marketing.youtube.connect`; mọi hàm đòi Omni Admin / System Manager.
"""

from __future__ import annotations

import frappe

from omni_crm.marketing.youtube import connect


def _redirect(location: str) -> None:
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = location


@frappe.whitelist()
def start() -> None:
	"""Nút "Kết nối kênh YouTube": chuyển sang hộp thoại đăng nhập Google."""
	_redirect(connect.start_url())


@frappe.whitelist()
def callback(code: str | None = None, state: str | None = None, error: str | None = None, **_kwargs) -> None:
	"""Google chuyển về sau hộp thoại: có mã thì lưu kết nối rồi quay về form."""
	if error or not code:
		if not connect.cancel(state):
			frappe.throw(
				frappe._("Phiên kết nối YouTube không hợp lệ hoặc đã hết hạn"), frappe.PermissionError
			)
		_redirect(connect.form_url({"yt_connect_error": (error or "no_code")[:40]}))
		return
	connect.complete(code, state or "")
	_redirect(connect.form_url({"yt_connect": "ok"}))


@frappe.whitelist(methods=["POST"])
def check() -> dict:
	return connect.check()


@frappe.whitelist(methods=["POST"])
def disconnect() -> dict:
	return connect.disconnect()
