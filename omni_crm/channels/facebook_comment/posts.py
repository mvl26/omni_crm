"""Bài của Trang có bình luận (`Omni Facebook Post`, ADR 0038 mục 5).

- `ensure_post`: bình luận đầu tiên của một bài tạo bản ghi bài (tên = `post_id` Meta) và đẩy job đọc nội dung bài.
- `fetch_post`: job nền đọc chữ, ảnh, đường dẫn của bài qua Graph (`pages_read_engagement`); lỗi ghi vào `fetch_error`.
- `reload_post`: nút "Tải lại" của quản lý: đọc lại bài và danh sách bình luận (`pages_read_user_content`), nạp các bình
  luận webhook chưa đưa về (cùng đường lưu với webhook nhưng bot không tự trả lời các bình luận nạp lại).
"""

from __future__ import annotations

import dataclasses
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_system_timezone, now_datetime

from omni_crm.pipeline.retry import redact
from omni_crm.queue import queue_for

POST = "Omni Facebook Post"
INBOUND = "Omni Inbound Message"
TARGET = "Omni Content Target"
FETCH_METHOD = "omni_crm.channels.facebook_comment.posts.fetch_post"
MESSAGE_MAX = 2000
COUNT_EVENTS = ("message", "oa_echo", "ignored")


def ensure_post(channel: str, post_id: str, page_id: str = "") -> str:
	"""Tên bản ghi bài (tạo nếu chưa có, kèm job đọc nội dung sau commit). Không commit."""
	post_id = str(post_id)[:140]
	if frappe.db.exists(POST, post_id):
		return post_id
	target = (
		frappe.db.get_value(TARGET, {"external_post_id": post_id}, "name") if _has_target_field() else None
	)
	doc = frappe.get_doc(
		{
			"doctype": POST,
			"post_id": post_id,
			"page_id": page_id or post_id.split("_")[0],
			"content_target": target,
		}
	)
	try:
		doc.insert(ignore_permissions=True)
	except frappe.DuplicateEntryError:  # hai bình luận đầu tiên cùng lúc
		return post_id
	enqueue_fetch(channel, post_id)
	return post_id


def _has_target_field() -> bool:
	return bool(frappe.db.has_column(TARGET, "external_post_id"))


def refresh_counts(post_id: str) -> None:
	"""Số bình luận và thời điểm bình luận cuối của bài, đếm lại từ bản ghi (không cộng dồn để không lệch)."""
	row = frappe.db.sql(
		f"select count(*), max(received_at) from `tab{INBOUND}` where fb_post=%s and event_type in %s",
		(post_id, COUNT_EVENTS),
	)[0]
	frappe.db.set_value(
		POST, post_id, {"comment_count": row[0] or 0, "last_comment_at": row[1]}, update_modified=False
	)


def enqueue_fetch(channel: str, post_id: str) -> None:
	"""Đẩy job đọc nội dung bài sau commit; lỗi enqueue chỉ ghi log (bấm "Tải lại" để đọc sau)."""

	def _enqueue() -> None:
		try:
			frappe.enqueue(
				FETCH_METHOD,
				queue=queue_for(),
				job_id=f"omni-fb-post::{post_id}",
				deduplicate=True,
				channel=channel,
				post_id=post_id,
			)
		except Exception:
			frappe.log_error(title="Omni: không đẩy được job đọc bài Facebook", message=f"post_id={post_id}")

	frappe.db.after_commit.add(_enqueue)


def graph_dt(value: Any) -> datetime | None:
	"""Thời điểm Graph trả (`2026-12-03T03:00:00+0000`) -> datetime naive theo múi giờ của site; None nếu không đọc được."""
	if not value:
		return None
	text = str(value)
	if len(text) > 5 and text[-5] in "+-" and text[-3] != ":":
		text = f"{text[:-2]}:{text[-2:]}"  # +0000 -> +00:00 cho fromisoformat
	try:
		dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
	except ValueError:
		return None
	if dt.tzinfo is None:
		return dt
	return dt.astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None)


def _values_of(data: dict) -> dict[str, Any]:
	created = graph_dt(data.get("created_time"))
	return {
		"message": str(data.get("message") or "")[:MESSAGE_MAX] or None,
		"permalink_url": str(data.get("permalink_url") or "")[:1000] or None,
		"full_picture": str(data.get("full_picture") or "")[:2000] or None,
		"status_type": str(data.get("status_type") or "")[:140] or None,
		"created_time": created,
	}


def fetch_post(channel: str, post_id: str) -> str:
	"""Job nền: đọc nội dung bài qua Graph và ghi vào bản ghi bài; trả "ok" hoặc "loi". Chạy được bằng Guest."""
	from omni_crm.channels.facebook_comment.client import CommentClient, error_text

	if not frappe.db.exists(POST, post_id) or not frappe.db.exists("Omni Channel", channel):
		return "missing"
	try:
		data = CommentClient(frappe.get_doc("Omni Channel", channel)).post(post_id)
	except Exception as e:
		frappe.db.rollback()
		frappe.db.set_value(
			POST,
			post_id,
			{"fetch_error": redact(error_text(e))[:500], "fetched_at": now_datetime()},
			update_modified=False,
		)
		frappe.db.commit()
		return "loi"
	frappe.db.set_value(
		POST,
		post_id,
		{**_values_of(data), "fetch_error": None, "fetched_at": now_datetime()},
		update_modified=False,
	)
	frappe.db.commit()
	return "ok"


def _comment_envelope(page_id: str, post_id: str, row: dict) -> dict:
	"""Một bình luận đọc từ Graph -> envelope cùng dạng file intake (để đi chung đường ánh xạ với webhook)."""
	frm = row.get("from") or {}
	who = str(frm.get("id") or "") or None
	out = bool(who) and who == page_id
	at = graph_dt(row.get("created_time"))
	occurred = at.isoformat() if at else None
	parent = (row.get("parent") or {}).get("id") or post_id
	attachment = row.get("attachment") or {}
	media = ((attachment.get("media") or {}).get("image") or {}).get("src") or attachment.get("url")
	atts = [{"type": "photo", "url": media}] if media and attachment.get("type") == "photo" else []
	value = {
		"item": "comment",
		"verb": "add",
		"comment_id": row.get("id"),
		"post_id": post_id,
		"parent_id": parent,
		"from": {"id": who, "name": frm.get("name")} if who else None,
		"message": row.get("message"),
		"created_time": row.get("created_time"),
	}
	return {
		"schema": "1",
		"event_key": f"facebook_comment:{row.get('id')}",
		"channel": "facebook_comment",
		"kind": "comment",
		"direction": "out" if out else "in",
		"occurred_at": occurred,
		"received_at": now_datetime().isoformat(),
		"sender": {"type": "page" if out else "fb_user", "value": who, "display_name": frm.get("name")},
		"content": {"text": row.get("message"), "attachments": atts},
		"thread_ref": f"facebook_comment:{post_id}",
		"source": {"account": page_id, "signature_verified": True},
		"raw": {"entry_id": page_id, "change": {"field": "feed", "value": value}, "nap_lai": 1},
	}


def reload_post(channel: str, post_id: str) -> dict[str, Any]:
	"""Đọc lại bài và bình luận; bình luận chưa có trong CRM được nạp như webhook (gắn `nap_lai` để bot không tự trả lời).

	Trả thống kê {"doc_duoc", "moi", "trung", "bo_qua", "loi_bai", "loi_binh_luan"}. Commit sau mỗi bình luận.
	"""
	from omni_crm.channels.facebook_comment import comments
	from omni_crm.channels.facebook_comment.client import CommentClient, error_text
	from omni_crm.intake_files import mapper

	channel_doc = frappe.get_doc("Omni Channel", channel)
	page_id = str(channel_doc.get("meta_page_id") or "").strip() or post_id.split("_")[0]
	stats: dict[str, Any] = {"doc_duoc": 0, "moi": 0, "trung": 0, "bo_qua": 0}
	ensure_post(channel, post_id, page_id)
	frappe.db.commit()
	client = CommentClient(channel_doc)
	try:
		frappe.db.set_value(
			POST,
			post_id,
			{**_values_of(client.post(post_id)), "fetch_error": None, "fetched_at": now_datetime()},
			update_modified=False,
		)
	except Exception as e:
		stats["loi_bai"] = error_text(e)
	frappe.db.commit()
	try:
		rows = client.comments(post_id)
	except Exception as e:
		stats["loi_binh_luan"] = error_text(e)
		return stats
	stats["doc_duoc"] = len(rows)
	for row in rows:
		if not row.get("id"):
			continue
		env = _comment_envelope(page_id, post_id, row)
		mapped = mapper.with_channel(env, mapper.map_envelope(env), channel)
		if mapped.skip or mapped.event is None:
			stats["bo_qua"] += 1
			continue
		profile = {**(mapped.event.sender_profile or {}), "nap_lai": 1}
		result = comments.save(channel, dataclasses.replace(mapped.event, sender_profile=profile))
		stats[result] = stats.get(result, 0) + 1
		if result == "moi" and row.get("is_hidden"):
			found = comments.find(channel, str(row["id"]), ["name"])
			if found:
				frappe.db.set_value(
					INBOUND, found.name, "fb_comment_state", comments.HIDDEN, update_modified=False
				)
		frappe.db.commit()
	refresh_counts(post_id)
	frappe.db.commit()
	return stats
