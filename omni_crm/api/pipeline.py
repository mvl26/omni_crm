"""API cho view "Phễu" của trang Leads trong Frappe CRM (ADR 0042): phễu Lạnh/Ấm/Nóng, hộp thư hội thoại, lọc theo kênh.

Mọi truy vấn Lead đi qua `frappe.get_list` (quyền của người đang đăng nhập); ghi Lead đi qua `doc.save()`.
Gửi tin dùng lại `omni_crm.api.inbox` (cùng các chặn: quyền ghi, từ chối liên hệ, khung giờ và quỹ tin Zalo).
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, get_datetime, get_first_day, getdate, now_datetime, nowdate

from omni_crm.api import inbox
from omni_crm.crm_bridge.timeline import TIMELINE_EVENTS

LEAD = "CRM Lead"
TASK = "CRM Task"
CHANNEL = "Omni Channel"
INBOUND = "Omni Inbound Message"
OUTBOUND = "Omni Outbound Message"
IDENTITY = "Omni Identity"
TEMPLATE = "Omni Chat Template"

COLD, WARM, HOT = "Lạnh", "Ấm", "Nóng"
TEMPERATURES = (COLD, WARM, HOT)
HIDDEN_STATUSES = ("Converted", "Unqualified", "Junk")
DISCARD_STATUS = "Junk"
DISCARD_REASON = "Other"
DISCARD_NOTE = "Loại khỏi phễu khách hàng"
TASK_FILTERS = ("overdue", "notask")  # bộ lọc nhanh của dải tổng quan
# bộ lọc "Ngày tạo": mã -> số ngày lùi lại (kể cả hôm nay); "month" = từ ngày 1 tháng này
CREATED_FILTERS = {"today": 0, "7d": 6, "30d": 29, "month": None}
ASSIGNED_ME, ASSIGNED_NONE = "__me__", "__none__"  # bộ lọc "Người được giao": của tôi / chưa giao ai
SOURCE_NONE = "__none__"  # bộ lọc "Nguồn": Lead chưa ghi nguồn
TASK_CLOSED = ("Done", "Canceled")
PAGE_LENGTH = 30
PAGE_LENGTH_MAX = 100
SCOPE_LIMIT = 5000  # số Lead tối đa xét cho một lần lọc theo kênh / tìm kiếm
SEARCH_FIELDS = ("lead_name", "organization", "omni_products", "mobile_no", "email")
CARD_FIELDS = [
	"name",
	"lead_name",
	"organization",
	"status",
	"omni_temperature",
	"omni_estimated_value",
	"omni_first_channel",
	"image",
]
# loại kênh -> nhóm hiển thị (pill của hộp thư, nhóm của bộ lọc kênh)
GROUPS = {
	"Meta Messenger": "facebook",
	"Meta Lead Ads": "facebook",
	"Zalo OA": "zalo",
	"Email": "email",
	"Web Form": "website",
	"Google Lead Form": "website",
	"Telephony": "telephony",
}
GROUP_ORDER = ("facebook", "zalo", "email", "website", "telephony")
CHAT_TYPES = ("Zalo OA", "Meta Messenger")  # kênh nhắn được từ CRM
INBOX_CANDIDATES = 300
SNIPPET_LEN = 120
THREAD_LIMIT = 200
READ_KEY = "omni_inbox_read"
READ_MAX = 1000
BULK_MAX = 200  # một lần "Gửi ưu đãi hàng loạt" gửi tối đa chừng này khách


def _require_crm() -> None:
	if frappe.session.user == "Guest" or not frappe.has_permission(LEAD, "read"):
		frappe.throw(_("Bạn không có quyền xem Lead"), frappe.PermissionError)


def _clean(value: Any, limit: int = 140) -> str:
	return " ".join(str(value or "").split())[:limit]


# --- kênh --------------------------------------------------------------------------------------------


@frappe.whitelist()
def channels() -> dict:
	"""Kênh đang bật cho bộ lọc "Tất cả kênh": chỉ tên, tên hiển thị, loại kênh và nhóm; KHÔNG trả token/secret.

	Người dùng CRM (đọc được Lead) đều gọi được, kể cả khi không có quyền đọc Omni Channel.
	"""
	_require_crm()
	rows = frappe.get_all(
		CHANNEL,
		filters={"enabled": 1},
		fields=["name", "channel_name", "channel_type"],
		order_by="channel_type asc, channel_name asc",
	)
	return {
		"channels": [
			{
				"name": r.name,
				"channel_name": r.channel_name or r.name,
				"channel_type": r.channel_type,
				"group": GROUPS.get(r.channel_type, "other"),
			}
			for r in rows
		]
	}


def _channel_type(channel: str) -> str:
	ctype = frappe.db.get_value(CHANNEL, channel, "channel_type")
	if not ctype:
		frappe.throw(_("Không tìm thấy kênh {0}").format(channel), frappe.DoesNotExistError)
	return ctype


def _channel_leads(channel: str) -> set[str]:
	"""Lead có tin vào/ra qua kênh `channel`, hoặc có kênh đầu tiên thuộc loại kênh đó (chưa áp quyền)."""
	ctype = _channel_type(channel)
	names: set[str] = set()
	for dt in (INBOUND, OUTBOUND):
		names.update(
			frappe.db.sql_list(
				f"select distinct lead from `tab{dt}` where channel = %s and ifnull(lead, '') != '' limit %s",
				(channel, SCOPE_LIMIT),
			)
		)
	names.update(
		frappe.get_list(
			LEAD, filters={"omni_first_channel": ctype}, pluck="name", limit_page_length=SCOPE_LIMIT
		)
	)
	return names


def _search_leads(term: str) -> set[str]:
	return set(
		frappe.get_list(
			LEAD,
			or_filters=[[f, "like", f"%{term}%"] for f in SEARCH_FIELDS],
			pluck="name",
			limit_page_length=SCOPE_LIMIT,
		)
	)


def _scope(search: str | None, channel: str | None) -> set[str] | None:
	"""Tập Lead thỏa ô tìm kiếm và bộ lọc kênh; None = không giới hạn."""
	scope: set[str] | None = None
	term = _clean(search, 100)
	if term:
		scope = _search_leads(term)
	if channel:
		by_channel = _channel_leads(channel)
		scope = by_channel if scope is None else scope & by_channel
	return scope


# --- phễu --------------------------------------------------------------------------------------------


def _lead_filters(source: Any = None, assigned: Any = None, created: Any = None) -> tuple[list, list]:
	"""Bộ lọc Nguồn / Người được giao / Ngày tạo của Phễu -> (filters, or_filters) cho `frappe.get_list` của CRM Lead."""
	filters: list = []
	or_filters: list = []
	source = _clean(source, 140)
	if source == SOURCE_NONE:
		filters.append(["source", "is", "not set"])
	elif source:
		filters.append(["source", "=", source])
	assigned = _clean(assigned, 140)
	if assigned == ASSIGNED_NONE:
		# `_assign` rỗng khi chưa giao; "[]" khi đã gỡ hết người được giao
		or_filters = [["_assign", "is", "not set"], ["_assign", "=", "[]"]]
	elif assigned:
		user = frappe.session.user if assigned == ASSIGNED_ME else assigned
		filters.append(["_assign", "like", f'%"{user}"%'])
	created = _clean(created, 10)
	if created:
		if created not in CREATED_FILTERS:
			frappe.throw(_("Bộ lọc ngày tạo không hợp lệ: {0}").format(created))
		days = CREATED_FILTERS[created]
		since = get_first_day(nowdate()) if days is None else getdate(add_days(nowdate(), -days))
		filters.append(["creation", ">=", str(since)])
	return filters, or_filters


def _column_rows(temperature: str, scope: set[str] | None, lead_filters: tuple[list, list] | None = None) -> list[Any]:
	"""Tên và dự toán của mọi Lead một cột (đã áp quyền, theo bộ lọc Nguồn / Người được giao / Ngày tạo), mới sửa trước."""
	if scope is not None and not scope:
		return []
	extra, or_filters = lead_filters or ([], [])
	filters: list = [
		["status", "not in", list(HIDDEN_STATUSES)],
		["omni_merged_into", "is", "not set"],
		# Lead chưa có nhiệt độ (tạo trước khi có trường) nằm ở cột Lạnh
		["omni_temperature", "in", [COLD, ""] if temperature == COLD else [temperature]],
	]
	if scope is not None:
		filters.append(["name", "in", sorted(scope)])
	filters.extend(extra)
	return frappe.get_list(
		LEAD,
		filters=filters,
		or_filters=or_filters or None,
		fields=["name", "omni_estimated_value"],
		order_by="modified desc",
		limit_page_length=0,
	)


def _column_names(temperature: str, scope: set[str] | None) -> list[str]:
	"""Tên mọi Lead của một cột (đã áp quyền), mới sửa trước."""
	return [r.name for r in _column_rows(temperature, scope)]


def _task_states(leads: list[str]) -> dict[str, str]:
	"""Lead có việc chăm sóc còn mở -> "overdue" (có việc quá hạn) hoặc "open"; Lead không có trong kết quả là chưa có việc.

	Cùng cách hiểu với `_next_tasks`: thẻ báo quá hạn khi việc có hạn sớm nhất đã quá hạn.
	"""
	if not leads or not frappe.has_permission(TASK, "read"):
		return {}
	rows = frappe.get_list(
		TASK,
		filters={
			"reference_doctype": LEAD,
			"reference_docname": ["in", leads],
			"status": ["not in", list(TASK_CLOSED)],
		},
		fields=["reference_docname", "due_date"],
		limit_page_length=0,
	)
	now = now_datetime()
	out: dict[str, str] = {}
	for r in rows:
		if r.due_date and get_datetime(r.due_date) < now:
			out[r.reference_docname] = "overdue"
		else:
			out.setdefault(r.reference_docname, "open")
	return out


def _task_filter(value: Any) -> str:
	if not value:
		return ""
	if value not in TASK_FILTERS:
		frappe.throw(_("Bộ lọc việc chăm sóc không hợp lệ: {0}").format(value))
	return value


def _by_task(rows: list[Any], states: dict[str, str], task_filter: str) -> list[Any]:
	if task_filter == "overdue":
		return [r for r in rows if states.get(r.name) == "overdue"]
	if task_filter == "notask":
		return [r for r in rows if r.name not in states]
	return rows


def _value(rows: list[Any]) -> float:
	return float(sum(flt(r.omni_estimated_value) for r in rows))


def _next_tasks(leads: list[str]) -> dict[str, dict]:
	"""Việc chăm sóc tiếp theo của mỗi Lead: CRM Task còn mở có hạn sớm nhất (việc không hạn xếp sau)."""
	if not leads or not frappe.has_permission(TASK, "read"):
		return {}
	rows = frappe.get_list(
		TASK,
		filters={
			"reference_doctype": LEAD,
			"reference_docname": ["in", leads],
			"status": ["not in", list(TASK_CLOSED)],
		},
		fields=["reference_docname", "title", "due_date"],
		order_by="due_date asc",
		limit_page_length=0,
	)
	now = now_datetime()
	out: dict[str, dict] = {}
	for r in rows:
		cur = out.get(r.reference_docname)
		if cur and (cur["due"] or not r.due_date):
			continue
		out[r.reference_docname] = {
			"title": _clean(r.title),
			"due": r.due_date,
			"overdue": bool(r.due_date and get_datetime(r.due_date) < now),
		}
	return out


def _cards(names: list[str]) -> list[dict]:
	if not names:
		return []
	rows = {
		r.name: r
		for r in frappe.get_list(
			LEAD, filters={"name": ["in", names]}, fields=CARD_FIELDS, limit_page_length=0
		)
	}
	tasks = _next_tasks(names)
	out = []
	for name in names:
		r = rows.get(name)
		if not r:
			continue
		out.append(
			{
				"name": r.name,
				"lead_name": r.lead_name or "",
				"organization": r.organization or "",
				"status": r.status or "",
				"temperature": r.omni_temperature or COLD,
				"estimated_value": float(r.omni_estimated_value or 0),
				"first_channel": r.omni_first_channel or "",
				"image": r.image or "",
				"task": tasks.get(r.name),
			}
		)
	return out


def _column(temperature: str, rows: list[Any], start: int, page_length: int) -> dict:
	names = [r.name for r in rows]
	page = names[start : start + page_length]
	return {
		"temperature": temperature,
		"total": len(names),
		"value": _value(rows),
		"rows": _cards(page),
		"has_more": start + page_length < len(names),
	}


def _summary(rows: dict[str, list[Any]], states: dict[str, str]) -> dict:
	"""Số liệu cả phễu theo ô tìm kiếm và bộ lọc kênh (KHÔNG theo bộ lọc việc chăm sóc)."""
	every = [r for t in TEMPERATURES for r in rows[t]]
	return {
		"total": len(every),
		"value": _value(every),
		"overdue": sum(1 for r in every if states.get(r.name) == "overdue"),
		"no_task": sum(1 for r in every if r.name not in states),
		"by_column": {t: len(rows[t]) for t in TEMPERATURES},
	}


def _page(start: Any, page_length: Any) -> tuple[int, int]:
	return max(cint(start), 0), min(max(cint(page_length) or PAGE_LENGTH, 1), PAGE_LENGTH_MAX)


def _temperature(value: Any) -> str:
	if value not in TEMPERATURES:
		frappe.throw(_("Cột phễu không hợp lệ: {0}").format(value))
	return value


@frappe.whitelist()
def board(
	search: str | None = None,
	channel: str | None = None,
	page_length: int = PAGE_LENGTH,
	task_filter: str | None = None,
	source: str | None = None,
	assigned: str | None = None,
	created: str | None = None,
) -> dict:
	"""Ba cột của phễu (trang đầu mỗi cột, số thẻ, tổng dự toán) kèm số liệu cả phễu (`summary`).

	`task_filter` ("overdue" / "notask") lọc thẻ của các cột; `summary` vẫn tính trên cả phễu.
	`source`, `assigned` (tên User, "__me__" hoặc "__none__"), `created` ("today" / "7d" / "30d" / "month") lọc cả phễu,
	kể cả `summary`.
	"""
	_require_crm()
	_start, page_length = _page(0, page_length)
	task_filter = _task_filter(task_filter)
	scope = _scope(search, channel)
	lead_filters = _lead_filters(source, assigned, created)
	rows = {t: _column_rows(t, scope, lead_filters) for t in TEMPERATURES}
	states = _task_states([r.name for t in TEMPERATURES for r in rows[t]])
	return {
		"columns": [_column(t, _by_task(rows[t], states, task_filter), 0, page_length) for t in TEMPERATURES],
		"summary": _summary(rows, states),
	}


@frappe.whitelist()
def column(
	temperature: str,
	search: str | None = None,
	channel: str | None = None,
	start: int = 0,
	page_length: int = PAGE_LENGTH,
	task_filter: str | None = None,
	source: str | None = None,
	assigned: str | None = None,
	created: str | None = None,
) -> dict:
	"""Một trang thẻ của một cột (cuộn tới cuối thì tải tiếp), cùng bộ lọc như `board`."""
	_require_crm()
	start, page_length = _page(start, page_length)
	temperature = _temperature(temperature)
	task_filter = _task_filter(task_filter)
	rows = _column_rows(temperature, _scope(search, channel), _lead_filters(source, assigned, created))
	if task_filter:
		rows = _by_task(rows, _task_states([r.name for r in rows]), task_filter)
	return _column(temperature, rows, start, page_length)


@frappe.whitelist()
def filter_options() -> dict:
	"""Lựa chọn cho bộ lọc Nguồn và Người được giao của Phễu (không có dữ liệu khách)."""
	_require_crm()
	sources = frappe.get_all("CRM Lead Source", pluck="name", order_by="name asc", limit_page_length=500)
	users = frappe.get_all(
		"User",
		filters={"enabled": 1, "user_type": "System User", "name": ["not in", ["Administrator", "Guest"]]},
		fields=["name", "full_name"],
		order_by="full_name asc",
		limit_page_length=500,
	)
	return {
		"sources": sources,
		"users": [{"name": u.name, "full_name": u.full_name or u.name} for u in users],
	}


def _lead_for_write(lead: str) -> Any:
	if not lead or not frappe.db.exists(LEAD, lead):
		frappe.throw(_("Không tìm thấy Lead"), frappe.DoesNotExistError)
	doc = frappe.get_doc(LEAD, lead)
	doc.check_permission("write")
	return doc


@frappe.whitelist(methods=["POST"])
def move(lead: str, temperature: str) -> dict:
	"""Chuyển Lead sang cột khác của phễu (đổi `omni_temperature`)."""
	temperature = _temperature(temperature)
	doc = _lead_for_write(lead)
	if doc.get("omni_temperature") != temperature:
		doc.omni_temperature = temperature
		doc.save()
	return {"lead": doc.name, "temperature": temperature}


@frappe.whitelist(methods=["POST"])
def discard(lead: str) -> dict:
	"""Loại khách khỏi phễu: đặt trạng thái Junk. KHÔNG xóa bản ghi.

	Trả kèm trạng thái cũ và việc có đặt lý do mất khách hay không, để `restore` hoàn tác đúng.
	"""
	doc = _lead_for_write(lead)
	if not frappe.db.exists("CRM Lead Status", DISCARD_STATUS):
		frappe.throw(_("Site chưa có trạng thái Lead {0}").format(DISCARD_STATUS))
	previous, reason_set = doc.status, False
	if doc.status != DISCARD_STATUS:
		doc.status = DISCARD_STATUS
		if not doc.get("lost_reason"):  # CRM bắt buộc lý do khi trạng thái thuộc loại "Lost"
			if not frappe.db.exists("CRM Lost Reason", DISCARD_REASON):
				frappe.throw(_("Site chưa có lý do mất khách {0} (CRM Lost Reason)").format(DISCARD_REASON))
			doc.lost_reason = DISCARD_REASON
			doc.lost_notes = doc.get("lost_notes") or _(DISCARD_NOTE)
			reason_set = True
		doc.save()
	return {"lead": doc.name, "status": doc.status, "previous_status": previous, "reason_set": reason_set}


@frappe.whitelist(methods=["POST"])
def restore(lead: str, status: str, clear_reason: Any = 0) -> dict:
	"""Hoàn tác "Loại khỏi phễu": Lead đang Junk về lại `status` cũ.

	`clear_reason` (từ `reason_set` của `discard`) gỡ lý do mất khách mà chính `discard` đã đặt; ghi chú chỉ bị gỡ khi
	vẫn là câu mặc định.
	"""
	doc = _lead_for_write(lead)
	if doc.status != DISCARD_STATUS:
		frappe.throw(_("Lead không còn ở trạng thái {0} nên không hoàn tác được").format(DISCARD_STATUS))
	if not status or status in HIDDEN_STATUSES or not frappe.db.exists("CRM Lead Status", status):
		frappe.throw(_("Trạng thái Lead không hợp lệ: {0}").format(status))
	doc.status = status
	if cint(clear_reason) and doc.get("lost_reason") == DISCARD_REASON:
		doc.lost_reason = None
		if doc.get("lost_notes") in (DISCARD_NOTE, _(DISCARD_NOTE)):
			doc.lost_notes = None
	doc.save()
	return {"lead": doc.name, "status": doc.status}


# --- hộp thư hội thoại -------------------------------------------------------------------------------


def _read_marks() -> dict[str, str]:
	from frappe.model.utils.user_settings import get_user_settings

	try:
		marks = (json.loads(get_user_settings(INBOUND) or "{}") or {}).get(READ_KEY) or {}
	except ValueError:
		marks = {}
	return marks if isinstance(marks, dict) else {}


def _conv_key(lead: str, channel_type: str) -> str:
	return f"{lead}|{channel_type}"


def _latest(leads: list[str], channel: str | None) -> dict[str, dict]:
	"""Tin cuối của mỗi hội thoại (Lead + loại kênh): {khóa: {text, at, direction, last_in}}."""
	if not leads:
		return {}
	marks = ", ".join(["%s"] * len(leads))
	events = sorted(TIMELINE_EVENTS)
	ev_marks = ", ".join(["%s"] * len(events))
	in_cond, in_params = ("and channel = %s", [channel]) if channel else ("", [])
	inbound = frappe.db.sql(
		f"""
		select lead, channel_type, event_type, text, received_at as at from (
			select lead, channel_type, event_type, text, received_at,
				row_number() over (
					partition by lead, channel_type, (event_type = 'oa_echo') order by received_at desc
				) as rn
			from `tab{INBOUND}`
			where lead in ({marks}) and event_type in ({ev_marks}) and status != 'Ignored' {in_cond}
		) t where rn = 1
		""",
		[*leads, *events, *in_params],
		as_dict=True,
	)
	out_cond, out_params = ("and m.channel = %s", [channel]) if channel else ("", [])
	outbound = frappe.db.sql(
		f"""
		select lead, channel_type, text, attachment_kind, attachment_name, at from (
			select m.lead, c.channel_type, m.text, m.attachment_kind, m.attachment_name,
				coalesce(m.sent_at, m.creation) as at,
				row_number() over (
					partition by m.lead, c.channel_type order by coalesce(m.sent_at, m.creation) desc
				) as rn
			from `tab{OUTBOUND}` m join `tab{CHANNEL}` c on c.name = m.channel
			where m.lead in ({marks}) and m.status in ('Queued', 'Sent') {out_cond}
		) t where rn = 1
		""",
		[*leads, *out_params],
		as_dict=True,
	)
	convs: dict[str, dict] = {}

	def put(lead: str, ctype: str, direction: str, text: str, at: Any) -> None:
		conv = convs.setdefault(
			_conv_key(lead, ctype),
			{"lead": lead, "channel_type": ctype, "text": "", "at": None, "direction": None, "last_in": None},
		)
		if direction == "in" and (not conv["last_in"] or at > conv["last_in"]):
			conv["last_in"] = at
		if not conv["at"] or at >= conv["at"]:
			conv.update(text=text, at=at, direction=direction)

	for r in inbound:
		put(r.lead, r.channel_type, "out" if r.event_type == "oa_echo" else "in", r.text or "", r.at)
	for r in outbound:
		text = r.text or (f"[{r.attachment_name or r.attachment_kind}]" if r.attachment_kind else "")
		put(r.lead, r.channel_type, "out", text, r.at)
	return convs


@frappe.whitelist()
def conversations(
	search: str | None = None,
	group: str | None = None,
	channel: str | None = None,
	start: int = 0,
	page_length: int = 50,
) -> dict:
	"""Danh sách hội thoại (1 Lead + 1 loại kênh), tin mới nhất trước, kèm số hội thoại chưa đọc theo nhóm kênh.

	"Chưa đọc" (theo từng người dùng): tin cuối là của khách và đến sau lần người này mở hội thoại gần nhất.
	"""
	_require_crm()
	start, page_length = _page(start, page_length)
	filters: list = [["omni_last_inbound_at", "is", "set"], ["omni_merged_into", "is", "not set"]]
	term = _clean(search, 100)
	if term:
		names = frappe.get_list(
			LEAD,
			or_filters=[
				[f, "like", f"%{term}%"] for f in ("lead_name", "organization", "mobile_no", "email")
			],
			pluck="name",
			limit_page_length=SCOPE_LIMIT,
		)
		if not names:
			return {"rows": [], "unread": {}, "total": 0, "has_more": False}
		filters.append(["name", "in", names])
	leads = {
		r.name: r
		for r in frappe.get_list(
			LEAD,
			filters=filters,
			fields=["name", "lead_name", "image", "omni_temperature", "status"],
			order_by="omni_last_inbound_at desc",
			limit_page_length=INBOX_CANDIDATES,
		)
	}
	marks = _read_marks()
	rows, unread = [], {"all": 0}
	for key, conv in _latest(list(leads), channel).items():
		lead = leads[conv["lead"]]
		grp = GROUPS.get(conv["channel_type"], "other")
		seen = marks.get(key)
		is_unread = bool(
			conv["direction"] == "in"
			and conv["last_in"]
			and (not seen or get_datetime(seen) < conv["last_in"])
		)
		if is_unread:
			unread["all"] += 1
			unread[grp] = unread.get(grp, 0) + 1
		if group and group != "all" and grp != group:
			continue
		rows.append(
			{
				"key": key,
				"lead": lead.name,
				"lead_name": lead.lead_name or lead.name,
				"image": lead.image or "",
				"temperature": lead.omni_temperature or COLD,
				"channel_type": conv["channel_type"],
				"group": grp,
				"last_text": _clean(conv["text"], SNIPPET_LEN),
				"last_at": conv["at"],
				"last_direction": conv["direction"],
				"unread": is_unread,
			}
		)
	rows.sort(key=lambda r: r["last_at"], reverse=True)
	return {
		"rows": rows[start : start + page_length],
		"unread": unread,
		"total": len(rows),
		"has_more": start + page_length < len(rows),
	}


@frappe.whitelist(methods=["POST"])
def mark_read(lead: str, channel_type: str) -> dict:
	"""Ghi nhận người dùng đã mở hội thoại (lưu theo người dùng, không đổi dữ liệu Lead)."""
	from frappe.model.utils.user_settings import update_user_settings

	inbox.check_lead_access(lead)
	marks = _read_marks()
	marks[_conv_key(lead, _clean(channel_type, 40))] = str(now_datetime())
	if len(marks) > READ_MAX:  # giữ các mốc mới nhất
		marks = dict(sorted(marks.items(), key=lambda kv: kv[1])[-READ_MAX:])
	update_user_settings(INBOUND, {READ_KEY: marks})
	return {"ok": True}


@frappe.whitelist()
def open_conversation(lead: str) -> dict:
	"""Hội thoại mở khi bấm "Nhắn tin" trên thẻ: kênh khách nhắn tới gần nhất, không có thì kênh nhắn được của Lead."""
	inbox.check_lead_access(lead)
	row = frappe.db.get_value(LEAD, lead, ["name", "lead_name", "omni_temperature", "image"], as_dict=True)
	ctype = frappe.db.get_value(
		INBOUND,
		{"lead": lead, "event_type": ["in", sorted(TIMELINE_EVENTS)], "status": ["!=", "Ignored"]},
		"channel_type",
		order_by="received_at desc",
	)
	if not ctype:
		idents = frappe.get_all(
			IDENTITY,
			filters={"lead": lead},
			pluck="channel_type",
			order_by="last_inbound_at desc, creation desc",
		)
		ctype = next((c for c in idents if c in CHAT_TYPES), idents[0] if idents else None)
	return {
		"key": _conv_key(lead, ctype) if ctype else None,
		"lead": row.name,
		"lead_name": row.lead_name or row.name,
		"image": row.image or "",
		"temperature": row.omni_temperature or COLD,
		"channel_type": ctype,
		"group": GROUPS.get(ctype, "other") if ctype else None,
	}


@frappe.whitelist()
def thread(lead: str, channel_type: str) -> dict:
	"""Luồng tin chỉ đọc của một hội thoại trên kênh không nhắn được từ CRM (Email, form, Lead Ads, tổng đài)."""
	inbox.check_lead_access(lead)
	items = [
		{
			"direction": "out" if r.event_type == "oa_echo" else "in",
			"text": r.text or "",
			"at": r.received_at,
			"source": "",
		}
		for r in frappe.get_all(
			INBOUND,
			filters={
				"lead": lead,
				"channel_type": channel_type,
				"event_type": ["in", sorted(TIMELINE_EVENTS)],
				"status": ["!=", "Ignored"],
			},
			fields=["event_type", "text", "received_at"],
			order_by="received_at desc",
			limit_page_length=THREAD_LIMIT,
		)
	]
	chans = frappe.get_all(CHANNEL, filters={"channel_type": channel_type}, pluck="name")
	if chans:
		for r in frappe.get_all(
			OUTBOUND,
			filters={"lead": lead, "channel": ["in", chans], "status": ["in", ["Queued", "Sent"]]},
			fields=["text", "sent_at", "creation", "source"],
			order_by="creation desc",
			limit_page_length=THREAD_LIMIT,
		):
			items.append(
				{
					"direction": "out",
					"text": r.text or "",
					"at": r.sent_at or r.creation,
					"source": r.source or "",
				}
			)
	items.sort(key=lambda i: i["at"])
	return {"items": items[-THREAD_LIMIT:], "can_reply": channel_type in CHAT_TYPES}


# --- gửi ưu đãi hàng loạt ----------------------------------------------------------------------------


def _templates_available() -> bool:
	return bool(frappe.db.exists("DocType", TEMPLATE))


@frappe.whitelist()
def templates() -> dict:
	"""Mẫu tin đang bật để chọn trong "Gửi ưu đãi hàng loạt" (nội dung thô, chưa điền tên khách)."""
	_require_crm()
	if not _templates_available():
		return {"templates": []}
	rows = frappe.get_all(
		TEMPLATE,
		filters={"enabled": 1},
		fields=["name", "template_name", "channel_type", "content"],
		order_by="sort_order asc, template_name asc",
	)
	return {
		"templates": [
			{
				"name": r.name,
				"template_name": r.template_name or r.name,
				"channel_type": r.channel_type or "",
				"content": r.content or "",
			}
			for r in rows
		]
	}


def _parse_list(value: Any) -> list:
	if isinstance(value, str):
		try:
			value = json.loads(value)
		except ValueError:
			value = [value]
	return list(value) if isinstance(value, list | tuple) else []


def _template_type(template: str) -> str:
	"""Loại kênh của mẫu tin đang bật (rỗng = dùng cho mọi kênh chat); ném lỗi nếu mẫu không có hoặc đã tắt."""
	if not _templates_available() or not frappe.db.exists(TEMPLATE, {"name": template, "enabled": 1}):
		frappe.throw(_("Hãy chọn một mẫu tin đang bật"))
	return frappe.db.get_value(TEMPLATE, template, "channel_type") or ""


def _bulk_targets(temperatures: Any, template: str, search: str | None, channel: str | None) -> dict:
	"""Khách sẽ nhận ưu đãi: Lead trong các cột đã chọn, có tài khoản chat (Zalo OA / Messenger) hợp với mẫu tin."""
	temps = [_temperature(t) for t in _parse_list(temperatures)]
	if not temps:
		frappe.throw(_("Hãy chọn ít nhất một cột"))
	tpl_type = _template_type(template)
	allowed = [tpl_type] if tpl_type else list(CHAT_TYPES)
	only_type = _channel_type(channel) if channel else None
	scope = _scope(search, channel)
	names: list[str] = []
	for t in temps:
		names += _column_names(t, scope)
	names = [n for n in names if frappe.has_permission(LEAD, "write", doc=n)]
	by_lead: dict[str, str] = {}
	if names:
		for r in frappe.get_all(
			IDENTITY,
			filters={"lead": ["in", names], "channel_type": ["in", allowed]},
			fields=["lead", "channel_type"],
			order_by="last_inbound_at desc, creation desc",
		):
			if only_type and r.channel_type != only_type:
				continue
			by_lead.setdefault(r.lead, r.channel_type)
	targets = [(n, by_lead[n]) for n in names if n in by_lead]
	counts: dict[str, int] = {}
	for _lead, ctype in targets:
		counts[ctype] = counts.get(ctype, 0) + 1
	return {
		"targets": targets,
		"by_channel": counts,
		"total": len(targets),
		"no_channel": len(names) - len(targets),
		"limit": BULK_MAX,
		"over_limit": len(targets) > BULK_MAX,
	}


@frappe.whitelist()
def bulk_offer_preview(
	temperatures: Any, template: str, search: str | None = None, channel: str | None = None
) -> dict:
	"""Số khách sẽ nhận theo từng kênh và số khách bị bỏ qua vì không có kênh nhắn được. Không gửi gì."""
	_require_crm()
	data = _bulk_targets(temperatures, template, search, channel)
	data.pop("targets")
	return data


def _filled(lead: str, channel_type: str, template: str) -> str:
	from omni_crm.crm_bridge import chat_templates

	for t in chat_templates.for_lead(lead, channel_type):
		if t.get("name") == template:
			return (t.get("text") or t.get("content") or "").strip()
	return ""


@frappe.whitelist(methods=["POST"])
def bulk_offer_send(
	temperatures: Any, template: str, search: str | None = None, channel: str | None = None
) -> dict:
	"""Gửi mẫu tin tới các khách của `bulk_offer_preview` qua hàm gửi tin của Hộp thư (tạo Omni Outbound Message).

	Tin Zalo ngoài khung miễn phí KHÔNG được gửi (không tự tiêu quỹ tin trả phí); khách từ chối liên hệ bị bỏ qua.
	"""
	_require_crm()
	data = _bulk_targets(temperatures, template, search, channel)
	if data["over_limit"]:
		frappe.throw(
			_("Mỗi lần gửi tối đa {0} khách; hãy thu hẹp bằng ô tìm kiếm hoặc bộ lọc kênh").format(BULK_MAX)
		)
	result = {"queued": 0, "blocked": 0, "needs_paid": 0, "failed": 0, "no_channel": data["no_channel"]}
	for lead, ctype in data["targets"]:
		try:
			text = _filled(lead, ctype, template)
			if not text:
				result["failed"] += 1
				continue
			res = inbox.send_zalo(lead, text) if ctype == "Zalo OA" else inbox.send_messenger(lead, text)
			status = (res or {}).get("status")
			if status == "Queued":
				result["queued"] += 1
			elif status == "confirm_required":
				result["needs_paid"] += 1
			else:
				result["blocked"] += 1
			frappe.db.commit()  # nosemgrep: mỗi khách là một đơn vị việc, lỗi khách sau không hủy tin đã xếp hàng
		except Exception:
			frappe.db.rollback()
			result["failed"] += 1
	result["by_channel"] = data["by_channel"]
	return result
