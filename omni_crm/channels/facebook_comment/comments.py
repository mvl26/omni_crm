"""Lưu và cập nhật bình luận trên bài của Trang (ADR 0038 mục 2, 3, 6).

- `save`: bình luận mới (đã ánh xạ thành InboundEvent ở `intake_files.mapper`) -> Omni Inbound Message qua cổng tiếp nhận,
  gắn bài (`fb_post`), bình luận cha (`reply_to_mid`) và trạng thái "Hiện".
- `apply_action`: sửa / ẩn / hiện / gỡ một bình luận đã có -> cập nhật bản ghi, không tạo tin mới.
- `target_comment`: bình luận mà một tin ra sẽ trả lời (tin được chọn, nếu không thì bình luận cuối của khách).
- `queue_private_reply`: xếp tin nhắn riêng (một lần cho mỗi bình luận, trong 7 ngày) qua `queue_outbound`.
- `set_hidden`: ẩn/hiện ngay trên Facebook rồi ghi trạng thái; có ghi nhật ký người làm.
"""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from typing import Any

import frappe
from frappe import _
from frappe.utils import get_datetime, now_datetime

from omni_crm import flags
from omni_crm.crm_bridge import timeline
from omni_crm.ingest import gateway
from omni_crm.ingest.events import InboundEvent, OutboundRequest

CHANNEL_TYPE = "Facebook Comment"
INBOUND = "Omni Inbound Message"
OUTBOUND = "Omni Outbound Message"
ECHO = "oa_echo"
VISIBLE, HIDDEN, REMOVED = "Hiện", "Đã ẩn", "Khách đã gỡ"
KIND_REPLY, KIND_PRIVATE = "Trả lời bình luận", "Nhắn riêng"
KINDS = (KIND_REPLY, KIND_PRIVATE)
ACTION_STATE = {"hide": HIDDEN, "unhide": VISIBLE, "remove": REMOVED}
PRIVATE_REPLY_DAYS = 7
LIVE_STATUSES = ("Queued", "Sent")  # tin nhắn riêng đã xếp hoặc đã gửi: không xếp thêm
MAX_TEXT = 100_000
POST_PREFIX = (
	"post:"  # external_sender_id của bình luận không gắn được khách (thiếu `from`, Trang tự bình luận)
)


def dedupe_key(channel: str, comment_id: str) -> str:
	return f"{channel}:{comment_id}"


def find(channel: str, comment_id: str | None, fields: list[str] | None = None) -> Any:
	"""Bản ghi Omni Inbound Message của một bình luận (theo khóa chống trùng); None nếu chưa có."""
	if not comment_id:
		return None
	return frappe.db.get_value(
		INBOUND,
		{"dedupe_key": dedupe_key(channel, comment_id)},
		fields
		or [
			"name",
			"identity",
			"lead",
			"event_type",
			"external_message_id",
			"external_sender_id",
			"fb_post",
			"fb_comment_state",
			"fb_comment_state_at",
			"received_at",
		],
		as_dict=True,
	)


def _profile(event: InboundEvent) -> dict:
	return event.sender_profile if isinstance(event.sender_profile, dict) else {}


def save(channel: str, event: InboundEvent) -> str:
	"""Lưu một bình luận mới; trả "moi" / "trung" / "bo_qua" (kết quả của runner). Không commit.

	Bình luận của Trang (echo): bản CRM vừa đăng (đã có tin ra cùng `comment_id`) thì bỏ; còn lại gắn vào khách của bình
	luận cha. Không có cha là khách (Trang tự bình luận dưới bài) thì lưu `ignored` để vẫn hiện theo bài.
	"""
	from omni_crm.channels.facebook_comment import posts

	if frappe.db.exists(INBOUND, {"dedupe_key": dedupe_key(channel, event.external_message_id)}):
		return "trung"
	profile = _profile(event)
	parent = str(profile.get("parent_id") or "")
	if event.event_type == ECHO:
		if frappe.db.exists(OUTBOUND, {"channel": channel, "external_message_id": event.external_message_id}):
			return "bo_qua"  # câu trả lời CRM vừa đăng: đã có Omni Outbound Message
		parent_row = find(channel, parent, ["external_sender_id", "event_type"]) if parent else None
		customer = str((parent_row or {}).get("external_sender_id") or "")
		if parent_row and parent_row.get("event_type") == "message" and not customer.startswith(POST_PREFIX):
			event = dataclasses.replace(event, external_sender_id=customer)
		else:
			event = dataclasses.replace(event, event_type="ignored")
	name = gateway.save_inbound(event)
	if not name:
		return "trung"
	post_id = str(profile.get("post_id") or "")
	values: dict[str, Any] = {"fb_comment_state": VISIBLE, "fb_comment_state_at": event.received_at}
	if post_id:
		values["fb_post"] = posts.ensure_post(channel, post_id, str(profile.get("page_id") or ""))
	if parent:
		values["reply_to_mid"] = parent[:140]
	frappe.db.set_value(INBOUND, name, values, update_modified=False)
	if post_id:
		posts.refresh_counts(post_id)
	return "moi"


def apply_action(channel: str, action: str, comment_id: str, text: str | None, at: Any) -> str:
	"""Sửa / ẩn / hiện / gỡ bình luận đã có trong CRM; trả kết quả của runner. Không commit.

	Bình luận chưa có trong CRM (viết trước khi bật nạp) thì bỏ: hành động không tạo tin mới. Sự kiện đến muộn hơn trạng
	thái đã ghi (Meta gửi lại không theo thứ tự) thì bỏ để không quay ngược trạng thái.
	"""
	row = find(channel, comment_id)
	if not row:
		return "bo_qua"
	at = get_datetime(at) if at else now_datetime()
	if action == "edited":
		values: dict[str, Any] = {"fb_comment_edited_at": at}
		if text is not None:
			values["text"] = str(text)[:MAX_TEXT]
	elif action in ACTION_STATE:
		if row.fb_comment_state_at and get_datetime(row.fb_comment_state_at) > at:
			return "trung"
		if row.fb_comment_state == ACTION_STATE[action]:
			return "trung"
		values = {"fb_comment_state": ACTION_STATE[action], "fb_comment_state_at": at}
	else:
		return "bo_qua"
	frappe.db.set_value(INBOUND, row.name, values, update_modified=False)
	if row.lead:
		timeline.notify(row.lead, [CHANNEL_TYPE])
	return "moi"


def target_comment(identity: str | None, bot_draft: str | None = None) -> str | None:
	"""Bình luận mà tin ra trả lời: bình luận cuối của khách trong lượt của nháp, nếu không có thì bình luận cuối của khách."""
	filters: dict[str, Any] = {"channel_type": CHANNEL_TYPE, "event_type": "message"}
	batch = frappe.db.get_value("Omni Bot Draft", bot_draft, "batch_id") if bot_draft else None
	if batch:
		filters["batch_id"] = batch
	elif identity:
		filters["identity"] = identity
	else:
		return None
	return frappe.db.get_value(INBOUND, filters, "external_message_id", order_by="received_at desc")


def with_target(req: OutboundRequest) -> OutboundRequest:
	"""Tin ra kênh bình luận: điền bình luận được trả lời (`quote_mid`) và loại tin trước khi xếp hàng."""
	extras = dict(req.extras or {})
	if extras.get("message_kind") not in KINDS:
		extras["message_kind"] = KIND_REPLY
	if not extras.get("quote_mid"):
		target = target_comment(req.identity, req.bot_draft)
		if not target:
			frappe.throw(_("Khách chưa có bình luận nào để trả lời"))
		extras["quote_mid"] = target
	return dataclasses.replace(req, extras=extras)


def check_target(
	channel: str, comment_id: str, kind: str, identity: str | None = None, outbound: str | None = None
) -> Any:
	"""Kiểm bình luận trước khi xếp tin (và trước khi gửi); trả dòng bình luận hoặc ném ValidationError.

	Trả lời công khai: bình luận còn trên Facebook. Nhắn riêng: thêm chưa quá 7 ngày và chưa nhắn riêng lần nào
	(`outbound`: tin đang gửi, không tính là "đã nhắn").
	"""
	row = find(
		channel,
		comment_id,
		["name", "identity", "event_type", "fb_comment_state", "received_at", "fb_private_reply"],
	)
	if not row or row.event_type not in ("message", "ignored"):
		frappe.throw(_("Không tìm thấy bình luận của khách"))
	if identity and row.identity and row.identity != identity:
		frappe.throw(_("Bình luận không thuộc khách này"))
	if row.fb_comment_state == REMOVED:
		frappe.throw(_("Khách đã gỡ bình luận này trên Facebook"))
	if kind == KIND_PRIVATE:
		if now_datetime() - get_datetime(row.received_at) > timedelta(days=PRIVATE_REPLY_DAYS):
			frappe.throw(_("Bình luận đã quá {0} ngày, Meta không cho nhắn riêng").format(PRIVATE_REPLY_DAYS))
		earlier = row.fb_private_reply if row.fb_private_reply != outbound else None
		if earlier and frappe.db.get_value(OUTBOUND, earlier, "status") in LIVE_STATUSES:
			frappe.throw(_("Bình luận này đã được nhắn riêng (Meta chỉ cho một tin)"))
	return row


def queue_private_reply(
	channel: str, comment_id: str, text: str, *, source: str = "Sale", user: str | None = None
) -> str:
	"""Xếp tin nhắn riêng cho người viết bình luận; ghi liên kết tin vào bình luận. Trả tên Omni Outbound Message.

	`source="System"`: câu mở đầu tự gửi (D3), không gắn nháp bot nên không đi qua cổng tự gửi của nháp. Không commit.
	"""
	from omni_crm.pipeline import outbound

	row = check_target(channel, comment_id, KIND_PRIVATE)
	if not row.identity:
		frappe.throw(_("Bình luận chưa gắn với khách nào, chưa nhắn riêng được"))
	frappe.db.get_value(
		INBOUND, row.name, "name", for_update=True
	)  # hai người bấm cùng lúc: người sau thấy tin đã xếp
	row = check_target(channel, comment_id, KIND_PRIVATE)
	name = outbound.queue_outbound(
		OutboundRequest(
			channel=channel,
			identity=row.identity,
			text=text,
			reply_to_external_id=None,
			source=source,
			extras={"message_kind": KIND_PRIVATE, "quote_mid": comment_id},
		),
		user=user,
	)
	frappe.db.set_value(
		INBOUND,
		row.name,
		{"fb_private_reply": name, "fb_private_reply_at": now_datetime()},
		update_modified=False,
	)
	return name


def set_hidden(channel: str, comment_id: str, hidden: bool, user: str | None = None) -> str:
	"""Ẩn hoặc hiện lại bình luận trên Facebook ngay (không qua hàng đợi), rồi ghi trạng thái; trả trạng thái mới.

	Lỗi Meta được ném ra cho người bấm (không đổi trạng thái trong CRM). Chế độ thử: chỉ ghi trong CRM.
	"""
	from omni_crm.channels.facebook_comment.client import CommentClient

	row = check_target(channel, comment_id, KIND_REPLY)
	state = HIDDEN if hidden else VISIBLE
	channel_doc = frappe.get_doc("Omni Channel", channel)
	if not channel_doc.get("outbound_enabled"):
		frappe.throw(_("Kênh bình luận đã tắt chiều ra"))
	CommentClient(channel_doc).set_hidden(comment_id, hidden)
	frappe.db.set_value(
		INBOUND,
		row.name,
		{
			"fb_comment_state": state,
			"fb_comment_state_at": now_datetime(),
		},  # không dùng hidden_at: đó là ẩn trong CRM
		update_modified=False,
	)
	frappe.logger("omni").info(
		"omni facebook comment: %s bình luận %s (kênh %s, người làm %s, sandbox=%s)",
		"ẩn" if hidden else "hiện",
		row.name,
		channel,
		user or "?",
		bool(flags.sandbox()),
	)
	return state
