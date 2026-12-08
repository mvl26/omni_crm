"""Nội dung bài marketing trên kho S3 (MinIO), database chỉ giữ chỉ mục (ADR 0036).

Khi bật `Omni Media Storage.content_on_s3`:

- lưu bài: phần chữ của `Omni Content Item` (`caption`, `quality_note`, `landing_page`, `media_items[].alt_text`) được
  ghi thành một object JSON `<thư mục><bài>/content/<giờ UTC>-<hash>.json`; database chỉ còn `content_key`,
  `content_hash` và các cột chỉ mục (tiêu đề, chiến dịch, trạng thái...). Mỗi lần nội dung đổi là một object mới,
  không ghi đè: lịch sử sửa nằm ở MinIO;
- mở bài (`load_from_db`): nội dung nạp lại từ MinIO vào document, nên mã dùng `frappe.get_doc` không phải đổi;
- MinIO lỗi lúc lưu thì từ chối lưu; lỗi lúc đọc thì ném `ContentUnavailable` (bộ đăng coi là lỗi tạm, thử lại).

Tắt công tắc: bài lưu lần tới ghi nội dung về database và bỏ `content_key`; bài chưa lưu lại vẫn đọc từ MinIO.
Tệp (ảnh, video, PDF) của bài do `s3_media` lo (ADR 0033), không nằm trong object nội dung.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint

from omni_crm.marketing import s3_media

ITEM = s3_media.ITEM
MEDIA = s3_media.MEDIA
SWITCH = "content_on_s3"
KEY_FIELD = "content_key"
HASH_FIELD = "content_hash"
SCHEMA = 1
FOLDER = "content"
CONTENT_TYPE = "application/json"
# Phần chữ rời database. `title` ở lại: danh sách, lịch, báo cáo hiển thị theo tiêu đề (ADR 0036).
CONTENT_FIELDS = ("caption", "quality_note", "landing_page")
CHILD_TABLE = "media_items"
CHILD_FIELD = "alt_text"
# Chỉ mục chép kèm vào object để hệ thống khác đọc object là hiểu bài nào; không gồm trạng thái (đổi không qua nội dung)
SNAPSHOT_FIELDS = ("title", "campaign", "pillar", "funnel_stage", "utm_content")
_LOCAL_CACHE = "omni_content_cache"


class ContentUnavailable(frappe.ValidationError):
	"""Không đọc được nội dung bài từ kho S3 (MinIO ngừng hoặc object mất)."""


# ---------------------------------------------------------------- công tắc


def enabled() -> bool:
	"""Công tắc `content_on_s3` đang bật và kho S3 đã có endpoint, bucket."""
	return bool(cint(s3_media._settings().get(SWITCH))) and s3_media.configured()


def is_content_key(key: str | None) -> bool:
	"""Khóa object là bản nội dung bài (`.../content/<...>.json`), không phải ảnh hay tệp."""
	return bool(key) and f"/{FOLDER}/" in str(key) and str(key).endswith(".json")


# ---------------------------------------------------------------- object


def payload(doc) -> dict[str, Any]:
	"""Nội dung của bài dạng dict (thuần): phần chữ, chú thích ảnh thêm, bản chụp chỉ mục."""
	out: dict[str, Any] = {"schema": SCHEMA, "item": doc.name}
	for field in SNAPSHOT_FIELDS + CONTENT_FIELDS:
		out[field] = doc.get(field) or ""
	out[CHILD_TABLE] = [
		{"idx": cint(row.idx), CHILD_FIELD: row.get(CHILD_FIELD) or ""} for row in doc.get(CHILD_TABLE) or []
	]
	return out


def content_hash(data: dict[str, Any]) -> str:
	"""SHA-256 của nội dung (JSON chuẩn hóa, khóa xếp thứ tự)."""
	raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
	return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _new_key(item: str, digest: str) -> str:
	stamp = frappe.utils.now_datetime().strftime("%Y%m%dT%H%M%S%f")
	return f"{s3_media._prefix()}{item}/{FOLDER}/{stamp}-{digest[:8]}.json"


def _cache() -> dict:
	"""Bộ nhớ trong một request / một job: object nội dung không đổi sau khi ghi nên đọc một lần là đủ."""
	if not hasattr(frappe.local, _LOCAL_CACHE):
		setattr(frappe.local, _LOCAL_CACHE, {})
	return getattr(frappe.local, _LOCAL_CACHE)


def forget() -> None:
	"""Bỏ bộ nhớ trong request (dùng trong test và sau khi kho đổi ngoài luồng)."""
	_cache().clear()


def store(doc) -> bool:
	"""Ghi nội dung của bài lên kho S3 nếu khác bản đang trỏ; đặt `content_key`, `content_hash` trên document.
	Trả True khi có ghi object mới. Ném S3Error."""
	data = payload(doc)
	digest = content_hash(data)
	if doc.get(KEY_FIELD) and doc.get(HASH_FIELD) == digest:
		return False
	key = _new_key(doc.name, digest)
	body = {**data, "saved_by": frappe.session.user, "saved_at": frappe.utils.now()}
	s3_media.put_object(key, json.dumps(body, ensure_ascii=False, indent=1).encode("utf-8"), CONTENT_TYPE)
	_cache()[key] = data
	doc.set(KEY_FIELD, key)
	doc.set(HASH_FIELD, digest)
	return True


def fetch(key: str, use_cache: bool = True) -> dict[str, Any]:
	"""Nội dung trong object `key`. Ném S3Error; object hỏng cũng là S3Error."""
	cache = _cache()
	if use_cache and key in cache:
		return cache[key]
	raw, _ctype = s3_media.get_object(key)
	try:
		data = json.loads(raw.decode("utf-8"))
		if not isinstance(data, dict):
			raise ValueError
	except (ValueError, UnicodeDecodeError):
		raise s3_media.S3Error(_("Kho S3: nội dung bài ở {0} không đọc được").format(key)) from None
	cache[key] = data
	return data


# ---------------------------------------------------------------- document


def apply(doc, data: dict[str, Any]) -> None:
	"""Đặt phần nội dung trong `data` lên document (không lưu)."""
	for field in CONTENT_FIELDS:
		doc.set(field, data.get(field) or None)
	notes = {cint(r.get("idx")): r.get(CHILD_FIELD) for r in data.get(CHILD_TABLE) or [] if isinstance(r, dict)}
	for row in doc.get(CHILD_TABLE) or []:
		row.set(CHILD_FIELD, notes.get(cint(row.idx)) or None)


def hydrate(doc) -> None:
	"""Nạp nội dung từ kho S3 vào document vừa đọc từ database. Ném ContentUnavailable."""
	key = doc.get(KEY_FIELD)
	if not key:
		return
	try:
		data = fetch(key)
	except s3_media.S3Error as e:
		frappe.throw(
			_("Chưa đọc được nội dung bài {0} từ kho MinIO ({1}). Thử lại sau.").format(doc.name, e),
			ContentUnavailable,
		)
	apply(doc, data)


def before_save(doc) -> None:
	"""Bật công tắc: ghi nội dung lên kho S3 trước khi database nhận bản ghi, lỗi thì từ chối lưu.
	Tắt: bỏ con trỏ để nội dung ghi về database."""
	if not enabled():
		doc.set(KEY_FIELD, None)
		doc.set(HASH_FIELD, None)
		return
	try:
		store(doc)
	except s3_media.S3Error as e:
		frappe.throw(_("Chưa lưu được nội dung bài lên kho MinIO ({0}). Bài chưa được lưu, thử lại sau.").format(e))


@contextmanager
def stripped(doc):
	"""Trong khối: phần chữ của bài đã ở kho S3 được bỏ trống trên document, để lệnh ghi database không mang theo."""
	if not doc.get(KEY_FIELD):
		yield
		return
	kept = {field: doc.get(field) for field in CONTENT_FIELDS}
	for field in CONTENT_FIELDS:
		doc.set(field, None)
	try:
		yield
	finally:
		for field, value in kept.items():
			doc.set(field, value)


@contextmanager
def stripped_child(row):
	"""Như `stripped`, cho một dòng ảnh thêm: bỏ trống chú thích khi bài cha đã ở kho S3."""
	parent = getattr(row, "parent_doc", None)
	if row.get("parenttype") != ITEM or parent is None or not parent.get(KEY_FIELD):
		yield
		return
	kept = row.get(CHILD_FIELD)
	row.set(CHILD_FIELD, None)
	try:
		yield
	finally:
		row.set(CHILD_FIELD, kept)


@contextmanager
def hidden(*docs):
	"""Trong khối: bỏ trống phần chữ (kể cả chú thích ảnh) trên các document, để lịch sử sửa (`tabVersion`) và thùng
	rác (`tabDeleted Document`) của Frappe không chép nội dung vào database."""
	kept = []
	for doc in docs:
		if doc is None:
			continue
		for field in CONTENT_FIELDS:
			kept.append((doc, field, doc.get(field)))
			doc.set(field, None)
		for row in doc.get(CHILD_TABLE) or []:
			kept.append((row, CHILD_FIELD, row.get(CHILD_FIELD)))
			row.set(CHILD_FIELD, None)
	try:
		yield
	finally:
		for target, field, value in kept:
			target.set(field, value)


# ---------------------------------------------------------------- chuyển dữ liệu cũ và quay lui


def _blank_columns(item: str, pointer: dict[str, Any]) -> None:
	frappe.db.set_value(ITEM, item, {**pointer, **dict.fromkeys(CONTENT_FIELDS)}, update_modified=False)
	frappe.db.set_value(
		MEDIA, {"parent": item, "parenttype": ITEM}, CHILD_FIELD, None, update_modified=False
	)


def pending_count() -> dict[str, int]:
	"""Số bài có nội dung còn trong database (`in_db`) và đã ở kho S3 (`on_s3`)."""
	on_s3 = frappe.db.count(ITEM, {KEY_FIELD: ["is", "set"]})
	return {"in_db": frappe.db.count(ITEM) - on_s3, "on_s3": on_s3}


def push_all(dry_run: int | bool = 1, limit: int = 0, item: str | None = None) -> dict[str, Any]:
	"""Chuyển nội dung các bài còn trong database lên kho S3 (mặc định chỉ đếm). Mỗi bài: ghi object, đọc lại so
	hash, rồi mới bỏ trống cột; commit từng bài. Không chạy validate nên bài đã duyệt vẫn chuyển được.
	Chạy tay: `bench --site <site> execute omni_crm.marketing.s3_content.push_all --kwargs "{'dry_run': 0}"`."""
	filters: dict[str, Any] = {KEY_FIELD: ["is", "not set"]}
	if item:
		filters["name"] = item
	names = frappe.get_all(ITEM, filters=filters, pluck="name", order_by="creation asc", limit=cint(limit) or None)
	out: dict[str, Any] = {"dry_run": bool(cint(dry_run)), "found": len(names), "moved": 0, "failed": []}
	if cint(dry_run):
		return out
	if not enabled():
		frappe.throw(_("Bật công tắc lưu nội dung bài trên kho S3 trước khi chuyển"))
	for name in names:
		try:
			doc = frappe.get_doc(ITEM, name)
			store(doc)
			check = fetch(doc.get(KEY_FIELD), use_cache=False)
			if content_hash({k: v for k, v in check.items() if k not in ("saved_by", "saved_at")}) != doc.get(
				HASH_FIELD
			):
				raise s3_media.S3Error(_("Kho S3: đọc lại nội dung bài không khớp"))
			_blank_columns(name, {KEY_FIELD: doc.get(KEY_FIELD), HASH_FIELD: doc.get(HASH_FIELD)})
			frappe.db.commit()
			out["moved"] += 1
		except s3_media.S3Error as e:
			frappe.db.rollback()
			out["failed"].append({"item": name, "error": str(e)})
			break  # kho lỗi: dừng lượt, các bài còn lại giữ nguyên trong database
	return out


def pull_back(dry_run: int | bool = 1, limit: int = 0, item: str | None = None) -> dict[str, Any]:
	"""Quay lui: ghi nội dung từ kho S3 về database và bỏ con trỏ (mặc định chỉ đếm); giữ nguyên object trên MinIO.
	Từ chối khi công tắc còn bật (bài lưu lần tới sẽ lại lên kho)."""
	filters: dict[str, Any] = {KEY_FIELD: ["is", "set"]}
	if item:
		filters["name"] = item
	rows = frappe.get_all(
		ITEM, filters=filters, fields=["name", KEY_FIELD], order_by="creation asc", limit=cint(limit) or None
	)
	out: dict[str, Any] = {"dry_run": bool(cint(dry_run)), "found": len(rows), "restored": 0, "failed": []}
	if cint(dry_run):
		return out
	if enabled():
		frappe.throw(_("Tắt công tắc lưu nội dung bài trên kho S3 trước khi kéo nội dung về database"))
	for row in rows:
		try:
			data = fetch(row.get(KEY_FIELD), use_cache=False)
		except s3_media.S3Error as e:
			out["failed"].append({"item": row.name, "error": str(e)})
			break
		values = {field: data.get(field) or None for field in CONTENT_FIELDS}
		frappe.db.set_value(
			ITEM, row.name, {**values, KEY_FIELD: None, HASH_FIELD: None}, update_modified=False
		)
		notes = {cint(r.get("idx")): r.get(CHILD_FIELD) for r in data.get(CHILD_TABLE) or []}
		for child in frappe.get_all(MEDIA, {"parent": row.name, "parenttype": ITEM}, ["name", "idx"]):
			frappe.db.set_value(
				MEDIA, child.name, CHILD_FIELD, notes.get(cint(child.idx)) or None, update_modified=False
			)
		frappe.db.commit()
		out["restored"] += 1
	return out
