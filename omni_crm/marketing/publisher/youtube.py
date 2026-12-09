"""YouTube: đăng video và Shorts lên kênh đã kết nối ở Omni YouTube Settings (ADR 0039).

- yt_video / yt_short: tải tệp video của bài lên bằng giao thức resumable. YouTube tự xếp Shorts khi video dọc hoặc
  vuông, dài tối đa 3 phút: chọn yt_short mà video ngang hoặc dài hơn thì báo lỗi dữ liệu trước khi tải.
- Tiêu đề = tiêu đề bài, mô tả = caption (thêm link theo dõi ở cuối chỉ khi người soạn tick "Thêm link theo dõi"),
  chế độ hiển thị, trẻ em, nội dung AI, thẻ do người soạn chọn trên nền tảng đăng (Required Minimum Functionality
  của YouTube: người dùng tự đặt tiêu đề, mô tả, chế độ hiển thị; CRM không cắt hay sửa giá trị của người dùng).
- Phiên tải lên giữ trong cache theo dòng đăng: lần thử sau hỏi phiên còn thiếu bao nhiêu rồi gửi tiếp, xong rồi thì
  lấy luôn video (không tải trùng).
- Số liệu: lượt xem, thích, bình luận qua `videos.list` (1 đơn vị hạn mức mỗi video).
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from omni_crm.marketing import rules
from omni_crm.marketing.publisher.base import Adapter, PublishResult
from omni_crm.marketing.publisher.content import Payload
from omni_crm.marketing.publisher.errors import (
	ProviderError,
	PublishError,
	PublishValidationError,
	TerminalError,
)
from omni_crm.marketing.youtube import client, media
from omni_crm.marketing.youtube.client import YouTubeError

TARGET = "Omni Content Target"
ITEM = "Omni Content Item"
TITLE_MAX = 100
DESCRIPTION_MAX_BYTES = 5000
TAGS_MAX = 500
VIDEO_MAX_BYTES = 512 * 1024 * 1024  # đọc cả tệp vào bộ nhớ worker: giữ mức vừa phải
MIME = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}
SESSION_TTL = 5 * 24 * 3600  # phiên resumable của Google sống khoảng một tuần
PRIVACY = ("public", "unlisted", "private")


@dataclass
class Options:
	privacy: str
	append_link: bool
	notify: bool
	made_for_kids: bool
	synthetic: bool
	tags: list[str]
	video_url: str


def _session_key(target: str) -> str:
	return f"omni:yt:upload:{target}"


def options(target: str) -> Options:
	row = frappe.db.get_value(
		TARGET,
		target,
		[
			"content_item",
			"yt_privacy",
			"yt_append_link",
			"yt_notify_subscribers",
			"yt_made_for_kids",
			"yt_synthetic_media",
			"yt_tags",
		],
		as_dict=True,
	)
	video = frappe.db.get_value(ITEM, row.content_item, "video") if row and row.content_item else ""
	privacy = (row.yt_privacy or "public") if row else "public"
	return Options(
		privacy=privacy if privacy in PRIVACY else "public",
		append_link=cint(row.yt_append_link if row and row.yt_append_link is not None else 1) == 1,
		notify=cint(row.yt_notify_subscribers if row and row.yt_notify_subscribers is not None else 1) == 1,
		made_for_kids=bool(cint(row.yt_made_for_kids)) if row else False,
		synthetic=bool(cint(row.yt_synthetic_media)) if row else False,
		tags=split_tags(row.yt_tags if row else ""),
		video_url=str(video or "").strip(),
	)


def split_tags(text: str | None) -> list[str]:
	"""Thẻ cách nhau bằng dấu phẩy hoặc xuống dòng; bỏ trống và trùng (giữ thứ tự)."""
	out: list[str] = []
	for raw in str(text or "").replace("\n", ",").split(","):
		tag = raw.strip()
		if tag and tag not in out:
			out.append(tag)
	return out


def description(payload: Payload, opts: Options) -> str:
	return _description(payload.caption, payload.tracking_url, opts)


def _description(caption: str | None, tracking_url: str | None, opts: Options) -> str:
	text = (caption or "").strip()
	if opts.append_link and tracking_url:
		text = f"{text}\n\n{tracking_url}" if text else tracking_url
	return text


def check_text(title: str, desc: str, tags: list[str]) -> None:
	"""Giới hạn của YouTube cho tiêu đề, mô tả, thẻ; ném PublishValidationError (không cắt chữ của người dùng)."""
	if not title:
		raise PublishValidationError(_("Bài YouTube thiếu tiêu đề"))
	if len(title) > TITLE_MAX:
		raise PublishValidationError(
			_("Tiêu đề YouTube dài {0} ký tự, tối đa {1}").format(len(title), TITLE_MAX)
		)
	if len(desc.encode("utf-8")) > DESCRIPTION_MAX_BYTES:
		raise PublishValidationError(
			_("Mô tả YouTube (caption và link theo dõi) dài {0} byte, tối đa {1}: rút gọn caption").format(
				len(desc.encode("utf-8")), DESCRIPTION_MAX_BYTES
			)
		)
	for label, text in ((_("Tiêu đề"), title), (_("Mô tả"), desc), (_("Thẻ"), ",".join(tags))):
		if "<" in text or ">" in text:
			raise PublishValidationError(_("{0} YouTube không được chứa dấu < hoặc >").format(label))
	tag_len = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(len(tags) - 1, 0)
	if tag_len > TAGS_MAX:
		raise PublishValidationError(_("Thẻ YouTube dài {0} ký tự, tối đa {1}").format(tag_len, TAGS_MAX))


def check_before_approve(doc, target: str, tracking_url: str) -> None:
	"""Lúc duyệt (approval.approve): báo ngay lỗi tiêu đề, mô tả, thẻ, đuôi tệp video thay vì đợi tới giờ đăng.
	Lúc đăng vẫn kiểm lại đầy đủ (kể cả Shorts dọc / ≤ 3 phút, phải đọc tệp)."""
	opts = options(target)
	try:
		check_text((doc.title or "").strip(), _description(doc.caption, tracking_url, opts), opts.tags)
		ext = os.path.splitext(opts.video_url.split("?")[0])[1].lower()
		if opts.video_url and ext not in MIME:
			raise PublishValidationError(
				_("Video YouTube phải là tệp {0}").format(", ".join(e.lstrip(".").upper() for e in MIME))
			)
	except PublishValidationError as e:
		frappe.throw(str(e), title=_("YouTube"))


def metadata(payload: Payload, opts: Options, settings=None) -> dict[str, Any]:
	"""Thân yêu cầu `videos.insert` (snippet + status). Ném PublishValidationError, không cắt chữ của người dùng."""
	title = (payload.title or "").strip()
	desc = description(payload, opts)
	check_text(title, desc, opts.tags)
	settings = settings or frappe.get_single(client.SETTINGS)
	language = settings.default_language or "vi"
	snippet: dict[str, Any] = {
		"title": title,
		"description": desc,
		"categoryId": str(settings.category_id or "28"),
		"defaultLanguage": language,
		"defaultAudioLanguage": language,
	}
	if opts.tags:
		snippet["tags"] = opts.tags
	return {
		"snippet": snippet,
		"status": {
			"privacyStatus": opts.privacy,
			"selfDeclaredMadeForKids": opts.made_for_kids,
			"containsSyntheticMedia": opts.synthetic,
			"embeddable": True,
		},
	}


def read_video(file_url: str) -> tuple[str, bytes, str]:
	"""(tên tệp, nội dung, MIME) của video bài; đọc trên đĩa hoặc kho S3. Tệp riêng tư cũng được (CRM tự đọc)."""
	from omni_crm.marketing import s3_media

	if not file_url:
		raise PublishValidationError(_("Bài YouTube chưa có video"))
	ext = os.path.splitext(file_url.split("?")[0])[1].lower()
	if ext not in MIME:
		raise PublishValidationError(
			_("Video YouTube phải là tệp {0}").format(", ".join(e.lstrip(".").upper() for e in MIME))
		)
	name = frappe.db.get_value("File", {"file_url": file_url, "is_folder": 0}, "name")
	if not name:
		raise PublishValidationError(
			_("Không tìm thấy video {0} trong CRM").format(file_url.rsplit("/", 1)[-1])
		)
	doc = frappe.get_doc("File", name)
	if int(doc.file_size or 0) > VIDEO_MAX_BYTES:
		raise PublishValidationError(
			_("Video {0} MB, CRM tải lên YouTube tối đa {1} MB").format(
				round(int(doc.file_size) / 1048576, 1), VIDEO_MAX_BYTES // 1048576
			)
		)
	try:
		data = s3_media.file_content(doc)
	except Exception as e:
		raise ProviderError(_("Không đọc được video trong CRM ({0})").format(type(e).__name__)) from None
	if not data:
		raise PublishValidationError(_("Tệp video rỗng"))
	if len(data) > VIDEO_MAX_BYTES:
		raise PublishValidationError(_("Video lớn hơn {0} MB").format(VIDEO_MAX_BYTES // 1048576))
	return (doc.file_name or f"video{ext}"), data, MIME[ext]


def check_shorts(post_format: str, data: bytes, mime: str) -> media.VideoInfo | None:
	"""yt_short mà video ngang hoặc dài hơn 3 phút -> lỗi dữ liệu (YouTube sẽ xếp là video thường)."""
	info = media.probe(data) if mime in ("video/mp4", "video/quicktime") else None
	if post_format != "yt_short" or not info:
		return info
	if not info.is_vertical_or_square:
		raise PublishValidationError(
			_(
				"Video ngang ({0} x {1}): YouTube chỉ xếp vào Shorts video dọc hoặc vuông. Đổi định dạng sang Video, "
				"hoặc dùng video dọc"
			).format(info.width, info.height)
		)
	if info.duration > media.SHORTS_MAX_SECONDS + 0.5:
		raise PublishValidationError(
			_("Video dài {0} giây: Shorts tối đa 3 phút. Đổi định dạng sang Video, hoặc cắt ngắn").format(
				int(info.duration)
			)
		)
	return info


def watch_url(video_id: str, post_format: str = "") -> str:
	if post_format == "yt_short":
		return f"https://www.youtube.com/shorts/{video_id}"
	return f"https://www.youtube.com/watch?v={video_id}"


def to_publish_error(e: YouTubeError) -> PublishError:
	cls = {client.VALIDATION: PublishValidationError, client.TERMINAL: TerminalError}.get(
		e.kind, ProviderError
	)
	return cls(e.message, http_status=e.http_status, ambiguous=e.ambiguous)


def _fingerprint(data: bytes) -> str:
	return hashlib.sha256(data).hexdigest()


class YouTubeAdapter(Adapter):
	platform = rules.YOUTUBE

	def publish(self, payload: Payload, *, sleep=time.sleep) -> PublishResult:
		opts = options(payload.target)
		meta = metadata(payload, opts)  # lỗi chữ báo trước khi đọc video
		_name, data, mime = read_video(opts.video_url)
		check_shorts(payload.post_format, data, mime)
		try:
			video = self._upload(payload.target, meta, data, mime, opts.notify, sleep)
		except YouTubeError as e:
			raise to_publish_error(e) from None
		video_id = str(video.get("id") or "")
		if not video_id:
			raise ProviderError(_("YouTube không trả mã video"))
		frappe.cache().delete_value(_session_key(payload.target))
		return PublishResult(video_id, watch_url(video_id, payload.post_format))

	def _upload(self, target: str, meta: dict, data: bytes, mime: str, notify: bool, sleep) -> dict:
		"""Gửi tiếp phiên cũ của dòng này nếu cùng tệp; không thì mở phiên mới."""
		cache = frappe.cache()
		key = _session_key(target)
		fingerprint = _fingerprint(data)
		session = cache.get_value(key, expires=True)
		if isinstance(session, dict) and session.get("fingerprint") == fingerprint and session.get("uri"):
			try:
				offset, video = client.upload_status(session["uri"], len(data))
			except client.SessionExpired:
				cache.delete_value(key)
			else:
				return video or client.send(session["uri"], data, offset, mime, sleep=sleep)
		uri = client.start_upload(meta, len(data), mime, notify)
		cache.set_value(key, {"uri": uri, "fingerprint": fingerprint}, expires_in_sec=SESSION_TTL)
		return client.send(uri, data, 0, mime, sleep=sleep)

	def reconcile(self, payload: Payload, since_minutes: int = 30) -> PublishResult | None:
		"""Lần thử sau: phiên tải lên đã xong thì lấy video; không thì tìm video mới có mã theo dõi trong mô tả."""
		try:
			session = frappe.cache().get_value(_session_key(payload.target), expires=True)
			if isinstance(session, dict) and session.get("uri"):
				size = self._session_size(payload)
				if size:
					try:
						_got, video = client.upload_status(session["uri"], size)
					except client.SessionExpired:
						video = None
					if video and video.get("id"):
						frappe.cache().delete_value(_session_key(payload.target))
						return PublishResult(
							str(video["id"]), watch_url(str(video["id"]), payload.post_format)
						)
				return None  # phiên còn dở: publish() gửi tiếp, không đăng mù
			opts = options(payload.target)
			if not (opts.append_link and payload.marker):
				return None
			playlist = frappe.db.get_single_value(client.SETTINGS, "uploads_playlist_id")
			for video in client.recent_uploads(playlist):
				if video["id"] and payload.marker in video["description"]:
					return PublishResult(video["id"], watch_url(video["id"], payload.post_format))
		except YouTubeError as e:
			raise to_publish_error(e) from None
		return None

	def _session_size(self, payload: Payload) -> int:
		"""Cỡ tệp video của bài (để hỏi phiên), 0 nếu không đọc được."""
		opts = options(payload.target)
		size = frappe.db.get_value("File", {"file_url": opts.video_url, "is_folder": 0}, "file_size")
		return int(size or 0)

	def fetch_permalink(self, payload: Payload, external_post_id: str) -> str:
		return watch_url(external_post_id, payload.post_format)

	def fetch_insights(self, channel: str, external_post_id: str) -> dict[str, int | None]:
		video = client.video_stats(external_post_id)
		stats = (video or {}).get("statistics") or {}

		def num(key: str) -> int | None:
			value = stats.get(key)
			return int(value) if str(value or "").isdigit() else None

		return {"video_views": num("viewCount"), "likes": num("likeCount"), "comments": num("commentCount")}

	def check(self, channel: str) -> dict[str, Any]:
		from omni_crm.marketing.youtube import connect

		return connect.check()
