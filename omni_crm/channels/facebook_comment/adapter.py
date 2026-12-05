"""Adapter Facebook Comment (ADR 0038): bình luận trên bài của Trang.

Nhận: chỉ qua file của miyano-intake (`intake_files`, trường webhook `feed`), như Messenger: `verify_request` luôn từ chối,
`parse` không dùng.

Gửi (qua `queue_outbound` / `send_outbound` như mọi kênh), theo `message_kind` của tin ra:
- "Trả lời bình luận" (mặc định): trả lời công khai dưới bình luận `reply_to_mid` (`POST /{comment-id}/comments`);
- "Nhắn riêng": một tin Messenger tới người viết bình luận (`recipient.comment_id`), một lần, trong 7 ngày.
Bình luận đích được điền lúc xếp hàng (`comments.with_target`); lúc gửi kiểm lại khách chưa gỡ bình luận.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

from omni_crm.channels.facebook_comment import comments, worker_hooks
from omni_crm.channels.facebook_comment.client import CommentClient
from omni_crm.channels.meta_messenger.client import PERMANENT, WINDOW, MessengerError
from omni_crm.channels.registry import register_adapter
from omni_crm.ingest.events import InboundEvent, OutboundRequest

CHANNEL_TYPE = comments.CHANNEL_TYPE


class FacebookCommentAdapter:
	"""Kênh bình luận trên bài của một Trang."""

	channel_type = CHANNEL_TYPE

	def verify_request(self, raw_body: bytes, headers: dict, channel_doc) -> bool:
		"""Không nhận webhook trực tiếp (bình luận vào qua file intake): luôn từ chối."""
		return False

	def parse(self, raw_body: bytes, headers: dict, channel_doc) -> list[InboundEvent]:
		"""Không dùng: bình luận vào qua intake_files.mapper."""
		return []

	def can_send_now(self, identity_doc, channel_doc, source: str = "Sale") -> tuple[bool, str]:
		"""Trả lời công khai không có cửa sổ thời gian: chỉ cần kênh bật chiều ra và khách đã từng bình luận."""
		if channel_doc is not None and not channel_doc.get("outbound_enabled"):
			return False, _("Kênh bình luận Facebook đã tắt chiều ra")
		if not identity_doc.get("last_inbound_at"):
			return False, _("Khách chưa bình luận trên bài của Trang")
		return True, ""

	def send(self, req: OutboundRequest, channel_doc) -> str:
		"""Đăng câu trả lời công khai hoặc nhắn riêng; trả mã Meta (comment_id hoặc mã tin Messenger)."""
		extras = getattr(req, "extras", None) or {}
		kind = extras.get("message_kind") or comments.KIND_REPLY
		target = extras.get("quote_mid") or comments.target_comment(req.identity)
		if not target:
			raise MessengerError(None, PERMANENT, _("Không biết trả lời bình luận nào"))
		if getattr(req, "attachment", None):
			raise MessengerError(None, PERMANENT, _("Chưa hỗ trợ gửi ảnh/tệp khi trả lời bình luận"))
		try:
			comments.check_target(req.channel, target, kind, req.identity, (req.meta or {}).get("outbound"))
		except frappe.ValidationError as e:
			# Khách gỡ bình luận / quá hạn nhắn riêng trong lúc tin chờ gửi: chặn, không thử lại
			raise MessengerError(None, WINDOW, str(e)) from e
		client = CommentClient(channel_doc)
		if kind == comments.KIND_PRIVATE:
			return client.private_reply(target, req.text)
		return client.reply(target, req.text)

	# Điểm nối với worker (không thuộc Protocol bắt buộc)
	def prepare_batch(self, msgs: list[Any], channel_doc) -> list[Any]:
		return worker_hooks.prepare_batch(msgs, channel_doc)

	def after_resolve(self, res: Any, msgs: list[Any], channel_doc) -> None:
		worker_hooks.after_resolve(res, msgs, channel_doc)


ADAPTER_CLASS = FacebookCommentAdapter
register_adapter(CHANNEL_TYPE, FacebookCommentAdapter())
