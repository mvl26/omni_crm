"""Kết nối kênh YouTube cho Marketing Hub (ADR 0039): OAuth phía máy chủ, kiểm tra, ngắt kết nối.

- Nút "Kết nối kênh YouTube" trên Omni YouTube Settings -> `start_url` (state một lần dùng + PKCE S256, sống 10 phút)
  -> hộp thoại Google (chọn tài khoản / kênh, tick quyền) -> `complete` đổi mã lấy refresh token, đọc kênh, lưu.
- Chỉ Omni Admin / System Manager. Chế độ sandbox thì không gọi Google.
- Không trả token ra giao diện, chỉ 4 ký tự cuối.
- Dữ liệu lấy từ YouTube (Chính sách cho nhà phát triển YouTube III.D.2.c, III.E.4): "Ngắt kết nối" thu hồi token ngay
  và xóa số liệu video đã lưu; job hằng ngày `verify_authorization` kiểm quyền còn hiệu lực (giữ số liệu thì 30 ngày
  phải kiểm lại một lần), Google báo `invalid_grant` (thu hồi ở trang Google, hết hạn) thì xóa token, kênh và số liệu.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.utils import get_url, now_datetime

from omni_crm.marketing import roles, rules
from omni_crm.marketing.youtube import client
from omni_crm.marketing.youtube.client import YouTubeError

ACCOUNT = "youtube"  # tên dòng YouTube ở Thiết lập > Mạng xã hội (không phải Omni Channel)
STATE_TTL = 600
CALLBACK = "/api/method/omni_crm.api.youtube_connect.callback"
FORM_URL = "/app/omni-youtube-settings"
UNCHECKED = "Chưa kiểm được"
TARGET = "Omni Content Target"
# Số liệu video lấy từ YouTube API bằng quyền của kênh (Authorized Data): xóa khi quyền bị thu hồi
STATS = {"video_views": 0, "likes": 0, "comments": 0, "insights_fields": "", "insights_synced_at": None}


def redirect_uri() -> str:
	return get_url(CALLBACK)


def form_url(params: dict | None = None) -> str:
	return FORM_URL + (f"?{urlencode(params)}" if params else "")


def require_admin() -> None:
	if not roles.is_settings_admin():
		frappe.throw(_("Chỉ Omni Admin được kết nối kênh YouTube"), frappe.PermissionError)


def _sandbox() -> bool:
	from omni_crm import flags

	return bool(flags.sandbox())


def _state_key(state: str) -> str:
	return f"omni:yt:oauth:{state}"


def _pop(key: str) -> Any:
	cache = frappe.cache()
	value = cache.get_value(key, expires=True)
	cache.delete_value(key)
	return value


def _app(doc) -> tuple[str, str]:
	secret = doc.get_password("client_secret", raise_exception=False) if doc.get("client_secret") else ""
	if not (doc.client_id and secret):
		frappe.throw(_("Điền Client ID và Client secret ở Omni YouTube Settings rồi Lưu"))
	return doc.client_id, secret


def start_url() -> str:
	"""URL hộp thoại đăng nhập Google (quyền tải video lên + đọc kênh)."""
	require_admin()
	if _sandbox():
		frappe.throw(_("Chế độ sandbox đang bật: không kết nối nền tảng thật"))
	client_id, _secret = _app(frappe.get_single(client.SETTINGS))
	state = secrets.token_urlsafe(24)
	verifier = secrets.token_urlsafe(64)
	challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
	frappe.cache().set_value(
		_state_key(state), {"user": frappe.session.user, "verifier": verifier}, expires_in_sec=STATE_TTL
	)
	query = urlencode(
		{
			"client_id": client_id,
			"redirect_uri": redirect_uri(),
			"response_type": "code",
			"scope": " ".join(client.SCOPES),
			"access_type": "offline",
			"prompt": "consent",  # luôn trả refresh token, kể cả khi đã từng cấp quyền
			"include_granted_scopes": "false",
			"state": state,
			"code_challenge": challenge,
			"code_challenge_method": "S256",
		}
	)
	return f"{client.AUTH_URL}?{query}"


def cancel(state: str | None) -> bool:
	"""Người dùng bấm Hủy / Google báo lỗi: bỏ state. Trả False nếu state lạ."""
	require_admin()
	info = _pop(_state_key(state)) if state else None
	return bool(info and info.get("user") == frappe.session.user)


def _clear(doc) -> None:
	for field in ("channel_id", "channel_title", "uploads_playlist_id", "granted_scopes", "connected_by"):
		doc.set(field, None)
	doc.connected_at = None
	doc.refresh_token = ""


def complete(code: str, state: str) -> dict[str, str]:
	"""Đổi mã lấy token, kiểm quyền đã tick, đọc kênh rồi lưu. Ném frappe.ValidationError với câu dễ hiểu."""
	require_admin()
	info = _pop(_state_key(state)) if state else None
	if not info or info.get("user") != frappe.session.user:
		frappe.throw(
			_("Phiên kết nối YouTube không hợp lệ hoặc đã quá 10 phút: bấm Kết nối kênh YouTube lại")
		)
	doc = frappe.get_single(client.SETTINGS)
	client_id, secret = _app(doc)
	try:
		body = client.exchange_code(code, info["verifier"], client_id, secret, redirect_uri())
	except YouTubeError as e:
		frappe.throw(e.message)
	scopes = set(str(body.get("scope") or "").split())
	if client.SCOPE_UPLOAD not in scopes:
		client.revoke(body.get("refresh_token") or body.get("access_token") or "")
		frappe.throw(
			_(
				"Chưa tick quyền tải video lên YouTube trong hộp thoại của Google. Bấm Kết nối kênh YouTube lại và "
				"tick đủ các quyền"
			)
		)
	refresh = body.get("refresh_token") or ""
	if not refresh:
		frappe.throw(
			_(
				"Google không trả mã làm mới. Gỡ quyền cũ của ứng dụng ở https://myaccount.google.com/permissions "
				"rồi kết nối lại"
			)
		)
	doc.refresh_token = refresh
	doc.granted_scopes = " ".join(sorted(scopes))
	doc.connected_by = frappe.session.user
	doc.connected_at = now_datetime()
	doc.flags.ignore_permissions = True
	doc.save()
	frappe.db.commit()
	client.remember_access_token(body["access_token"], body.get("expires_in"))
	try:
		channel = client.my_channel()
	except YouTubeError as e:
		channel, error = None, e.message
	else:
		error = _("Tài khoản Google vừa chọn chưa có kênh YouTube") if not channel else ""
	if not channel:
		client.revoke(refresh)
		client.forget_access_token()
		_clear(doc)
		doc.save()
		frappe.db.commit()
		frappe.throw(error)
	doc.channel_id = channel["id"]
	doc.channel_title = channel["title"]
	doc.uploads_playlist_id = channel["uploads"]
	doc.save()
	from omni_crm.marketing import channels

	channels._save_check(
		ACCOUNT,
		{
			"status": channels.CONNECTED,
			"message": _("Đã kết nối kênh {0}").format(channel["title"]),
			"account_name": channel["title"],
			"platform": rules.YOUTUBE,
			"checked_at": str(now_datetime()),
		},
	)
	frappe.db.commit()
	return {"channel_id": channel["id"], "channel_title": channel["title"]}


def disconnect() -> dict[str, Any]:
	"""Thu hồi quyền ở Google (nếu gọi được) và xóa token, thông tin kênh khỏi CRM."""
	require_admin()
	doc = frappe.get_single(client.SETTINGS)
	refresh = doc.get_password("refresh_token", raise_exception=False) if doc.get("refresh_token") else ""
	revoked = client.revoke(refresh) if refresh and not _sandbox() else False
	removed = _forget_everything(doc)
	from omni_crm.marketing import channels

	channels._save_check(
		ACCOUNT,
		{
			"status": channels.NOT_CONNECTED,
			"message": _("Đã ngắt kết nối, đã xóa số liệu YouTube của {0} video").format(removed),
			"platform": rules.YOUTUBE,
			"checked_at": str(now_datetime()),
		},
	)
	frappe.db.commit()
	return {"revoked": revoked, "stats_removed": removed}


def forget_api_data() -> int:
	"""Xóa số liệu video YouTube đã lưu trên các dòng đăng (lượt xem, thích, bình luận); trả số dòng đã xóa.
	Giữ mã video và link bài: đó là kết quả thao tác đăng của chính CRM, cần cho đối chiếu Lead với bài."""
	names = frappe.get_all(
		TARGET, filters={"platform": rules.YOUTUBE, "insights_synced_at": ["is", "set"]}, pluck="name"
	)
	for name in names:
		frappe.db.set_value(TARGET, name, STATS, update_modified=False)
	frappe.cache().delete_keys("omni:yt:")  # access token, phiên tải lên dở
	return len(names)


def _forget_everything(doc) -> int:
	client.forget_access_token()
	_clear(doc)
	doc.flags.ignore_permissions = True
	doc.save()
	return forget_api_data()


def verify_authorization() -> str:
	"""Job hằng ngày (hooks, ADR 0039): còn kết nối thì xin mã truy cập mới để biết quyền còn hiệu lực.
	Google trả `invalid_grant` (thu hồi ở https://security.google.com/settings/security/permissions, đổi mật khẩu,
	6 tháng không dùng, ứng dụng OAuth ở Testing) thì xóa token, thông tin kênh và số liệu. Lỗi khác (mạng, Client
	secret sai) thì giữ nguyên, mai kiểm lại. Trả "skip" / "ok" / "revoked" / "error"."""
	doc = frappe.get_single(client.SETTINGS)
	if not _connected(doc) or _sandbox():
		return "skip"
	from omni_crm.marketing import channels

	try:
		client.access_token(force=True)
	except YouTubeError as e:
		if e.reason != "invalid_grant":
			return "error"
		title = doc.channel_title or ""
		removed = _forget_everything(doc)
		channels._save_check(
			ACCOUNT,
			{
				"status": channels.NOT_CONNECTED,
				"message": _(
					"Google báo quyền của kênh {0} đã bị thu hồi hoặc hết hạn: CRM đã xóa mã và số liệu của {1} video. "
					"Kết nối lại để đăng tiếp"
				).format(title, removed),
				"platform": rules.YOUTUBE,
				"checked_at": str(now_datetime()),
			},
		)
		frappe.db.commit()
		return "revoked"
	return "ok"


def _connected(doc) -> bool:
	return bool(doc.get("refresh_token") and doc.get("channel_id"))


def check() -> dict[str, Any]:
	"""Nút "Kiểm tra": đọc kênh bằng token đã lưu (chỉ gọi đọc), lưu và trả kết quả."""
	require_admin()
	from omni_crm.marketing import channels

	doc = frappe.get_single(client.SETTINGS)
	base = {"platform": rules.YOUTUBE, "channel_id": doc.channel_id or "", "checked_at": str(now_datetime())}
	if not _connected(doc):
		result = {**base, "status": channels.NOT_CONNECTED, "message": _("Chưa kết nối kênh YouTube")}
	elif _sandbox():
		result = {
			**base,
			"status": channels.CONNECTED,
			"message": _("Chế độ sandbox đang bật: không gọi YouTube để kiểm"),
		}
	else:
		try:
			channel = client.my_channel()
		except YouTubeError as e:
			status = channels.RECONNECT if e.kind == client.TERMINAL else UNCHECKED
			result = {**base, "status": status, "message": e.message}
		else:
			if not channel or channel["id"] != doc.channel_id:
				result = {
					**base,
					"status": channels.RECONNECT,
					"message": _("Token không còn trỏ đúng kênh {0}: kết nối lại").format(
						doc.channel_title or ""
					),
				}
			else:
				result = {
					**base,
					"status": channels.CONNECTED,
					"account_name": channel["title"],
					"message": _("Kết nối được kênh {0}; quyền: tải video lên, đọc kênh").format(
						channel["title"]
					),
				}
	channels._save_check(ACCOUNT, result)
	frappe.db.commit()
	return result


def account_row() -> dict[str, Any]:
	"""Dòng YouTube cho Thiết lập > Mạng xã hội (cùng dạng `channels.accounts`)."""
	from omni_crm.marketing import channels

	doc = frappe.get_single(client.SETTINGS)
	connected = _connected(doc)
	check_data = channels._checks().get(ACCOUNT) or {}
	status = check_data.get("status") if connected else None
	return {
		"name": ACCOUNT,
		"platform": rules.YOUTUBE,
		"account_name": doc.channel_title or "YouTube",
		"external_id": doc.channel_id or "",
		"enabled": connected,
		"description": channels.PLATFORM_DESC[rules.YOUTUBE],
		"status": status or (channels.CONNECTED if connected else channels.NOT_CONNECTED),
		"token_tail": "",
		"token_expires_at": "",
		"last_checked_at": check_data.get("checked_at"),
		"last_check": check_data,
	}
