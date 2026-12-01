"""Chỗ API của Frappe v15 đổi giữa các bản nhỏ; gọi qua đây để mã chạy được trên cả bản cũ và bản mới."""

from __future__ import annotations

from typing import Any


def assign_to_add(args: dict[str, Any]) -> Any:
	"""Giao việc (ToDo) bỏ qua kiểm quyền, như `assign_to.add(args, ignore_permissions=True)` của Frappe 15 bản cũ.

	Frappe 15 bản mới (đã gặp ở 15.128.0) bỏ tham số `ignore_permissions` khỏi hàm whitelist `add` (gọi từ mã sẽ lỗi
	"unexpected keyword argument") và chuyển phần việc sang hàm `_add(args, ignore_permissions=...)`.
	"""
	from frappe.desk.form import assign_to

	inner = getattr(assign_to, "_add", None)
	if inner is not None:
		return inner(args, ignore_permissions=True)
	return assign_to.add(args, ignore_permissions=True)
