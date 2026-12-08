"""Đọc độ dài và khung hình của video MP4/MOV mà không cần ffmpeg (ADR 0039).

YouTube tự xếp một video vào Shorts khi khung hình dọc hoặc vuông và dài tối đa 3 phút; API không có cờ "đây là Short".
CRM đọc hộp `moov` của tệp để báo sớm khi người chọn định dạng Shorts mà video ngang hoặc dài hơn 3 phút.

Chỉ đọc: `mvhd` (thời lượng), `trak/tkhd` của rãnh hình (`mdia/hdlr` = `vide`) gồm rộng, cao và ma trận xoay (video
quay dọc trên điện thoại thường lưu ngang kèm xoay 90°). Đọc không được thì trả None: không chặn việc đăng.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

CONTAINERS = {b"moov", b"trak", b"mdia"}
SHORTS_MAX_SECONDS = 180


@dataclass
class VideoInfo:
	duration: float  # giây
	width: int  # sau khi xoay (đúng như người xem thấy)
	height: int

	@property
	def is_vertical_or_square(self) -> bool:
		return self.height >= self.width

	@property
	def fits_shorts(self) -> bool:
		return self.is_vertical_or_square and self.duration <= SHORTS_MAX_SECONDS + 0.5


def _boxes(data: bytes | memoryview, start: int, end: int):
	"""(loại, đầu nội dung, cuối) của từng hộp trong [start, end)."""
	pos = start
	while pos + 8 <= end:
		size, kind = struct.unpack(">I4s", data[pos : pos + 8])
		head = 8
		if size == 1:
			if pos + 16 > end:
				return
			size = struct.unpack(">Q", data[pos + 8 : pos + 16])[0]
			head = 16
		elif size == 0:
			size = end - pos
		if size < head or pos + size > end:
			return
		yield bytes(kind), pos + head, pos + size
		pos += size


def _find(data, start: int, end: int, kind: bytes) -> tuple[int, int] | None:
	for k, s, e in _boxes(data, start, end):
		if k == kind:
			return s, e
	return None


def _mvhd(data, s: int) -> float | None:
	version = data[s]
	if version == 1:
		timescale, duration = struct.unpack(">IQ", data[s + 20 : s + 32])
	else:
		timescale, duration = struct.unpack(">II", data[s + 12 : s + 20])
	return duration / timescale if timescale else None


def _tkhd(data, s: int) -> tuple[int, int, bool]:
	"""(rộng, cao, xoay 90/270 độ)."""
	version = data[s]
	off = s + (4 + 32 if version == 1 else 4 + 20)  # version/flags + thời gian, track_id, duration
	off += 8 + 2 + 2 + 2 + 2  # reserved, layer, alternate_group, volume, reserved
	a, b, _u, c, d = struct.unpack(">iii ii", data[off : off + 20])[:5]
	width, height = struct.unpack(">II", data[off + 36 : off + 44])
	rotated = a == 0 and d == 0 and b != 0 and c != 0
	return width >> 16, height >> 16, rotated


def _handler(data, trak_s: int, trak_e: int) -> bytes:
	mdia = _find(data, trak_s, trak_e, b"mdia")
	if not mdia:
		return b""
	hdlr = _find(data, mdia[0], mdia[1], b"hdlr")
	if not hdlr:
		return b""
	return bytes(data[hdlr[0] + 8 : hdlr[0] + 12])


def probe(data: bytes) -> VideoInfo | None:
	"""Độ dài và khung hình của MP4/MOV; None nếu không đọc được."""
	try:
		view = memoryview(data)
		moov = _find(view, 0, len(view), b"moov")
		if not moov:
			return None
		mvhd = _find(view, moov[0], moov[1], b"mvhd")
		duration = _mvhd(view, mvhd[0]) if mvhd else None
		for kind, s, e in _boxes(view, moov[0], moov[1]):
			if kind != b"trak" or _handler(view, s, e) != b"vide":
				continue
			tkhd = _find(view, s, e, b"tkhd")
			if not tkhd:
				continue
			width, height, rotated = _tkhd(view, tkhd[0])
			if rotated:
				width, height = height, width
			if duration is None or not width or not height:
				return None
			return VideoInfo(duration=round(duration, 2), width=width, height=height)
	except (struct.error, IndexError, ValueError):
		return None
	return None
