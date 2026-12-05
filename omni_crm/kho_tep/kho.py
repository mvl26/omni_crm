"""Hai bucket MinIO của CRM, mỗi bucket một tài khoản riêng (spd/docs/40 mục 5):

- `crm-luu-tru` (`LUU_TRU`): bản lưu bài đã đăng, JSON và tệp, mã hóa MYE1.
- `crm-files` (`FILES`): tệp đính kèm CRM Lead / CRM Deal, mã hóa MYE1.

Khóa object luôn là `<năm>/<tháng>/<mã ngẫu nhiên>` (spd/docs/29 quy tắc 1): không có tên tệp, tên khách, mã bài hay
loại tệp. Tên gốc và chủ sở hữu nằm trong CSDL CRM và (với bài) trong JSON đã mã hóa. Không dùng URL ký sẵn:
MinIO chỉ có bản mã, CRM tải về, kiểm quyền, giải rồi mới trả người dùng.
"""

from __future__ import annotations

import os
import secrets

from frappe import _
from frappe.utils import now_datetime

from omni_crm.kho_tep import cau_hinh, mye1

LUU_TRU, FILES = cau_hinh.LUU_TRU, cau_hinh.FILES


class KhoLoi(Exception):
	"""MinIO không ghi/đọc/xóa được (câu gọn, không kèm khóa)."""


class GiaiMaLoi(Exception):
	"""Bản mã hỏng, bị tráo, hoặc thiếu khóa chủ: KHÔNG trả nội dung (spd/docs/29 mục 5.6)."""


def khoa_moi() -> str:
	"""Khóa object mới: 2026/11/<32 ký tự hex ngẫu nhiên>."""
	now = now_datetime()
	return f"{now:%Y}/{now:%m}/{secrets.token_hex(16)}"


def _client(muc: str):
	import boto3
	from botocore.config import Config

	cfg, tk = cau_hinh.tai_khoan(muc)
	verify: bool | str = True
	if cfg.ca:
		if not os.path.isfile(cfg.ca):
			raise cau_hinh.CauHinhLoi(_("Không thấy tệp CA {0} trên máy chủ CRM").format(cfg.ca))
		verify = cfg.ca
	elif cfg.endpoint.startswith("http://"):
		verify = False
	return (
		boto3.client(
			"s3",
			endpoint_url=cfg.endpoint,
			aws_access_key_id=tk.access_key,
			aws_secret_access_key=tk.secret_key,
			region_name=cfg.region,
			verify=verify,
			config=Config(
				signature_version="s3v4",
				s3={"addressing_style": "path"},
				connect_timeout=5,
				read_timeout=60,
				retries={"max_attempts": 2},
			),
		),
		tk.bucket,
	)


def _loi(viec: str, e: Exception) -> KhoLoi:
	if isinstance(e, cau_hinh.CauHinhLoi):
		return KhoLoi(str(e))
	code = None
	if hasattr(e, "response"):
		code = (getattr(e, "response", None) or {}).get("Error", {}).get("Code")
	return KhoLoi(_("Kho tệp: {0} không được ({1})").format(viec, code or type(e).__name__))


def put(muc: str, key: str, body: bytes) -> None:
	try:
		client, bucket = _client(muc)
		client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/octet-stream")
	except Exception as e:
		raise _loi(_("ghi"), e) from None


def get(muc: str, key: str) -> bytes:
	try:
		client, bucket = _client(muc)
		return client.get_object(Bucket=bucket, Key=key)["Body"].read()
	except Exception as e:
		raise _loi(_("đọc"), e) from None


def delete(muc: str, key: str) -> None:
	try:
		client, bucket = _client(muc)
		client.delete_object(Bucket=bucket, Key=key)
	except Exception as e:
		raise _loi(_("xóa"), e) from None


def ma_hoa(noi_dung: bytes, key: str) -> tuple[bytes, str]:
	"""(bản mã MYE1, kid) bằng khóa chủ hiện tại; AAD gắn với `key`."""
	cfg = cau_hinh.doc()
	return mye1.encrypt(noi_dung, key, cfg.kek, cfg.kid), cfg.kid


def giai_ma(blob: bytes, key: str) -> bytes:
	"""Giải bản mã MYE1 của object `key`; ném GiaiMaLoi (sai khóa, sửa byte, tráo object, thiếu khóa cũ)."""
	cfg = cau_hinh.doc()
	try:
		return mye1.decrypt(blob, key, cfg.keks)
	except KeyError:
		raise GiaiMaLoi(_("Thiếu khóa chủ {0} để giải tệp").format(mye1.kid_of(blob) or "?")) from None
	except Exception as e:  # InvalidTag, ValueError (không phải MYE1), struct.error (cụt)
		raise GiaiMaLoi(_("Bản mã hỏng hoặc bị tráo ({0})").format(type(e).__name__)) from None


def kiem(muc: str) -> dict:
	"""Ghi, đọc, giải, xóa một object thử trong bucket của `muc`; trả {"ok", "bucket"} hoặc ném KhoLoi."""
	key = f"_kiem-tra/{secrets.token_hex(8)}"
	body = b"omni_crm kho tep: kiem tra"
	blob, _kid = ma_hoa(body, key)
	put(muc, key, blob)
	got = get(muc, key)
	try:
		if got[:4] != mye1.MAGIC or giai_ma(got, key) != body:
			raise KhoLoi(_("Kho trả nội dung khác nội dung vừa ghi"))
	finally:
		delete(muc, key)
	return {"ok": True, "bucket": cau_hinh.tai_khoan(muc)[1].bucket}
