"""D3 (ADR 0038): bot tự nhắn riêng câu mở đầu cho bình luận hỏi giá hoặc hỏi sản phẩm.

Chạy khi lượt bình luận xử lý xong: sau phân tích (có ý định của bot phân tích) hoặc ngay sau lượt khi bot phân tích tắt
(chỉ dựa vào lời khách). Khách trả lời tin này trong Messenger thì luồng Messenger (bot kịch bản) chạy tiếp như mọi tin.

Điều kiện gửi (đều phải đủ):
- công tắc `fb_comment_private_reply_mode = Auto` và khóa hạ tầng `omni_auto_send_allowed` mở;
- bình luận cuối của lượt là của khách, không phải bình luận nạp lại, còn trong 7 ngày, chưa được nhắn riêng;
- lời khách nhắc giá, hoặc bot phân tích xếp ý định hỏi phí / đề xuất / gói / vận hành (không phải khiếu nại);
- bot không đang tạm dừng với khách và khách chưa được bot nhắn riêng trong 7 ngày qua.
Tin đi bằng `source="System"` (không phải tin Bot của nháp), loại "Nhắn riêng". Không ném lỗi ra ngoài; lỗi chỉ lùi về
savepoint của chính nó.
"""

from __future__ import annotations

import re
from typing import Any

import frappe
from frappe.utils import add_to_date, now_datetime

from omni_crm import flags
from omni_crm.bot import guards, intents
from omni_crm.channels.facebook_comment import comments

TRIGGER_INTENTS = frozenset({intents.FEE, intents.PROPOSAL, intents.PACKAGE, intents.OPERATION})
# Lời hỏi sản phẩm hay gặp dưới bài (có dấu, tránh nhầm "gia"/"ban" không dấu)
PRODUCT_WORDS = re.compile(
	r"(sản phẩm|báo giá|xin giá|giá bao nhiêu|bao nhiêu tiền|còn hàng|đặt hàng|mua ở đâu|tư vấn|\binbox\b|\bib\b|"
	r"check ib|cho xin thông tin)",
	re.IGNORECASE,
)
RECENT_DAYS = comments.PRIVATE_REPLY_DAYS
SAVEPOINT = "omni_fb_private_reply"  # lỗi ở đây không được rollback việc của người gọi (after_analyze, post_batch_hooks)


def wants_private_reply(text: str, intent: str | None) -> bool:
	"""Bình luận hỏi giá hoặc sản phẩm (theo lời khách hoặc ý định bot phân tích); khiếu nại thì không."""
	normalized = intents.normalize(intent) if intent else None
	if normalized == intents.COMPLAINT:
		return False
	if normalized in TRIGGER_INTENTS:
		return True
	return "hoi_gia" in guards.sensitive_topics(text) or bool(PRODUCT_WORDS.search(text or ""))


def _recent_private(identity: str) -> bool:
	return bool(
		frappe.db.exists(
			comments.OUTBOUND,
			{
				"identity": identity,
				"message_kind": comments.KIND_PRIVATE,
				"source": "System",
				"status": ["in", list(comments.LIVE_STATUSES)],
				"creation": [">", add_to_date(now_datetime(), days=-RECENT_DAYS)],
			},
		)
	)


def on_batch(batch_id: str, lead: str | None, intent: str | None = None) -> str:
	"""Thử tự nhắn riêng cho lượt bình luận `batch_id`; trả mã kết quả (để test và nhật ký). Commit khi đã xếp tin."""
	try:
		if flags.fb_comment_private_reply_mode() != "Auto":
			return "tat"
		rows: list[Any] = frappe.get_all(
			comments.INBOUND,
			filters={"batch_id": batch_id, "channel_type": comments.CHANNEL_TYPE},
			fields=[
				"name",
				"event_type",
				"text",
				"identity",
				"channel",
				"external_message_id",
				"sender_profile",
			],
			order_by="received_at asc",
		)
		if not rows:
			return "khong_phai_binh_luan"
		if not flags.auto_send_infra_allowed():
			return "khoa_ha_tang"
		last = rows[-1]
		if last.event_type != "message" or not last.identity or not lead:
			return "khong_co_binh_luan_khach"
		if '"nap_lai"' in (last.sender_profile or ""):
			return "nap_lai"
		text = "\n".join(r.text for r in rows if r.event_type == "message" and (r.text or "").strip())
		if not wants_private_reply(text, intent):
			return "khong_hoi"
		from omni_crm.bot import handoff

		if handoff.is_bot_paused(last.identity):
			return "bot_tam_dung"
		if _recent_private(last.identity):
			return "da_nhan_gan_day"
		frappe.db.savepoint(SAVEPOINT)
		comments.queue_private_reply(
			last.channel, last.external_message_id, flags.fb_comment_private_reply_text(), source="System"
		)
		frappe.db.commit()
		return "da_xep"
	except frappe.ValidationError:
		_rollback()
		return "khong_gui_duoc"  # quá 7 ngày, đã nhắn, khách gỡ bình luận...
	except Exception:
		_rollback()
		frappe.log_error(title="Omni: lỗi tự nhắn riêng cho bình luận", message=f"batch_id={batch_id}")
		return "loi"


def _rollback() -> None:
	"""Lùi về savepoint nếu đã đặt (lỗi trước đó thì chưa ghi gì, không cần lùi)."""
	try:
		frappe.db.rollback(save_point=SAVEPOINT)
	except Exception:
		pass
