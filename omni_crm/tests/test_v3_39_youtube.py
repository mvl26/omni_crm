"""TD39 (ADR 0039): đăng video và Shorts lên YouTube từ Marketing Hub, kết nối kênh bằng OAuth, số liệu video.

Giả lập Google bằng cách thay `requests` trong `omni_crm.marketing.youtube.client`, không gọi mạng.
"""

from __future__ import annotations

import struct
from unittest import mock

import frappe
from frappe.utils import add_to_date, now_datetime

from omni_crm.marketing import approval, channels, insights, rules
from omni_crm.marketing.publisher import base, content, run
from omni_crm.marketing.publisher import youtube as yt
from omni_crm.marketing.publisher.errors import ProviderError, PublishValidationError, TerminalError
from omni_crm.marketing.youtube import client, connect, media
from omni_crm.tests.test_v3_10_publisher import PREFIX as PUB_PREFIX
from omni_crm.tests.test_v3_33_media_storage import ITEM
from omni_crm.tests.test_v3_35_video_pdf import VideoCase

TARGET = "Omni Content Target"
SETTINGS = client.SETTINGS
CLIENT_ID = "td39-khong-that.apps.googleusercontent.com"
REFRESH = "td39-refresh-token-khong-that-" + "r" * 20
SESSION_URI = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=td39"


# ---------------------------------------------------------------- MP4 giả


def _box(kind: bytes, payload: bytes) -> bytes:
	return struct.pack(">I4s", 8 + len(payload), kind) + payload


def _mvhd(seconds: float, version: int = 0) -> bytes:
	scale = 1000
	if version == 1:
		body = bytes([1, 0, 0, 0]) + struct.pack(">QQIQ", 0, 0, scale, int(seconds * scale))
	else:
		body = bytes(4) + struct.pack(">IIII", 0, 0, scale, int(seconds * scale))
	return _box(b"mvhd", body + bytes(80))


def _trak(handler: bytes, width: int = 0, height: int = 0, rotate: bool = False) -> bytes:
	matrix = (
		struct.pack(">9i", 0, 0x10000, 0, -0x10000, 0, 0, 0, 0, 0x40000000)
		if rotate
		else struct.pack(">9i", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
	)
	tkhd = bytes(4) + struct.pack(">IIIII", 0, 0, 1, 0, 0) + bytes(8) + bytes(8) + matrix
	tkhd += struct.pack(">II", width << 16, height << 16)
	hdlr = _box(b"hdlr", bytes(8) + handler + bytes(13))
	return _box(b"trak", _box(b"tkhd", tkhd) + _box(b"mdia", hdlr))


def mp4(width: int, height: int, seconds: float, rotate: bool = False, version: int = 0) -> bytes:
	moov = _box(b"moov", _mvhd(seconds, version) + _trak(b"soun") + _trak(b"vide", width, height, rotate))
	return _box(b"ftyp", b"isom" + bytes(4)) + _box(b"mdat", b"x" * 200) + moov


# ---------------------------------------------------------------- Google giả


class Resp:
	def __init__(self, status: int, body=None, headers=None):
		self.status_code = status
		self._body = body
		self.headers = headers or {}

	def json(self):
		if self._body is None:
			raise ValueError("no json")
		return self._body


def api_error(status: int, reason: str, message: str = "lỗi thử") -> Resp:
	return Resp(status, {"error": {"code": status, "message": message, "errors": [{"reason": reason}]}})


class FakeGoogle:
	"""Thay requests.post / requests.request; mỗi lời gọi lấy câu trả lời kế tiếp theo (phương thức, đầu URL)."""

	def __init__(self):
		self.calls: list[dict] = []
		self.queue: list[tuple[str, str, object]] = []

	def add(self, method: str, prefix: str, resp) -> FakeGoogle:
		self.queue.append((method, prefix, resp))
		return self

	def _next(self, method: str, url: str, **kw):
		self.calls.append({"method": method, "url": url, **kw})
		for i, (m, prefix, resp) in enumerate(self.queue):
			if m == method and url.startswith(prefix):
				self.queue.pop(i)
				if isinstance(resp, Exception):
					raise resp
				return resp
		raise AssertionError(f"lời gọi không mong đợi: {method} {url}")

	def post(self, url, data=None, params=None, timeout=None):
		return self._next("POST", url, data=data, params=params)

	def request(self, method, url, params=None, json=None, data=None, headers=None, timeout=None):
		return self._next(method, url, params=params, json=json, data=data, headers=headers)

	def token(self, access: str = "td39-access") -> FakeGoogle:
		return self.add("POST", client.TOKEN_URL, Resp(200, {"access_token": access, "expires_in": 3599}))

	def count(self, method: str, prefix: str) -> int:
		return sum(1 for c in self.calls if c["method"] == method and c["url"].startswith(prefix))


class YouTubeCase(VideoCase):
	def setUp(self):
		super().setUp()
		self.google = FakeGoogle()
		mock.patch.object(client.requests, "post", self.google.post).start()
		mock.patch.object(client.requests, "request", self.google.request).start()
		mock.patch.object(client, "CHUNK", 64).start()  # nhiều khúc với tệp nhỏ
		mock.patch.object(connect, "_sandbox", return_value=False).start()  # site thử bật sandbox
		self.addCleanup(self.clear_youtube)
		self.clear_youtube()

	def clear_youtube(self):
		frappe.cache().delete_keys("omni:yt:")
		doc = frappe.get_single(SETTINGS)
		doc.client_id = None
		doc.client_secret = ""
		doc.refresh_token = ""
		doc.channel_id = doc.channel_title = doc.uploads_playlist_id = doc.granted_scopes = None
		doc.connected_by = doc.connected_at = None
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.db.commit()

	def connect_settings(self, channel_id: str = "UCtd39"):
		doc = frappe.get_single(SETTINGS)
		doc.client_id = CLIENT_ID
		doc.client_secret = "td39-secret-khong-that"
		doc.refresh_token = REFRESH
		doc.channel_id = channel_id
		doc.channel_title = "Kênh thử TD39"
		doc.uploads_playlist_id = "UUtd39"
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.db.commit()

	def yt_item(self, fmt: str = "yt_video", video=None, **target_values) -> tuple[str, str]:
		camp = frappe.get_doc(
			{
				"doctype": "Omni Campaign",
				"campaign_name": f"{PUB_PREFIX} youtube {frappe.generate_hash(length=6)}",
				"platform": "Đa kênh",
				"status": "Đang chạy",
			}
		).insert(ignore_permissions=True)
		item = frappe.get_doc(
			{
				"doctype": ITEM,
				"campaign": camp.name,
				"title": target_values.pop("title", "SPD cho phòng khám trong 60 giây"),
				"caption": target_values.pop("caption", "Miyano giới thiệu SPD.\nĐặt lịch demo"),
				"video": video,
				"quality_score": 95,
			}
		)
		item.flags.score_via_ai = True
		item.insert(ignore_permissions=True)
		target = frappe.get_doc(
			{
				"doctype": TARGET,
				"content_item": item.name,
				"platform": rules.YOUTUBE,
				"post_format": fmt,
				"scheduled_at": add_to_date(now_datetime(), minutes=5),
				**target_values,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			TARGET, target.name, "tracking_url", "https://x.vn/spd/?utm_source=youtube&utm_content=bai-01"
		)
		frappe.db.commit()
		return item.name, target.name


# ---------------------------------------------------------------- mô hình


class TestYouTubeModel(YouTubeCase):
	def test_formats_and_utm(self):
		self.assertTrue(rules.check_format(rules.YOUTUBE, "yt_video"))
		self.assertTrue(rules.check_format(rules.YOUTUBE, "yt_short"))
		self.assertFalse(rules.check_format(rules.FACEBOOK, "yt_video"))
		self.assertIn(
			"utm_source=youtube", rules.tracking_url("https://x.vn", "/spd/", rules.YOUTUBE, "c", "bai-01")
		)
		self.assertIn(
			"utm_medium=video", rules.tracking_url("https://x.vn", "/spd/", rules.YOUTUBE, "c", "bai-01")
		)
		self.assertIsInstance(base.get_adapter(rules.YOUTUBE), yt.YouTubeAdapter)

	def test_target_without_channel_and_privacy_check(self):
		_item, target = self.yt_item(channel_account=self.zalo)
		self.assertIsNone(
			frappe.db.get_value(TARGET, target, "channel_account"), "YouTube không gắn Omni Channel"
		)
		self.assertEqual(frappe.db.get_value(TARGET, target, "yt_privacy"), "public")
		doc = frappe.get_doc(TARGET, target)
		doc.yt_privacy = "everyone"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_approve_needs_video(self):
		item, _t = self.yt_item()
		approval.submit(item)
		with self.assertRaisesRegex(frappe.ValidationError, "cần video đăng kèm"):
			approval.approve(item)
		item2, _t2 = self.yt_item(video=self.file(".mp4"))
		approval.submit(item2)
		approval.approve(item2)
		self.assertEqual(frappe.db.get_value(ITEM, item2, "status"), rules.I_SCHEDULED)

	def test_approve_checks_youtube_text_early(self):
		video = self.file(".mp4")
		item, _t = self.yt_item(video=video, title="T" * 101)
		approval.submit(item)
		with self.assertRaisesRegex(frappe.ValidationError, "Tiêu đề YouTube dài 101"):
			approval.approve(item)
		self.assertEqual(frappe.db.get_value(ITEM, item, "status"), rules.I_REVIEW, "chưa lên lịch")
		item2, _t2 = self.yt_item(video=video, yt_tags="spd, <b>")
		approval.submit(item2)
		with self.assertRaisesRegex(frappe.ValidationError, "Thẻ YouTube không được chứa"):
			approval.approve(item2)
		frappe.db.set_value(TARGET, _t2, "yt_tags", "spd, thiết bị y tế")
		approval.approve(item2)
		self.assertEqual(frappe.db.get_value(ITEM, item2, "status"), rules.I_SCHEDULED)

	def test_social_channels_list_has_youtube_row(self):
		row = next(r for r in channels.accounts() if r["platform"] == rules.YOUTUBE)
		self.assertEqual(row["name"], connect.ACCOUNT)
		self.assertEqual(row["status"], channels.NOT_CONNECTED)
		self.connect_settings()
		row = next(r for r in channels.accounts() if r["platform"] == rules.YOUTUBE)
		self.assertEqual(row["status"], channels.CONNECTED)
		self.assertEqual(row["account_name"], "Kênh thử TD39")
		self.assertNotIn(REFRESH, frappe.as_json(row))
		# Mô tả hiện cho người dùng ở Thiết lập > Mạng xã hội: không kèm mã tài liệu nội bộ ("ADR 0039")
		for r in channels.accounts():
			self.assertNotIn("ADR", r["description"])


# ---------------------------------------------------------------- dữ liệu gửi YouTube


class TestYouTubeMetadata(YouTubeCase):
	def payload(self, target: str) -> content.Payload:
		return content.build(target)

	def test_title_description_and_status(self):
		_item, target = self.yt_item(
			video=self.file(".mp4"),
			yt_privacy="unlisted",
			yt_synthetic_media=1,
			yt_tags="SPD, vật tư y tế,SPD",
		)
		meta = yt.metadata(self.payload(target), yt.options(target))
		self.assertEqual(meta["snippet"]["title"], "SPD cho phòng khám trong 60 giây")
		self.assertTrue(meta["snippet"]["description"].endswith("utm_content=bai-01"))
		self.assertEqual(meta["snippet"]["tags"], ["SPD", "vật tư y tế"])
		self.assertEqual(meta["snippet"]["categoryId"], "28")
		self.assertEqual(meta["snippet"]["defaultLanguage"], "vi")
		self.assertEqual(meta["status"]["privacyStatus"], "unlisted")
		self.assertIs(meta["status"]["containsSyntheticMedia"], True)
		self.assertIs(meta["status"]["selfDeclaredMadeForKids"], False)

	def test_link_only_when_user_ticks_it(self):
		_item, target = self.yt_item(video=self.file(".mp4"), yt_append_link=0)
		meta = yt.metadata(self.payload(target), yt.options(target))
		self.assertEqual(meta["snippet"]["description"], "Miyano giới thiệu SPD.\nĐặt lịch demo")

	def test_limits_are_errors_not_truncation(self):
		_item, target = self.yt_item(video=self.file(".mp4"), title="T" * 101)
		with self.assertRaisesRegex(PublishValidationError, "101 ký tự"):
			yt.metadata(self.payload(target), yt.options(target))
		_item, target = self.yt_item(video=self.file(".mp4"), caption="ố" * 2000)
		with self.assertRaisesRegex(PublishValidationError, "byte"):
			yt.metadata(self.payload(target), yt.options(target))
		_item, target = self.yt_item(video=self.file(".mp4"), caption="Giá <1 triệu")
		with self.assertRaisesRegex(PublishValidationError, "dấu < hoặc >"):
			yt.metadata(self.payload(target), yt.options(target))
		_item, target = self.yt_item(video=self.file(".mp4"), yt_tags=",".join(f"the {i}" for i in range(80)))
		with self.assertRaisesRegex(PublishValidationError, "Thẻ YouTube dài"):
			yt.metadata(self.payload(target), yt.options(target))

	def test_read_video_types_and_size(self):
		with self.assertRaisesRegex(PublishValidationError, "chưa có video"):
			yt.read_video("")
		with self.assertRaisesRegex(PublishValidationError, "MP4"):
			yt.read_video(self.file(".avi"))
		name, data, mime = yt.read_video(self.file(".mov", private=1))
		self.assertTrue(name.endswith(".mov"))
		self.assertEqual(mime, "video/quicktime")
		self.assertGreater(len(data), 10)
		with mock.patch.object(yt, "VIDEO_MAX_BYTES", 5):
			with self.assertRaisesRegex(PublishValidationError, "tối đa"):
				yt.read_video(self.file(".mp4"))


class TestVideoProbe(YouTubeCase):
	def test_probe_shapes(self):
		info = media.probe(mp4(1920, 1080, 61.5))
		self.assertEqual((info.width, info.height, info.duration), (1920, 1080, 61.5))
		self.assertFalse(info.fits_shorts)
		info = media.probe(mp4(1080, 1920, 45))
		self.assertTrue(info.fits_shorts)
		info = media.probe(mp4(1920, 1080, 30, rotate=True))  # điện thoại quay dọc, lưu ngang kèm xoay
		self.assertEqual((info.width, info.height), (1080, 1920))
		info = media.probe(mp4(1080, 1080, 179.9, version=1))
		self.assertTrue(info.fits_shorts, "vuông, 179,9 giây vẫn là Shorts")
		self.assertIsNone(media.probe(b"\x00\x00\x00\x18ftypmp42" + bytes(64)))
		self.assertIsNone(media.probe(b"rac"))

	def test_shorts_check(self):
		with self.assertRaisesRegex(PublishValidationError, "Video ngang"):
			yt.check_shorts("yt_short", mp4(1920, 1080, 30), "video/mp4")
		with self.assertRaisesRegex(PublishValidationError, "Shorts tối đa 3 phút"):
			yt.check_shorts("yt_short", mp4(1080, 1920, 240), "video/mp4")
		self.assertIsNotNone(yt.check_shorts("yt_short", mp4(1080, 1920, 59), "video/mp4"))
		self.assertIsNotNone(yt.check_shorts("yt_video", mp4(1920, 1080, 600), "video/mp4"))
		self.assertIsNone(yt.check_shorts("yt_short", b"webm", "video/webm"), "không đọc được thì không chặn")


# ---------------------------------------------------------------- tải lên


class TestYouTubeUpload(YouTubeCase):
	def ready(self, fmt="yt_video", data=None, **values) -> tuple[str, content.Payload, bytes]:
		self.connect_settings()
		data = data if data is not None else mp4(1080, 1920, 30)
		_item, target = self.yt_item(fmt, video=self.file(".mp4", content=data), **values)
		return target, content.build(target), data

	def test_publish_in_chunks(self):
		target, payload, data = self.ready("yt_short")
		g = self.google.token()
		g.add("POST", client.UPLOAD_URL, Resp(200, {}, {"Location": SESSION_URI}))
		chunks = (len(data) + 63) // 64
		for i in range(chunks - 1):
			g.add("PUT", SESSION_URI, Resp(308, None, {"Range": f"bytes=0-{(i + 1) * 64 - 1}"}))
		g.add("PUT", SESSION_URI, Resp(200, {"id": "vidTD39", "status": {"uploadStatus": "uploaded"}}))
		result = yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)
		self.assertEqual(result.external_post_id, "vidTD39")
		self.assertEqual(result.permalink, "https://www.youtube.com/shorts/vidTD39")
		start = next(c for c in g.calls if c["url"].startswith(client.UPLOAD_URL) and c["method"] == "POST")
		self.assertEqual(start["params"]["uploadType"], "resumable")
		self.assertEqual(start["headers"]["X-Upload-Content-Length"], str(len(data)))
		self.assertEqual(start["json"]["status"]["privacyStatus"], "public")
		sent = b"".join(c["data"] for c in g.calls if c["method"] == "PUT")
		self.assertEqual(sent, data, "gửi đủ và đúng thứ tự từng khúc")
		self.assertTrue(
			all(c["headers"]["Authorization"] == "Bearer td39-access" for c in g.calls if c.get("headers"))
		)
		self.assertIsNone(
			frappe.cache().get_value(yt._session_key(target), expires=True), "xong thì bỏ phiên"
		)

	def test_resume_existing_session_without_new_upload(self):
		target, payload, data = self.ready()
		frappe.cache().set_value(
			yt._session_key(target), {"uri": SESSION_URI, "fingerprint": yt._fingerprint(data)}
		)
		g = self.google.token()
		g.add("PUT", SESSION_URI, Resp(308, None, {"Range": f"bytes=0-{len(data) - 11}"}))  # hỏi phiên
		g.add("PUT", SESSION_URI, Resp(201, {"id": "vidResume"}))
		result = yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)
		self.assertEqual(result.external_post_id, "vidResume")
		self.assertEqual(g.count("POST", client.UPLOAD_URL), 0, "không mở phiên mới")
		last = [c for c in g.calls if c["method"] == "PUT"][-1]
		self.assertEqual(last["data"], data[-10:])
		self.assertEqual(
			last["headers"]["Content-Range"], f"bytes {len(data) - 10}-{len(data) - 1}/{len(data)}"
		)

	def test_network_error_mid_upload_asks_session_and_continues(self):
		target, payload, data = self.ready(data=mp4(1080, 1920, 30)[:100])
		g = self.google.token()
		g.add("POST", client.UPLOAD_URL, Resp(200, {}, {"Location": SESSION_URI}))
		g.add("PUT", SESSION_URI, client.requests.ConnectionError("đứt"))
		g.add("PUT", SESSION_URI, Resp(308, None, {"Range": "bytes=0-63"}))  # hỏi phiên: đã nhận 64 byte
		g.add("PUT", SESSION_URI, Resp(200, {"id": "vidNet"}))
		self.assertEqual(
			yt.YouTubeAdapter().publish(payload, sleep=lambda s: None).external_post_id, "vidNet"
		)
		last = [c for c in g.calls if c["method"] == "PUT"][-1]
		self.assertEqual(last["headers"]["Content-Range"], "bytes 64-99/100")

	def test_expired_session_starts_new_one(self):
		target, payload, data = self.ready()
		frappe.cache().set_value(
			yt._session_key(target), {"uri": SESSION_URI, "fingerprint": yt._fingerprint(data)}
		)
		g = self.google.token()
		g.add("PUT", SESSION_URI, Resp(404, {"error": {"code": 404, "message": "gone"}}))
		g.add("POST", client.UPLOAD_URL, Resp(200, {}, {"Location": SESSION_URI + "2"}))
		with mock.patch.object(client, "CHUNK", 1024 * 1024):
			g.add("PUT", SESSION_URI + "2", Resp(200, {"id": "vidNew"}))
			self.assertEqual(
				yt.YouTubeAdapter().publish(payload, sleep=lambda s: None).external_post_id, "vidNew"
			)

	def test_error_kinds(self):
		target, payload, _data = self.ready()
		cases = [
			(api_error(403, "quotaExceeded"), ProviderError, "hạn mức"),
			(api_error(403, "forbidden"), TerminalError, "từ chối"),
			(api_error(400, "invalidTitle"), PublishValidationError, "Tiêu đề không hợp lệ"),
			(api_error(403, "accessNotConfigured"), TerminalError, "YouTube Data API v3"),
			(Resp(503, None), ProviderError, "503"),
		]
		for resp, exc, text in cases:
			frappe.cache().delete_value(yt._session_key(target))
			self.google.token().add("POST", client.UPLOAD_URL, resp)
			frappe.cache().delete_value(client.ACCESS_KEY)
			with self.assertRaisesRegex(exc, text):
				yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)

	def test_token_problems(self):
		target, payload, _data = self.ready()
		self.google.add("POST", client.TOKEN_URL, Resp(400, {"error": "invalid_grant"}))
		with self.assertRaisesRegex(TerminalError, "hết hiệu lực"):
			yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)
		self.google.add("POST", client.TOKEN_URL, Resp(401, {"error": "invalid_client"}))
		with self.assertRaisesRegex(TerminalError, "Client secret"):
			yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)
		self.clear_youtube()
		with self.assertRaisesRegex(TerminalError, "Chưa kết nối"):
			yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)

	def test_401_refreshes_once(self):
		self.connect_settings()
		frappe.cache().set_value(client.ACCESS_KEY, "cu-het-han")
		g = self.google
		g.add("GET", client.API, Resp(401, {"error": {"code": 401, "message": "expired"}}))
		g.token("moi")
		g.add("GET", client.API, Resp(200, {"items": [{"id": "UCtd39", "snippet": {"title": "K"}}]}))
		self.assertEqual(client.my_channel()["id"], "UCtd39")
		self.assertEqual(g.calls[-1]["headers"]["Authorization"], "Bearer moi")

	def test_timeout_is_ambiguous_then_reconcile_finds_finished_session(self):
		target, payload, data = self.ready()
		g = self.google.token()
		g.add("POST", client.UPLOAD_URL, Resp(200, {}, {"Location": SESSION_URI}))
		with mock.patch.object(client, "CHUNK", 1024 * 1024), mock.patch.object(client, "CHUNK_RETRIES", 0):
			g.add("PUT", SESSION_URI, client.requests.Timeout("chậm"))
			with self.assertRaises(ProviderError) as ctx:
				yt.YouTubeAdapter().publish(payload, sleep=lambda s: None)
		self.assertTrue(ctx.exception.ambiguous)
		g.add("PUT", SESSION_URI, Resp(200, {"id": "vidDaXong"}))
		found = yt.YouTubeAdapter().reconcile(payload)
		self.assertEqual(found.external_post_id, "vidDaXong")

	def test_reconcile_by_marker_in_description(self):
		target, payload, _data = self.ready()
		g = self.google.token()
		g.add(
			"GET",
			f"{client.API}/playlistItems",
			Resp(
				200,
				{
					"items": [
						{"snippet": {"description": "khác"}, "contentDetails": {"videoId": "v1"}},
						{
							"snippet": {"description": f"...\n{payload.tracking_url}"},
							"contentDetails": {"videoId": "v2"},
						},
					]
				},
			),
		)
		self.assertEqual(yt.YouTubeAdapter().reconcile(payload).external_post_id, "v2")
		frappe.db.set_value(TARGET, target, "yt_append_link", 0)
		self.assertIsNone(yt.YouTubeAdapter().reconcile(payload), "không có link trong mô tả thì không đoán")

	def test_publish_target_end_to_end(self):
		target, _payload, data = self.ready()
		mock.patch("omni_crm.marketing.settings.dry_run", return_value=False).start()
		frappe.db.set_value(TARGET, target, "status", rules.T_PROCESSING)
		frappe.db.commit()
		g = self.google.token()
		g.add("POST", client.UPLOAD_URL, Resp(200, {}, {"Location": SESSION_URI}))
		with mock.patch.object(client, "CHUNK", 1024 * 1024):
			g.add("PUT", SESSION_URI, Resp(200, {"id": "vidE2E"}))
			self.assertEqual(run.publish_target(target), rules.T_SUCCESS)
		row = frappe.db.get_value(TARGET, target, ["external_post_id", "permalink"], as_dict=True)
		self.assertEqual(row.external_post_id, "vidE2E")
		self.assertEqual(row.permalink, "https://www.youtube.com/watch?v=vidE2E")

	def test_insights(self):
		self.connect_settings()
		self.google.token().add(
			"GET",
			f"{client.API}/videos",
			Resp(
				200, {"items": [{"statistics": {"viewCount": "120", "likeCount": "7", "commentCount": "2"}}]}
			),
		)
		self.assertEqual(
			yt.YouTubeAdapter().fetch_insights(None, "vid"), {"video_views": 120, "likes": 7, "comments": 2}
		)
		_item, target = self.yt_item(video=self.file(".mp4"))
		frappe.db.set_value(
			TARGET,
			target,
			{"status": rules.T_SUCCESS, "published_at": now_datetime(), "external_post_id": "vid"},
		)
		self.assertIn(target, [r["name"] for r in insights.due_targets()])


# ---------------------------------------------------------------- kết nối kênh


class TestYouTubeConnect(YouTubeCase):
	def app_only(self):
		doc = frappe.get_single(SETTINGS)
		doc.client_id = CLIENT_ID
		doc.client_secret = "td39-secret-khong-that"
		doc.flags.ignore_permissions = True
		doc.save()
		frappe.db.commit()

	def start(self) -> tuple[str, dict]:
		from urllib.parse import parse_qs, urlsplit

		url = connect.start_url()
		q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
		return q["state"], q

	def test_start_url_has_pkce_offline_and_scopes(self):
		self.app_only()
		state, q = self.start()
		self.assertEqual(q["code_challenge_method"], "S256")
		self.assertEqual(q["access_type"], "offline")
		self.assertIn(client.SCOPE_UPLOAD, q["scope"])
		self.assertTrue(q["redirect_uri"].endswith(connect.CALLBACK))
		self.assertEqual(
			frappe.cache().get_value(connect._state_key(state), expires=True)["user"], "Administrator"
		)

	def test_complete_saves_channel_and_token(self):
		self.app_only()
		state, _q = self.start()
		g = self.google
		g.add(
			"POST",
			client.TOKEN_URL,
			Resp(
				200,
				{
					"access_token": "acc",
					"expires_in": 3599,
					"refresh_token": REFRESH,
					"scope": f"{client.SCOPE_UPLOAD} {client.SCOPE_READ}",
				},
			),
		)
		g.add(
			"GET",
			f"{client.API}/channels",
			Resp(
				200,
				{
					"items": [
						{
							"id": "UCmiyano",
							"snippet": {"title": "Miyano Việt Nam"},
							"contentDetails": {"relatedPlaylists": {"uploads": "UUmiyano"}},
						}
					]
				},
			),
		)
		out = connect.complete("ma-uy-quyen", state)
		self.assertEqual(out["channel_id"], "UCmiyano")
		doc = frappe.get_single(SETTINGS)
		self.assertEqual(doc.get_password("refresh_token"), REFRESH)
		self.assertEqual((doc.channel_title, doc.uploads_playlist_id), ("Miyano Việt Nam", "UUmiyano"))
		exchange = g.calls[0]
		self.assertEqual(exchange["data"]["grant_type"], "authorization_code")
		self.assertTrue(exchange["data"]["code_verifier"])
		self.assertIsNone(
			frappe.cache().get_value(connect._state_key(state), expires=True), "state dùng một lần"
		)
		with self.assertRaises(frappe.ValidationError):
			connect.complete("ma-uy-quyen", state)

	def test_complete_refuses_missing_upload_scope(self):
		self.app_only()
		state, _q = self.start()
		self.google.add(
			"POST",
			client.TOKEN_URL,
			Resp(200, {"access_token": "acc", "refresh_token": "r" * 30, "scope": client.SCOPE_READ}),
		)
		self.google.add("POST", client.REVOKE_URL, Resp(200, {}))
		with self.assertRaisesRegex(frappe.ValidationError, "Chưa tick quyền tải video"):
			connect.complete("ma", state)
		self.assertEqual(self.google.count("POST", client.REVOKE_URL), 1, "thu hồi quyền thiếu")
		self.assertFalse(frappe.get_single(SETTINGS).get("refresh_token"))

	def test_complete_refuses_account_without_channel(self):
		self.app_only()
		state, _q = self.start()
		g = self.google
		g.add(
			"POST",
			client.TOKEN_URL,
			Resp(200, {"access_token": "acc", "refresh_token": "r" * 30, "scope": " ".join(client.SCOPES)}),
		)
		g.add("GET", f"{client.API}/channels", Resp(200, {"items": []}))
		g.add("POST", client.REVOKE_URL, Resp(200, {}))
		with self.assertRaisesRegex(frappe.ValidationError, "chưa có kênh"):
			connect.complete("ma", state)
		doc = frappe.get_single(SETTINGS)
		self.assertFalse(doc.get("refresh_token"))
		self.assertFalse(doc.channel_id)

	def test_state_of_other_user_is_refused(self):
		self.app_only()
		state, _q = self.start()
		frappe.cache().set_value(connect._state_key(state), {"user": "khac@x.vn", "verifier": "v"})
		with self.assertRaisesRegex(frappe.ValidationError, "không hợp lệ"):
			connect.complete("ma", state)

	def test_only_admin(self):
		user = "td39-marketing@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "TD39"}).insert(
				ignore_permissions=True
			)
		self.addCleanup(lambda: frappe.delete_doc("User", user, force=True, ignore_permissions=True))
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				connect.start_url()
			with self.assertRaises(frappe.PermissionError):
				connect.check()
		finally:
			frappe.set_user("Administrator")

	def test_check_and_disconnect(self):
		self.connect_settings()
		g = self.google.token()
		g.add(
			"GET",
			f"{client.API}/channels",
			Resp(200, {"items": [{"id": "UCtd39", "snippet": {"title": "K"}}]}),
		)
		self.assertEqual(connect.check()["status"], channels.CONNECTED)
		from omni_crm.marketing import api

		g.add(
			"GET",
			f"{client.API}/channels",
			Resp(200, {"items": [{"id": "UCkhac", "snippet": {"title": "Khác"}}]}),
		)
		self.assertEqual(api.check_channel(connect.ACCOUNT)["status"], channels.RECONNECT)
		g.add("POST", client.REVOKE_URL, Resp(200, {}))
		self.assertTrue(connect.disconnect()["revoked"])
		doc = frappe.get_single(SETTINGS)
		self.assertFalse(doc.get("refresh_token"))
		self.assertFalse(doc.channel_id)
		self.assertEqual(connect.check()["status"], channels.NOT_CONNECTED)

	def published_with_stats(self) -> str:
		_item, target = self.yt_item(video=self.file(".mp4"))
		frappe.db.set_value(
			TARGET,
			target,
			{
				"status": rules.T_SUCCESS,
				"external_post_id": "vidStats",
				"permalink": "https://www.youtube.com/watch?v=vidStats",
				"video_views": 120,
				"likes": 7,
				"comments": 2,
				"insights_fields": "video_views,likes,comments",
				"insights_synced_at": now_datetime(),
			},
		)
		frappe.db.commit()
		return target

	def assert_stats_removed(self, target: str):
		row = frappe.db.get_value(
			TARGET,
			target,
			["video_views", "likes", "comments", "insights_fields", "insights_synced_at", "external_post_id"],
			as_dict=True,
		)
		self.assertEqual((row.video_views, row.likes, row.comments), (0, 0, 0))
		self.assertFalse(row.insights_fields)
		self.assertIsNone(row.insights_synced_at)
		self.assertEqual(row.external_post_id, "vidStats", "giữ mã video: kết quả thao tác đăng của CRM")

	def test_disconnect_removes_youtube_stats(self):
		# Chính sách YouTube III.D.2.c: thu hồi trong CRM -> thu hồi token ngay, xóa dữ liệu lấy từ API
		target = self.published_with_stats()
		self.connect_settings()
		self.google.add("POST", client.REVOKE_URL, Resp(200, {}))
		result = connect.disconnect()
		self.assertTrue(result["revoked"])
		self.assertEqual(result["stats_removed"], 1)
		self.assert_stats_removed(target)

	def test_daily_check_keeps_data_while_authorized(self):
		self.assertEqual(connect.verify_authorization(), "skip", "chưa kết nối: không gọi Google")
		self.assertEqual(self.google.count("POST", client.TOKEN_URL), 0)
		target = self.published_with_stats()
		self.connect_settings()
		self.google.token("td39-fresh")
		self.assertEqual(connect.verify_authorization(), "ok")
		self.assertEqual(frappe.db.get_value(TARGET, target, "video_views"), 120)
		self.google.add("POST", client.TOKEN_URL, Resp(401, {"error": "invalid_client"}))
		self.assertEqual(
			connect.verify_authorization(), "error", "Client secret sai: không xóa gì, mai kiểm lại"
		)
		self.assertTrue(frappe.get_single(SETTINGS).channel_id)
		self.assertEqual(frappe.db.get_value(TARGET, target, "video_views"), 120)

	def test_daily_check_removes_data_when_google_says_revoked(self):
		# Thu hồi ở trang Google: CRM chỉ biết khi xin mã mới -> job hằng ngày xóa token, kênh, số liệu
		target = self.published_with_stats()
		self.connect_settings()
		self.google.add("POST", client.TOKEN_URL, Resp(400, {"error": "invalid_grant"}))
		self.assertEqual(connect.verify_authorization(), "revoked")
		doc = frappe.get_single(SETTINGS)
		self.assertFalse(doc.get("refresh_token"))
		self.assertFalse(doc.channel_id)
		self.assert_stats_removed(target)
		row = next(r for r in channels.accounts() if r["platform"] == rules.YOUTUBE)
		self.assertEqual(row["status"], channels.NOT_CONNECTED)
		self.assertIn("thu hồi", row["last_check"]["message"])
		hooks = frappe.get_hooks("scheduler_events")["cron"]["41 3 * * *"]
		self.assertIn("omni_crm.marketing.youtube.connect.verify_authorization", hooks)
