"""Lời gọi Graph cho kênh Facebook Comment (ADR 0038): trả lời công khai, ẩn/hiện, nhắn riêng, đọc bài và bình luận.

Dùng lại `MessengerClient` (token Page, phân loại lỗi, chế độ thử): kênh bình luận dùng chung token System User với kênh
Messenger. Lỗi thiếu quyền và bình luận không còn được dịch lại theo từng thao tác để nhân viên biết quyền nào còn thiếu.

Quyền Meta của từng thao tác:
- trả lời công khai, ẩn/hiện: `pages_manage_engagement`;
- đọc nội dung bài: `pages_read_engagement`;
- đọc danh sách bình luận của bài: `pages_read_user_content`;
- nhắn riêng (private reply): `pages_messaging`, một tin cho mỗi bình luận, trong 7 ngày.
"""

from __future__ import annotations

import uuid
from typing import Any

from frappe import _

from omni_crm import flags
from omni_crm.channels.meta_messenger.client import (
	PERMANENT,
	TRANSIENT,
	MessengerClient,
	MessengerError,
)

POST_FIELDS = "id,message,permalink_url,full_picture,created_time,status_type"
COMMENT_FIELDS = "id,message,from{id,name},created_time,is_hidden,parent{id},attachment{type,url,media}"
COMMENTS_PAGE = 100
COMMENTS_MAX = 500  # tối đa số bình luận đọc về trong một lần "Tải lại"
PERMISSION_CODES = {10, 200}
MISSING_SUBCODES = {33}  # "Object with ID ... does not exist": bình luận/bài đã bị xóa hoặc không thấy được
PERMISSIONS = {
	"reply": "pages_manage_engagement",
	"hide": "pages_manage_engagement",
	"post": "pages_read_engagement",
	"comments": "pages_read_user_content",
	"private": "pages_messaging",
}


class CommentClient(MessengerClient):
	"""Lời gọi Graph cho một Omni Channel loại Facebook Comment (cùng các ô `meta_*` với kênh Messenger)."""

	def _call(self, action: str, method: str, path: str, **kwargs: Any) -> dict:
		"""`_request` kèm thông điệp lỗi theo thao tác (`action` là khóa của PERMISSIONS)."""
		try:
			return self._request(method, path, **kwargs)
		except MessengerError as e:
			raise _explain(action, e) from e

	def reply(self, comment_id: str, text: str) -> str:
		"""Trả lời công khai dưới một bình luận; trả `comment_id` Meta cấp cho câu trả lời (khớp echo của webhook)."""
		text = (text or "").strip()
		if not text:
			raise MessengerError(None, PERMANENT, _("Nội dung trả lời đang trống"))
		if flags.sandbox():
			return f"sandbox:{uuid.uuid4().hex[:16]}"
		data = self._call("reply", "POST", f"/{comment_id}/comments", json={"message": text})
		return str(data.get("id") or "")

	def set_hidden(self, comment_id: str, hidden: bool) -> None:
		"""Ẩn hoặc hiện lại một bình luận trên Trang (người viết và bạn bè của họ vẫn thấy khi bị ẩn)."""
		if flags.sandbox():
			return
		self._call("hide", "POST", f"/{comment_id}", json={"is_hidden": bool(hidden)})

	def private_reply(self, comment_id: str, text: str) -> str:
		"""Nhắn riêng cho người bình luận qua Messenger (`recipient.comment_id`); trả mã tin Messenger."""
		text = (text or "").strip()
		if not text:
			raise MessengerError(None, PERMANENT, _("Nội dung tin nhắn đang trống"))
		if flags.sandbox():
			return f"sandbox:{uuid.uuid4().hex[:16]}"
		if not self.page_id:
			raise MessengerError(None, PERMANENT, _("Kênh bình luận chưa có Page ID"))
		body = {"recipient": {"comment_id": comment_id}, "message": {"text": text}}
		data = self._call("private", "POST", f"/{self.page_id}/messages", json=body)
		return str(data.get("message_id") or "")

	def post(self, post_id: str) -> dict:
		"""Nội dung một bài của Trang (chữ, ảnh đại diện, đường dẫn, thời điểm đăng)."""
		return self._call("post", "GET", f"/{post_id}", params={"fields": POST_FIELDS})

	def comments(self, post_id: str, limit: int = COMMENTS_MAX) -> list[dict]:
		"""Bình luận của một bài, cũ trước, gồm cả trả lời lồng nhau (`filter=stream`); tối đa `limit`."""
		out: list[dict] = []
		params: dict[str, Any] = {
			"fields": COMMENT_FIELDS,
			"filter": "stream",
			"order": "chronological",
			"limit": COMMENTS_PAGE,
		}
		while len(out) < limit:
			data = self._call("comments", "GET", f"/{post_id}/comments", params=params)
			rows = data.get("data") if isinstance(data.get("data"), list) else []
			out.extend(r for r in rows if isinstance(r, dict))
			after = ((data.get("paging") or {}).get("cursors") or {}).get("after")
			if not rows or not after or not (data.get("paging") or {}).get("next"):
				break
			params = {**params, "after": after}
		return out[:limit]


def _explain(action: str, e: MessengerError) -> MessengerError:
	"""Dịch lại lỗi Graph cho thao tác bình luận; giữ `kind` để pipeline quyết thử lại hay không."""
	if e.kind == TRANSIENT:
		return e
	if e.code in PERMISSION_CODES:
		message = _(
			"Ứng dụng Meta chưa có quyền {0} cho thao tác này (đang chờ Meta duyệt hoặc token chưa cấp lại)."
		).format(PERMISSIONS.get(action, "?"))
		return MessengerError(e.code, PERMANENT, message, e.http_status, e.subcode)
	if e.code == 100 and e.subcode in MISSING_SUBCODES:
		message = _("Bình luận hoặc bài viết không còn trên Facebook (đã bị xóa hoặc Trang không còn thấy).")
		return MessengerError(e.code, PERMANENT, message, e.http_status, e.subcode)
	return e


def error_text(e: Exception) -> str:
	"""Thông điệp an toàn để hiện cho người dùng (không có token, không có nội dung khách)."""
	return getattr(e, "message_vi", None) or _("Lỗi khi gọi Meta ({0})").format(type(e).__name__)
