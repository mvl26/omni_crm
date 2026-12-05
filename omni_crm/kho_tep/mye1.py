"""Định dạng MYE1 (Miyano Encrypted, phiên bản 1): mã hóa phong bì AES-256-GCM.

`encrypt` và `decrypt` là NGUYÊN mã mẫu của spd/docs/29 mục 6, không sửa một dòng, để ERP (spd/docs/39) và CRM
(spd/docs/40) ra cùng một định dạng và giải được tệp của nhau bằng đúng khóa. Mọi thứ cần để giải nằm trong tệp:
MAGIC, tên khóa chủ (kid), khóa tệp đã bọc, nonce. AAD của thân tệp có khóa object, nên chép bản mã sang chỗ khác thì
giải báo lỗi (`cryptography.exceptions.InvalidTag`). Khóa chủ không ở đây: xem `cau_hinh`.
"""

import os
import struct

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"MYE1"


def encrypt(plain: bytes, object_key: str, kek: bytes, kid: str) -> bytes:
	dek = AESGCM.generate_key(bit_length=256)  # khóa riêng của tệp này
	n1, n2 = os.urandom(12), os.urandom(12)
	kid_b = kid.encode()
	header = MAGIC + struct.pack(">B", len(kid_b)) + kid_b
	wrapped = AESGCM(kek).encrypt(n1, dek, header)  # khóa tệp được khóa chủ bọc lại
	aad = header + object_key.encode()  # gắn bản mã với đúng khóa object
	body = AESGCM(dek).encrypt(n2, plain, aad)
	return header + n1 + struct.pack(">H", len(wrapped)) + wrapped + n2 + body


def decrypt(blob: bytes, object_key: str, keks: dict[str, bytes]) -> bytes:
	if blob[:4] != MAGIC:
		raise ValueError("Không phải tệp MYE1")
	klen = blob[4]
	kid = blob[5 : 5 + klen].decode()
	header = blob[: 5 + klen]
	p = 5 + klen
	n1 = blob[p : p + 12]
	(wlen,) = struct.unpack(">H", blob[p + 12 : p + 14])
	wrapped = blob[p + 14 : p + 14 + wlen]
	p = p + 14 + wlen
	n2, body = blob[p : p + 12], blob[p + 12 :]
	dek = AESGCM(keks[kid]).decrypt(n1, wrapped, header)
	return AESGCM(dek).decrypt(n2, body, header + object_key.encode())


def kid_of(blob: bytes) -> str | None:
	"""Tên khóa chủ ghi trong đầu tệp MYE1 (để báo khi thiếu khóa cũ); None nếu không phải MYE1."""
	if blob[:4] != MAGIC or len(blob) < 5:
		return None
	return blob[5 : 5 + blob[4]].decode(errors="replace")
