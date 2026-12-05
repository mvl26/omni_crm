"""Cấu hình kho tệp mã hóa của CRM: đọc từ tệp ngoài site, KHÔNG từ site_config.json.

Vì sao: `site_config.json` đi theo mọi bản sao lưu của Frappe (`*-site_config_backup.json`, sao lưu Google Drive / S3
Backup của Frappe nếu có bật) và bản restic của yhct. Khóa chủ để cạnh bản mã thì mã hóa vô ích. Nên:

- `/etc/miyano-kho-tep/crm.conf` (root:mvl 640): địa chỉ MinIO, tệp CA, tên bucket, khóa của hai tài khoản MinIO.
- `/etc/miyano-kho-tep/crm.kek` (root:mvl 640): khóa chủ, một dòng base64 của đúng 32 byte, tạo bằng
  `openssl rand -base64 32` ngay trên yhct. `KID` trong crm.conf là tên của khóa này (mặc định `crm-2026-11`).
- Xoay khóa: `KEK_CU=<kid>:<đường dẫn>,<kid>:<đường dẫn>` giữ khóa cũ để đọc tệp cũ (spd/docs/29 mục 4).

Đổi đường dẫn tệp cấu hình (chỉ để thử trên máy dev): site_config `omni_kho_tep_conf`. Không bao giờ in giá trị bí mật.
"""

from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field

import frappe
from frappe import _

MAC_DINH = "/etc/miyano-kho-tep/crm.conf"
KID_MAC_DINH = "crm-2026-11"
LOCAL_MAC_DINH = "/var/lib/miyano-kho-tep/crm"
REGION_MAC_DINH = "us-east-1"
LUU_TRU, FILES = "luu_tru", "files"  # hai mục đích, hai bucket, hai tài khoản
BUCKET_MAC_DINH = {LUU_TRU: "crm-luu-tru", FILES: "crm-files"}
_cache: dict = {}


class CauHinhLoi(Exception):
	"""Thiếu hoặc sai cấu hình kho tệp (câu tiếng Việt, không có bí mật)."""


@dataclass
class TaiKhoan:
	bucket: str
	access_key: str
	secret_key: str = field(repr=False)


@dataclass
class CauHinh:
	endpoint: str
	region: str
	ca: str
	kid: str
	keks: dict = field(repr=False)  # kid -> 32 byte
	local_dir: str
	tai_khoan: dict  # LUU_TRU / FILES -> TaiKhoan

	@property
	def kek(self) -> bytes:
		return self.keks[self.kid]


def duong_dan() -> str:
	return str(frappe.conf.get("omni_kho_tep_conf") or MAC_DINH)


def _doc_kv(path: str) -> dict[str, str]:
	out: dict[str, str] = {}
	with open(path, encoding="utf-8") as fh:
		for line in fh:
			line = line.strip()
			if not line or line.startswith("#") or "=" not in line:
				continue
			k, v = line.split("=", 1)
			v = v.strip()
			if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
				v = v[1:-1]
			out[k.strip().upper()] = v
	return out


def _doc_kek(path: str, kid: str) -> bytes:
	try:
		with open(path, encoding="ascii") as fh:
			text = "".join(fh.read().split())
	except OSError as e:
		raise CauHinhLoi(_("Không đọc được tệp khóa chủ {0} ({1})").format(path, type(e).__name__)) from None
	try:
		key = base64.b64decode(text, validate=True)
	except Exception:
		raise CauHinhLoi(_("Tệp khóa chủ {0} không phải base64").format(path)) from None
	if len(key) != 32:
		raise CauHinhLoi(_("Khóa chủ {0} phải đúng 32 byte (đang {1})").format(kid, len(key)))
	return key


def _dau(path: str) -> tuple:
	"""Dấu thời gian các tệp liên quan, để đọc lại khi IT sửa tệp mà không phải khởi động lại."""
	try:
		return (path, os.stat(path).st_mtime_ns)
	except OSError:
		return (path, None)


def doc(bat_buoc: bool = True) -> CauHinh | None:
	"""Cấu hình hiện tại. Thiếu tệp hay thiếu giá trị: ném CauHinhLoi (hoặc trả None nếu `bat_buoc=False`)."""
	path = duong_dan()
	sig = _dau(path)
	hit = _cache.get(path)
	if hit and hit[0] == sig and all(_dau(p) == s for p, s in hit[2]):
		return hit[1]
	try:
		if sig[1] is None:
			raise CauHinhLoi(_("Chưa có tệp cấu hình kho tệp {0}").format(path))
		try:
			kv = _doc_kv(path)
		except OSError as e:
			raise CauHinhLoi(_("Không đọc được {0} ({1})").format(path, type(e).__name__)) from None
		endpoint = kv.get("ENDPOINT", "").strip()
		if not endpoint:
			raise CauHinhLoi(_("{0}: thiếu ENDPOINT").format(path))
		kid = kv.get("KID", "").strip() or KID_MAC_DINH
		kek_file = kv.get("KEK_FILE", "").strip() or os.path.join(os.path.dirname(path), "crm.kek")
		keks = {kid: _doc_kek(kek_file, kid)}
		files = [_dau(kek_file)]
		for part in [p for p in kv.get("KEK_CU", "").split(",") if p.strip()]:
			old_kid, _sep, old_path = part.strip().partition(":")
			if not old_kid or not old_path:
				raise CauHinhLoi(_("{0}: KEK_CU phải dạng <kid>:<đường dẫn>").format(path))
			keks[old_kid.strip()] = _doc_kek(old_path.strip(), old_kid.strip())
			files.append(_dau(old_path.strip()))
		tk = {}
		for muc, tien_to in ((LUU_TRU, "LUU_TRU"), (FILES, "FILES")):
			tk[muc] = TaiKhoan(
				bucket=kv.get(f"{tien_to}_BUCKET", "").strip() or BUCKET_MAC_DINH[muc],
				access_key=kv.get(f"{tien_to}_ACCESS_KEY", "").strip(),
				secret_key=kv.get(f"{tien_to}_SECRET_KEY", "").strip(),
			)
		cfg = CauHinh(
			endpoint=endpoint,
			region=kv.get("REGION", "").strip() or REGION_MAC_DINH,
			ca=kv.get("CA", "").strip(),
			kid=kid,
			keks=keks,
			local_dir=kv.get("LOCAL_DIR", "").strip() or LOCAL_MAC_DINH,
			tai_khoan=tk,
		)
	except CauHinhLoi:
		if bat_buoc:
			raise
		return None
	_cache[path] = (sig, cfg, files)
	return cfg


def tai_khoan(muc: str) -> tuple[CauHinh, TaiKhoan]:
	cfg = doc()
	tk = cfg.tai_khoan[muc]
	if not tk.access_key or not tk.secret_key:
		raise CauHinhLoi(
			_("{0}: thiếu khóa của tài khoản MinIO cho {1} ({2}_ACCESS_KEY / {2}_SECRET_KEY)").format(
				duong_dan(), tk.bucket, "LUU_TRU" if muc == LUU_TRU else "FILES"
			)
		)
	return cfg, tk


def xoa_cache() -> None:
	_cache.clear()
