"""Gọi Google OAuth và YouTube Data API v3 cho Marketing Hub (ADR 0039).

- Mã truy cập lấy từ refresh token lưu ở Omni YouTube Settings (ô Password), giữ trong cache tới gần lúc hết hạn.
  Google trả 401 thì làm mới một lần rồi gọi lại.
- Tải video theo giao thức resumable: mở phiên (`Location`), gửi từng khúc 8 MiB (bội số 256 KiB), YouTube trả 308 kèm
  `Range` khi còn thiếu, 200/201 kèm tài nguyên video khi xong. Đứt giữa chừng thì hỏi phiên đã nhận tới đâu rồi gửi
  tiếp (`bytes */<tổng>`).
- Mọi lỗi thành `YouTubeError` có `kind` (validation / provider / terminal) để bộ đăng biết thử lại hay dừng. Thông
  điệp tiếng Việt, không chứa token.
"""

from __future__ import annotations

import time
from typing import Any

import frappe
import requests
from frappe import _

SETTINGS = "Omni YouTube Settings"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPE_UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
SCOPE_READ = "https://www.googleapis.com/auth/youtube.readonly"
SCOPES = (SCOPE_UPLOAD, SCOPE_READ)
TIMEOUT = 30
CHUNK_TIMEOUT = 180
CHUNK = 8 * 1024 * 1024  # phải là bội số của 256 KiB (giao thức resumable)
CHUNK_RETRIES = 3
ACCESS_KEY = "omni:yt:access_token"

VALIDATION, PROVIDER, TERMINAL = "validation", "provider", "terminal"

# lý do lỗi của YouTube (errors[].reason) -> loại lỗi
TERMINAL_REASONS = {
	"authError",
	"unauthorized",
	"forbidden",
	"insufficientPermissions",
	"youtubeSignupRequired",
	"channelNotFound",
	"channelClosed",
	"channelSuspended",
	"accountDelegationForbidden",
	"accessNotConfigured",
}
VALIDATION_REASONS = {
	"invalidTitle",
	"invalidDescription",
	"invalidTags",
	"invalidCategoryId",
	"invalidVideoMetadata",
	"invalidFilename",
	"mediaBodyRequired",
	"defaultLanguageNotSet",
	"invalidDefaultBroadcastPrivacySetting",
}
PROVIDER_REASONS = {
	"quotaExceeded",
	"uploadLimitExceeded",
	"rateLimitExceeded",
	"userRateLimitExceeded",
	"backendError",
}
REASON_VI = {
	"quotaExceeded": "Hết hạn mức YouTube API trong ngày (đặt lại lúc 0 giờ giờ Thái Bình Dương, khoảng 14-15 giờ Việt Nam)",
	"uploadLimitExceeded": "Kênh đã chạm giới hạn số video được tải lên trong ngày",
	"rateLimitExceeded": "Gọi YouTube quá nhanh, thử lại sau",
	"userRateLimitExceeded": "Gọi YouTube quá nhanh, thử lại sau",
	"insufficientPermissions": "Thiếu quyền tải video lên: bấm Kết nối kênh YouTube lại và tick đủ quyền",
	"forbidden": "YouTube từ chối thao tác này với kênh đã kết nối",
	"youtubeSignupRequired": "Tài khoản Google đã kết nối chưa có kênh YouTube",
	"channelNotFound": "Không tìm thấy kênh YouTube đã kết nối",
	"accessNotConfigured": "Dự án Google Cloud chưa bật YouTube Data API v3",
	"invalidTitle": "Tiêu đề không hợp lệ (tối đa 100 ký tự, không có dấu < >)",
	"invalidDescription": "Mô tả không hợp lệ (tối đa 5000 byte, không có dấu < >)",
	"invalidTags": "Thẻ (tag) không hợp lệ (tổng tối đa 500 ký tự)",
	"invalidCategoryId": "Mã danh mục video không dùng được ở kênh này (Omni YouTube Settings)",
}


class YouTubeError(Exception):
	def __init__(
		self,
		message: str,
		*,
		kind: str = PROVIDER,
		http_status: int | None = None,
		reason: str = "",
		ambiguous: bool = False,
	):
		super().__init__(message)
		self.message = message
		self.kind = kind
		self.http_status = http_status
		self.reason = reason
		self.ambiguous = ambiguous  # hết giờ chờ: không rõ YouTube đã nhận chưa


class SessionExpired(YouTubeError):
	"""Phiên tải lên không còn (404/410): phải mở phiên mới."""


def _settings():
	return frappe.get_single(SETTINGS)


def _clean(text: Any, limit: int = 300) -> str:
	return " ".join(str(text or "").split())[:limit]


def classify(resp: requests.Response, step: str) -> YouTubeError:
	"""Lỗi HTTP của YouTube -> YouTubeError (đọc `error.errors[0].reason`)."""
	status = resp.status_code
	reason, detail = "", ""
	try:
		body = resp.json()
	except ValueError:
		body = None
	if isinstance(body, dict) and isinstance(body.get("error"), dict):
		err = body["error"]
		detail = _clean(err.get("message"))
		errors = err.get("errors") or []
		if errors and isinstance(errors[0], dict):
			reason = str(errors[0].get("reason") or "")
		elif isinstance(err.get("status"), str):
			reason = err["status"]
	if reason in VALIDATION_REASONS or (status == 400 and reason not in TERMINAL_REASONS):
		kind = VALIDATION
	elif reason in TERMINAL_REASONS or status == 401 or (status == 403 and reason not in PROVIDER_REASONS):
		kind = TERMINAL
	else:
		kind = PROVIDER  # 5xx, 429, hết hạn mức, giới hạn tải lên
	head = _(REASON_VI[reason]) if reason in REASON_VI else _("YouTube báo lỗi {0}").format(status)
	message = _("{0} ({1}): {2}").format(head, step, detail) if detail else _("{0} ({1})").format(head, step)
	return YouTubeError(message, kind=kind, http_status=status, reason=reason)


# ---------------------------------------------------------------- OAuth


def _token_request(data: dict) -> dict:
	try:
		resp = requests.post(TOKEN_URL, data=data, timeout=TIMEOUT)
	except requests.RequestException as e:
		raise YouTubeError(_("Không gọi được máy chủ Google ({0})").format(type(e).__name__)) from None
	try:
		body = resp.json()
	except ValueError:
		body = {}
	if resp.status_code == 200 and body.get("access_token"):
		return body
	code = str(body.get("error") or "")
	if code == "invalid_grant":
		raise YouTubeError(
			_(
				"Kết nối YouTube đã hết hiệu lực (quyền bị thu hồi, đổi mật khẩu, 6 tháng không dùng, hoặc ứng dụng "
				"OAuth còn ở trạng thái Testing nên Google hủy mã sau 7 ngày): bấm Kết nối kênh YouTube lại"
			),
			kind=TERMINAL,
			http_status=resp.status_code,
			reason=code,
		)
	if code in ("invalid_client", "unauthorized_client"):
		raise YouTubeError(
			_("Client ID hoặc Client secret ở Omni YouTube Settings không đúng"),
			kind=TERMINAL,
			http_status=resp.status_code,
			reason=code,
		)
	kind = PROVIDER if resp.status_code >= 500 else TERMINAL
	raise YouTubeError(
		_("Google từ chối cấp mã truy cập: {0}").format(
			_clean(body.get("error_description") or code or resp.status_code)
		),
		kind=kind,
		http_status=resp.status_code,
		reason=code,
	)


def exchange_code(code: str, verifier: str, client_id: str, client_secret: str, redirect_uri: str) -> dict:
	"""Đổi mã ủy quyền lấy access_token, refresh_token, scope (PKCE S256)."""
	return _token_request(
		{
			"grant_type": "authorization_code",
			"code": code,
			"code_verifier": verifier,
			"client_id": client_id,
			"client_secret": client_secret,
			"redirect_uri": redirect_uri,
		}
	)


def remember_access_token(token: str, expires_in: Any) -> None:
	try:
		ttl = int(expires_in or 3600)
	except (TypeError, ValueError):
		ttl = 3600
	frappe.cache().set_value(ACCESS_KEY, token, expires_in_sec=max(60, ttl - 120))


def forget_access_token() -> None:
	frappe.cache().delete_value(ACCESS_KEY)


def access_token(force: bool = False) -> str:
	"""Mã truy cập còn hạn; hết thì làm mới bằng refresh token. Chưa kết nối -> lỗi terminal."""
	if not force:
		token = frappe.cache().get_value(ACCESS_KEY, expires=True)  # không giữ "chưa có" trong frappe.local
		if token:
			return token
	doc = _settings()
	refresh = doc.get_password("refresh_token", raise_exception=False) if doc.get("refresh_token") else ""
	secret = doc.get_password("client_secret", raise_exception=False) if doc.get("client_secret") else ""
	if not (doc.client_id and secret and refresh):
		raise YouTubeError(_("Chưa kết nối kênh YouTube (Omni YouTube Settings)"), kind=TERMINAL)
	body = _token_request(
		{
			"grant_type": "refresh_token",
			"refresh_token": refresh,
			"client_id": doc.client_id,
			"client_secret": secret,
		}
	)
	remember_access_token(body["access_token"], body.get("expires_in"))
	return body["access_token"]


def revoke(token: str) -> bool:
	"""Thu hồi quyền ở Google (refresh token thu hồi kéo theo mọi access token). Lỗi mạng -> False."""
	if not token:
		return False
	try:
		resp = requests.post(REVOKE_URL, params={"token": token}, timeout=TIMEOUT)
	except requests.RequestException:
		return False
	return resp.status_code == 200


# ---------------------------------------------------------------- gọi API


def request(
	method: str,
	url: str,
	*,
	params: dict | None = None,
	json: Any = None,
	data: bytes | None = None,
	headers: dict | None = None,
	timeout: int = TIMEOUT,
	step: str = "",
) -> requests.Response:
	"""Một lần gọi có mã truy cập; 401 -> làm mới mã, gọi lại một lần. Không tự ném lỗi HTTP (xem `ok`)."""
	for attempt in (1, 2):
		token = access_token(force=attempt == 2)
		try:
			resp = requests.request(
				method,
				url,
				params=params,
				json=json,
				data=data,
				headers={**(headers or {}), "Authorization": f"Bearer {token}"},
				timeout=timeout,
			)
		except requests.Timeout:
			raise YouTubeError(
				_("Hết giờ chờ YouTube ({0})").format(step or method), ambiguous=True
			) from None
		except requests.RequestException as e:
			raise YouTubeError(
				_("Không gọi được YouTube ({0}: {1})").format(step or method, type(e).__name__)
			) from None
		if resp.status_code != 401 or attempt == 2:
			return resp
		forget_access_token()
	return resp


def ok(resp: requests.Response, step: str) -> dict:
	if resp.status_code >= 400:
		raise classify(resp, step)
	try:
		body = resp.json()
	except ValueError:
		raise YouTubeError(_("YouTube trả dữ liệu không đọc được ({0})").format(step)) from None
	return body if isinstance(body, dict) else {}


def my_channel() -> dict | None:
	"""Kênh của tài khoản đã kết nối: {id, title, uploads}; None nếu tài khoản chưa có kênh."""
	body = ok(
		request(
			"GET",
			f"{API}/channels",
			params={"part": "snippet,contentDetails", "mine": "true"},
			step="đọc kênh",
		),
		"đọc kênh",
	)
	items = body.get("items") or []
	if not items:
		return None
	ch = items[0]
	return {
		"id": str(ch.get("id") or ""),
		"title": str((ch.get("snippet") or {}).get("title") or ""),
		"uploads": str(((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads") or ""),
	}


def video_stats(video_id: str) -> dict | None:
	"""statistics + status của một video (1 đơn vị hạn mức); None nếu không thấy (đã xóa / riêng tư người khác)."""
	body = ok(
		request(
			"GET", f"{API}/videos", params={"part": "statistics,status", "id": video_id}, step="đọc số liệu"
		),
		"đọc số liệu",
	)
	items = body.get("items") or []
	return items[0] if items else None


def recent_uploads(playlist_id: str, limit: int = 10) -> list[dict]:
	"""Video tải lên gần nhất của kênh: [{id, description, published_at}] (để đối chiếu sau khi hết giờ chờ)."""
	if not playlist_id:
		return []
	body = ok(
		request(
			"GET",
			f"{API}/playlistItems",
			params={"part": "snippet,contentDetails", "playlistId": playlist_id, "maxResults": limit},
			step="đọc video đã tải",
		),
		"đọc video đã tải",
	)
	out = []
	for it in body.get("items") or []:
		snippet = it.get("snippet") or {}
		details = it.get("contentDetails") or {}
		out.append(
			{
				"id": str(details.get("videoId") or (snippet.get("resourceId") or {}).get("videoId") or ""),
				"description": str(snippet.get("description") or ""),
				"published_at": str(snippet.get("publishedAt") or details.get("videoPublishedAt") or ""),
			}
		)
	return out


# ---------------------------------------------------------------- tải video (resumable)


def start_upload(metadata: dict, size: int, mime: str, notify: bool) -> str:
	"""Mở phiên tải lên; trả URI phiên."""
	resp = request(
		"POST",
		UPLOAD_URL,
		params={
			"uploadType": "resumable",
			"part": "snippet,status",
			"notifySubscribers": "true" if notify else "false",
		},
		json=metadata,
		headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": mime},
		step="mở phiên tải lên",
	)
	if resp.status_code >= 400:
		raise classify(resp, "mở phiên tải lên")
	uri = resp.headers.get("Location") or ""
	if not uri.startswith("https://"):
		raise YouTubeError(_("YouTube không trả địa chỉ phiên tải lên"), http_status=resp.status_code)
	return uri


def _received(resp: requests.Response) -> int:
	"""Số byte YouTube đã nhận theo header `Range: bytes=0-N` của 308 (không có header: chưa nhận byte nào)."""
	rng = resp.headers.get("Range") or ""
	try:
		return int(rng.rsplit("-", 1)[1]) + 1 if "-" in rng else 0
	except ValueError:
		return 0


def upload_status(uri: str, size: int) -> tuple[int, dict | None]:
	"""(số byte đã nhận, tài nguyên video nếu đã xong). Phiên mất -> SessionExpired."""
	resp = request(
		"PUT", uri, data=b"", headers={"Content-Range": f"bytes */{size}"}, step="hỏi phiên tải lên"
	)
	if resp.status_code in (200, 201):
		return size, ok(resp, "hỏi phiên tải lên")
	if resp.status_code == 308:
		return _received(resp), None
	if resp.status_code in (404, 410):
		raise SessionExpired(_("Phiên tải lên YouTube đã hết hạn"), http_status=resp.status_code)
	raise classify(resp, "hỏi phiên tải lên")


def send(uri: str, data: bytes, offset: int, mime: str, *, sleep=time.sleep) -> dict:
	"""Gửi phần còn lại của tệp từ `offset`; trả tài nguyên video. Lỗi tạm: hỏi phiên rồi gửi tiếp (tối đa 3 lần liền)."""
	size = len(data)
	view = memoryview(data)
	errors = 0
	while True:
		end = min(offset + CHUNK, size) - 1
		try:
			resp = request(
				"PUT",
				uri,
				data=bytes(view[offset : end + 1]),
				headers={"Content-Type": mime, "Content-Range": f"bytes {offset}-{end}/{size}"},
				timeout=CHUNK_TIMEOUT,
				step="tải video",
			)
		except YouTubeError as e:
			if e.kind != PROVIDER or errors >= CHUNK_RETRIES:
				raise
			resp = None
		if resp is not None and resp.status_code in (200, 201):
			return ok(resp, "tải video")
		if resp is not None and resp.status_code == 308:
			got = _received(resp)
			if got <= offset:  # không tiến: coi như lỗi tạm
				errors += 1
				if errors > CHUNK_RETRIES:
					raise YouTubeError(_("YouTube không nhận thêm dữ liệu video"), http_status=308)
			else:
				errors = 0
			offset = got
			continue
		if resp is not None and resp.status_code < 500 and resp.status_code != 429:
			raise classify(resp, "tải video")
		errors += 1
		if errors > CHUNK_RETRIES:
			if resp is not None:
				raise classify(resp, "tải video")
			raise YouTubeError(_("Đứt kết nối khi tải video lên YouTube"), ambiguous=True)
		sleep(2**errors)
		offset, video = upload_status(uri, size)
		if video:
			return video
