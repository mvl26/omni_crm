"""API cho tab "Bình luận" trên Lead/Deal và trang "Bình luận theo bài" của CRM (ADR 0038).

Mỗi lời gọi ghi chỉ chạm MỘT bình luận của MỘT khách (không gửi hàng loạt):
- `reply`: trả lời công khai dưới bình luận (qua `queue_outbound`, mọi guard chung của tin ra);
- `private_reply`: nhắn riêng cho người viết bình luận (một lần, trong 7 ngày; công tắc `fb_comment_private_reply_mode`);
- `set_hidden`: ẩn/hiện bình luận trên Trang (tức thời, có ghi nhật ký).
Quyền: bình luận gắn Lead thì cần quyền ghi Lead đó; bình luận chưa gắn Lead (thiếu `from`) chỉ quản lý thao tác được.
Trang theo bài (`list_posts`, `get_post`, `reload_post`) chỉ dành cho quản lý (Sales Manager, Omni Admin, System Manager).
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from omni_crm import flags
from omni_crm.api import inbox
from omni_crm.api.zalo_tab import resolve_lead
from omni_crm.channels.facebook_comment import comments
from omni_crm.crm_bridge import lead as lead_bridge
from omni_crm.crm_bridge import timeline
from omni_crm.ingest.events import OutboundRequest
from omni_crm.pipeline import outbound as outbound_pipeline

LEAD = "CRM Lead"
POST = "Omni Facebook Post"
INBOUND = comments.INBOUND
OUTBOUND = comments.OUTBOUND
CHANNEL_TYPE = comments.CHANNEL_TYPE
MANAGER_ROLES = inbox.HIDDEN_VIEWER_ROLES
COMMENT_EVENTS = ("message", "oa_echo", "ignored")
MAX_COMMENTS = 500
POSTS_PAGE = 20
COMMENT_FIELDS = [
	"name",
	"lead",
	"identity",
	"channel",
	"event_type",
	"external_message_id",
	"external_sender_id",
	"text",
	"attachments",
	"sender_profile",
	"received_at",
	"reply_to_mid",
	"fb_post",
	"fb_comment_state",
	"fb_comment_edited_at",
	"fb_private_reply",
	"fb_private_reply_at",
]
OUTBOUND_FIELDS = [
	"name",
	"lead",
	"text",
	"source",
	"sent_by",
	"status",
	"sent_at",
	"creation",
	"is_sandbox",
	"last_error",
	"message_kind",
	"reply_to_mid",
	"external_message_id",
]


def is_manager(user: str | None = None) -> bool:
	return inbox.can_see_hidden(user)


def _require_enabled() -> None:
	if not flags.fb_comment_enabled():
		frappe.throw(_("Chức năng bình luận Facebook đang tắt"), frappe.PermissionError)


def _require_manager() -> None:
	_require_enabled()
	if not is_manager():
		frappe.throw(_("Chỉ quản lý được xem bình luận theo bài"), frappe.PermissionError)


@frappe.whitelist()
def tab_state() -> dict:
	"""Có hiện tab Bình luận / trang Bình luận theo bài cho người dùng này không."""
	user = frappe.session.user
	enabled = bool(flags.fb_comment_enabled() and user != "Guest")
	return {"enabled": enabled, "manager": bool(enabled and is_manager(user))}


def _profile(row: Any) -> dict:
	try:
		value = json.loads(row.sender_profile or "{}")
	except ValueError:
		value = {}
	return value if isinstance(value, dict) else {}


def _attachments(row: Any) -> list[dict]:
	try:
		items = json.loads(row.attachments or "[]")
	except ValueError:
		items = []
	return [
		{"type": a.get("type"), "url": a.get("url"), "name": a.get("name")}
		for a in items
		if isinstance(a, dict) and str(a.get("url") or "").startswith("https://")
	]


def _user_names(users: set[str]) -> dict[str, str]:
	if not users:
		return {}
	rows = frappe.get_all("User", filters={"name": ["in", sorted(users)]}, fields=["name", "full_name"])
	return {r.name: r.full_name or r.name for r in rows}


def _reply_item(row: Any, names: dict[str, str]) -> dict:
	"""Một câu trả lời của Trang: tin ra của CRM (`doctype` Outbound) hoặc echo Trang trả lời trên Facebook (Inbound)."""
	if row.get("doctype") == OUTBOUND:
		sender = names.get(row.sent_by) or (_("Bot") if row.source == "Bot" else _("Trang"))
		return {
			"doctype": row.doctype,  # tin ra của CRM (không tạo bản ghi ở đây)
			"name": row.name,
			"kind": row.message_kind or comments.KIND_REPLY,
			"text": row.text or "",
			"sender": sender,
			"source": row.source,
			"status": row.status,
			"error": row.last_error if row.status in ("Failed", "Blocked") else None,
			"sandbox": bool(row.is_sandbox),
			"at": str(row.sent_at or row.creation),
		}
	return {
		"doctype": row.doctype,
		"name": row.name,
		"kind": comments.KIND_REPLY,
		"text": row.text or "",
		"sender": _("Trang (trả lời trên Facebook)"),
		"source": "Sale",
		"status": "Sent",
		"error": None,
		"sandbox": False,
		"at": str(row.received_at),
	}


def _comment_item(row: Any, replies: list[dict], can_write: bool, lead_names: dict[str, str]) -> dict:
	profile = _profile(row)
	state = row.fb_comment_state or comments.VISIBLE
	private = (
		frappe.db.get_value(OUTBOUND, row.fb_private_reply, ["status", "is_sandbox"], as_dict=True)
		if row.fb_private_reply
		else None
	)
	can_act = bool(can_write and state != comments.REMOVED)
	return {
		"name": row.name,
		"comment_id": row.external_message_id,
		"author": profile.get("display_name") or _("Người dùng Facebook"),
		"lead": row.lead,
		"lead_name": lead_names.get(row.lead or "", ""),
		"text": row.text or "",
		"attachments": _attachments(row),
		"at": str(row.received_at),
		"edited_at": str(row.fb_comment_edited_at) if row.fb_comment_edited_at else None,
		"state": state,
		"reloaded": bool(profile.get("nap_lai")),
		"parent_id": row.reply_to_mid or "",
		"replies": replies,
		"private_reply": {
			"status": private.status,
			"sandbox": bool(private.is_sandbox),
			"at": str(row.fb_private_reply_at),
		}
		if private
		else None,
		"can_reply": bool(can_act and row.identity and row.event_type == "message"),
		"can_private_reply": bool(
			can_act
			and row.identity
			and row.event_type == "message"
			and flags.fb_comment_private_reply_mode() != "Off"
			and _private_open(row)
		),
		"can_hide": can_act,
	}


def _private_open(row: Any) -> bool:
	try:
		comments.check_target(row.channel, row.external_message_id, comments.KIND_PRIVATE)
	except frappe.ValidationError:
		return False
	return True


def _thread(rows: list[Any], can_write) -> list[dict]:
	"""Bình luận của khách (và bình luận không gắn khách) kèm các câu Trang trả lời, cũ trước."""
	cids = [r.external_message_id for r in rows if r.external_message_id]
	outs = (
		frappe.get_all(
			OUTBOUND,
			filters={"reply_to_mid": ["in", cids], "message_kind": ["in", list(comments.KINDS)]},
			fields=OUTBOUND_FIELDS,
			order_by="creation asc",
		)
		if cids
		else []
	)
	# Câu Trang trả lời trên Facebook (ngoài CRM): worker ghi thành tin ra `Sent` cùng mã bình luận (worker_hooks, ADR 0038).
	# Có tin ra rồi thì bỏ bản echo, để câu đó chỉ hiện một lần; chưa qua worker thì vẫn hiện bản echo.
	out_ids = {o.external_message_id for o in outs if o.external_message_id}
	echoes = [r for r in rows if r.event_type == "oa_echo" and r.external_message_id not in out_ids]
	names = _user_names({o.sent_by for o in outs if o.sent_by})
	lead_names = (
		dict(
			frappe.get_all(
				LEAD,
				filters={"name": ["in", sorted({r.lead for r in rows if r.lead})]},
				fields=["name", "lead_name"],
				as_list=True,
			)
		)
		if any(r.lead for r in rows)
		else {}
	)
	by_parent: dict[str, list[dict]] = {}
	for o in outs:
		if o.message_kind == comments.KIND_REPLY:
			by_parent.setdefault(o.reply_to_mid, []).append(
				_reply_item(frappe._dict(o, doctype=OUTBOUND), names)
			)
	for e in echoes:
		if e.reply_to_mid:
			by_parent.setdefault(e.reply_to_mid, []).append(
				_reply_item(frappe._dict(e, doctype=INBOUND), names)
			)
	items = []
	for r in rows:
		if r.event_type == "oa_echo":
			continue
		allowed = can_write(r) if callable(can_write) else can_write
		replies = sorted(by_parent.get(r.external_message_id, []), key=lambda x: x["at"])
		items.append(_comment_item(r, replies, allowed, lead_names))
	return items


def _post_info(post_id: str | None) -> dict:
	row = (
		frappe.db.get_value(
			POST,
			post_id,
			[
				"name",
				"message",
				"permalink_url",
				"full_picture",
				"created_time",
				"comment_count",
				"last_comment_at",
				"fetch_error",
				"content_target",
			],
			as_dict=True,
		)
		if post_id
		else None
	)
	if not row:
		return {"post_id": post_id or "", "message": "", "permalink_url": "", "missing": True}
	return {
		"post_id": row.name,
		"message": row.message or "",
		"permalink_url": row.permalink_url if str(row.permalink_url or "").startswith("https://") else "",
		"full_picture": row.full_picture if str(row.full_picture or "").startswith("https://") else "",
		"created_time": str(row.created_time) if row.created_time else None,
		"comment_count": cint(row.comment_count),
		"last_comment_at": str(row.last_comment_at) if row.last_comment_at else None,
		"fetch_error": row.fetch_error or "",
		"content_target": row.content_target or "",
	}


def _settings_state() -> dict:
	return {
		"sandbox": bool(flags.sandbox()),
		"bot_mode": flags.fb_comment_bot_mode(),
		"private_mode": flags.fb_comment_private_reply_mode(),
		"private_text": flags.fb_comment_private_reply_text(),
		"max_chars": outbound_pipeline.MAX_TEXT_CHARS,
	}


@frappe.whitelist()
def get_comments(doctype: str, name: str) -> dict:
	"""Bình luận của khách thuộc Lead/Deal đang xem, nhóm theo bài, kèm câu Trang trả lời và trạng thái nút."""
	if not flags.fb_comment_enabled():
		return {"lead": None, "posts": [], "disabled": True, **_settings_state()}
	lead = resolve_lead(doctype, name, "read")
	if not lead:
		return {"lead": None, "posts": [], **_settings_state()}
	inbox.check_lead_access(lead)
	can_write = bool(
		frappe.has_permission(LEAD, "write", doc=lead) and frappe.has_permission(doctype, "write", doc=name)
	)
	from omni_crm.api import customer as customer_api

	refused = customer_api._person_flags(lead)["refused"]
	rows = frappe.get_all(
		INBOUND,
		filters={"lead": lead, "channel_type": CHANNEL_TYPE, "event_type": ["in", list(COMMENT_EVENTS)]},
		fields=COMMENT_FIELDS,
		order_by="received_at asc",
		limit_page_length=MAX_COMMENTS,
	)
	posts: dict[str, list[Any]] = {}
	for r in rows:
		posts.setdefault(r.fb_post or "", []).append(r)
	out = [
		{**_post_info(post), "comments": _thread(items, can_write and not refused)}
		for post, items in posts.items()
	]
	out.sort(key=lambda p: max((c["at"] for c in p["comments"]), default=""), reverse=True)
	return {
		"lead": lead,
		"posts": out,
		"can_write": can_write,
		"refused": bool(refused),
		**_settings_state(),
	}


def _comment_for_write(comment: str) -> Any:
	"""Dòng bình luận `comment` (tên Omni Inbound Message) khi người dùng được thao tác; ném lỗi nếu không."""
	_require_enabled()
	row = frappe.db.get_value(
		INBOUND,
		comment,
		["name", "channel", "channel_type", "lead", "identity", "event_type", "external_message_id"],
		as_dict=True,
	)
	if not row or row.channel_type != CHANNEL_TYPE or row.event_type not in ("message", "ignored"):
		frappe.throw(_("Không tìm thấy bình luận"), frappe.DoesNotExistError)
	if row.lead:
		lead = inbox.check_lead_write(row.lead)
		from omni_crm.api import customer as customer_api

		if customer_api._person_flags(lead)["refused"]:
			frappe.throw(
				_("Người này đã từ chối nhận liên hệ (hoặc đã bị xóa dữ liệu): không trả lời từ hệ thống.")
			)
		row["lead"] = lead
	elif not is_manager():
		frappe.throw(_("Bình luận chưa gắn với khách nào: chỉ quản lý được thao tác"), frappe.PermissionError)
	return row


@frappe.whitelist(methods=["POST"])
def reply(comment: str, text: str) -> dict:
	"""Trả lời công khai dưới một bình luận của khách."""
	row = _comment_for_write(comment)
	if not row.identity or row.event_type != "message":
		frappe.throw(_("Bình luận này chưa gắn với khách nên chưa trả lời từ CRM được"))
	name = outbound_pipeline.queue_outbound(
		OutboundRequest(
			channel=row.channel,
			identity=row.identity,
			text=text,
			reply_to_external_id=None,
			source="Sale",
			extras={"quote_mid": row.external_message_id, "message_kind": comments.KIND_REPLY},
		),
		user=frappe.session.user,
	)
	if row.lead:
		timeline.notify(row.lead, [CHANNEL_TYPE])
	return {"status": "Queued", "outbound": name}


@frappe.whitelist(methods=["POST"])
def private_reply(comment: str, text: str | None = None) -> dict:
	"""Nhắn riêng cho người viết bình luận (Meta cho một tin, trong 7 ngày); chữ trống thì dùng câu mở đầu đã cấu hình."""
	if flags.fb_comment_private_reply_mode() == "Off":
		frappe.throw(_("Nhắn riêng từ bình luận đang tắt"))
	row = _comment_for_write(comment)
	body = (text or "").strip() or flags.fb_comment_private_reply_text()
	name = comments.queue_private_reply(
		row.channel, row.external_message_id, body, source="Sale", user=frappe.session.user
	)
	if row.lead:
		timeline.notify(row.lead, [CHANNEL_TYPE])
	return {"status": "Queued", "outbound": name}


@frappe.whitelist(methods=["POST"])
def set_hidden(comment: str, hidden: int | str) -> dict:
	"""Ẩn (hidden=1) hoặc hiện lại (hidden=0) một bình luận trên Trang."""
	row = _comment_for_write(comment)
	from omni_crm.channels.meta_messenger.client import MessengerError

	try:
		state = comments.set_hidden(
			row.channel, row.external_message_id, bool(cint(hidden)), frappe.session.user
		)
	except MessengerError as e:
		from omni_crm.channels.facebook_comment.client import error_text

		frappe.throw(error_text(e))
	if row.lead:
		timeline.notify(row.lead, [CHANNEL_TYPE])
	return {"state": state}


@frappe.whitelist()
def list_posts(page: int | str = 1, page_length: int | str = POSTS_PAGE) -> dict:
	"""Các bài có bình luận, bài có bình luận mới nhất trước (quản lý)."""
	_require_manager()
	page, size = max(cint(page), 1), min(max(cint(page_length), 1), 100)
	rows = frappe.get_all(
		POST,
		fields=["name"],
		order_by="last_comment_at desc, creation desc",
		limit_start=(page - 1) * size,
		limit_page_length=size,
	)
	total = frappe.db.count(POST)
	return {"posts": [_post_info(r.name) for r in rows], "total": total, "page": page, "page_length": size}


@frappe.whitelist()
def get_post(post: str) -> dict:
	"""Một bài và toàn bộ bình luận (kể cả bình luận chưa gắn khách) kèm câu Trang trả lời (quản lý)."""
	_require_manager()
	if not frappe.db.exists(POST, post):
		frappe.throw(_("Không tìm thấy bài"), frappe.DoesNotExistError)
	rows = frappe.get_all(
		INBOUND,
		filters={"fb_post": post, "event_type": ["in", list(COMMENT_EVENTS)]},
		fields=COMMENT_FIELDS,
		order_by="received_at asc",
		limit_page_length=MAX_COMMENTS,
	)

	def can_write(r: Any) -> bool:
		if not r.lead:
			return True  # quản lý
		lead = lead_bridge.follow_merged(r.lead) or r.lead
		return bool(frappe.has_permission(LEAD, "write", doc=lead))

	return {**_post_info(post), "comments": _thread(rows, can_write), **_settings_state()}


@frappe.whitelist(methods=["POST"])
def reload_post(post: str) -> dict:
	"""Đọc lại bài và bình luận từ Facebook; bình luận chưa có được nạp (bot không tự trả lời các bình luận này)."""
	_require_manager()
	from omni_crm.channels.facebook_comment import posts

	channel = frappe.db.get_value(
		INBOUND, {"fb_post": post}, "channel", order_by="received_at desc"
	) or frappe.db.get_value("Omni Channel", {"channel_type": CHANNEL_TYPE, "enabled": 1}, "name")
	if not channel:
		frappe.throw(_("Chưa có kênh bình luận Facebook đang bật"))
	if not frappe.db.exists(POST, post):
		frappe.throw(_("Không tìm thấy bài"), frappe.DoesNotExistError)
	return posts.reload_post(channel, post)
