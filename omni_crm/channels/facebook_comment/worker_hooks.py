"""Phần xử lý riêng của kênh bình luận trong worker (ADR 0038), cùng khuôn với channels/meta_messenger/worker_hooks.py.

- `prepare_batch` (trước resolver): bỏ echo của câu trả lời chính CRM đã đăng (đã có Omni Outbound Message cùng mã).
- `after_resolve` (sau resolver): câu Trang trả lời trên Facebook (ngoài CRM) thành Omni Outbound Message `Sent`, loại
  "Trả lời bình luận"; Lead còn tên tạm được đổi sang tên Facebook của người bình luận.
"""

from __future__ import annotations

from typing import Any

import frappe

from omni_crm.channels.meta_messenger.worker_hooks import _is_own_send, _profile_of, rename_placeholder_lead

OUTBOUND = "Omni Outbound Message"
ECHO = "oa_echo"
KIND_REPLY = "Trả lời bình luận"


def prepare_batch(msgs: list[Any], channel_doc: Any) -> list[Any]:
	"""Bỏ echo của câu trả lời CRM đã đăng; trả các tin còn lại cho resolver."""
	return [m for m in msgs if not (m.event_type == ECHO and _is_own_send(m))]


def _create_echo_outbound(msg: Any, res: Any) -> None:
	if _is_own_send(msg):
		return
	frappe.get_doc(
		{
			"doctype": OUTBOUND,
			"channel": msg.channel,
			"identity": res.identity,
			"lead": res.lead,
			"text": msg.text,
			"source": "Sale",
			"status": "Sent",
			"message_kind": KIND_REPLY,
			"reply_to_mid": frappe.db.get_value("Omni Inbound Message", msg.name, "reply_to_mid"),
			"external_message_id": msg.external_message_id,
			"sent_at": msg.received_at,
		}
	).insert(ignore_permissions=True)


def after_resolve(res: Any, msgs: list[Any], channel_doc: Any) -> None:
	"""Ghi câu Trang trả lời ngoài CRM thành tin ra `Sent`; đổi tên tạm của Lead theo tên người bình luận."""
	for m in msgs:
		if m.event_type == ECHO:
			_create_echo_outbound(m, res)
	names = [_profile_of(m).get("display_name") for m in msgs if m.event_type != ECHO]
	name = next((n for n in names if n), None)
	if name:
		rename_placeholder_lead(res.lead, name)
