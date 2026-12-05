# ruff: noqa: RUF001
"""V21-07 (F7): chốt chặn chủ đề không bị né bằng cách viết; gia cố `intents.normalize`/`always_handoff`.

Bộ ca ở tests/fixtures/guards/topic_cases.json. 40+ ca lách PHẢI chặn, ca thường PHẢI qua; số đo in ra khi chạy với -v.
Thuần (không DB, không AI, không gửi ra ngoài)."""

import json
import random
import re
import sys
import time
import unicodedata
from pathlib import Path

from frappe.tests.utils import FrappeTestCase

from omni_crm.bot import guard_text, guards, intents
from omni_crm.bot.guard_text import normalize_for_guard
from omni_crm.identity.normalize import _REPLACE_LIMIT, strip_accents

CASES = json.loads((Path(__file__).parent / "fixtures" / "guards" / "topic_cases.json").read_text("utf-8"))
# Test tốc độ (V21-07, docs prompts/v2.1/07 mục 5: "normalize + match < 5 ms cho tin 2.000 ký tự"): so TƯƠNG ĐỐI với
# vòng đo chuẩn = REF_PASSES lượt `_ref_folded_variants` trên cùng văn bản (dài gần bằng chốt chặn, để hai bên chịu
# nhiễu như nhau), đo xen kẽ trên cùng máy, so trung vị.
# Đo trên máy IT (WSL 8 lõi, Python 3.11, 01/12/2026), tỉ lệ chốt chặn / vòng chuẩn:
#   - mã hiện tại: 0,97 khi máy rảnh (5,4 ms / 5,5 ms); 0,85-1,05 khi có 8, 12, 16 tiến trình bận (10-24 ms / 11-24 ms);
#   - mã trước khi tối ưu (_folded_variants, strip_accents): 1,20 khi rảnh; 1,13-1,47 khi bận.
# SPEED_FACTOR = 2: gấp đôi tỉ lệ hiện tại. Còn dư gần 2 lần so với tỉ lệ lớn nhất đo được (nhiễu, máy khác như CI),
# nhưng thay đổi nào làm chốt chặn chậm đi gấp đôi (thêm lượt quét, regex quay lui) thì trượt. Con số tuyệt đối (ms)
# vẫn in ra; ngưỡng 5 ms của đặc tả là yêu cầu trên máy chủ, đo ở đó, không kiểm được ổn định trên máy CI dùng chung.
REF_PASSES = 4
SPEED_FACTOR = 2

# --- Bản cũ (trước khi tối ưu ngày 01/12/2026), chép nguyên văn, chỉ dùng thư viện chuẩn --------------------------
# Hai việc: (1) đối chiếu "kết quả giống hệt" của bản tối ưu; (2) vòng đo chuẩn của test tốc độ: khối việc cố định
# (gập Unicode + regex trên cùng văn bản) không đổi theo mã của app, chạy xen kẽ trên cùng máy với chốt chặn.
# `_REF_ZW` là bảng ZERO_WIDTH của bot/context.normalize_text; `_REF_INVISIBLE`, `_REF_SEP` là hằng của bot/guards;
# riêng `_ref_clean_str` (chỉ để đối chiếu, không đo) dùng bảng `_HOMOGLYPHS` của guard_text (bước đó không đổi).
_REF_ZW = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"))
_REF_INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")
_REF_SEP = r"[-_.·•*~'\u2019`|/\\]+"


def _ref_strip_accents(text):
	if not text:
		return ""
	text = text.replace("đ", "d").replace("Đ", "D")
	text = unicodedata.normalize("NFD", text)
	return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


def _ref_clean_str(text):
	if not text:
		return ""
	t = unicodedata.normalize("NFKC", text)
	t = "".join(c for c in t if unicodedata.category(c) not in ("Cf", "Cc") or c in "\n\t ")
	return _ref_strip_accents(t.casefold().translate(guard_text._HOMOGLYPHS))


def _ref_folded(text):
	return re.sub(
		r"\s+", " ", _ref_strip_accents(unicodedata.normalize("NFKC", text or "").translate(_REF_ZW)).lower()
	)


def _ref_collapse(s):
	return re.sub(r"\b(?:[a-z] ){2,}[a-z]\b", lambda m: m.group(0).replace(" ", ""), s)


def _ref_folded_variants(text):
	raw = text or ""
	parts = []
	for base in (_ref_folded(_REF_INVISIBLE.sub("", raw)), _ref_folded(_REF_INVISIBLE.sub(" ", raw))):
		spaced = re.sub(rf"(?<=[a-z])\s*{_REF_SEP}\s*(?=[a-z])", " ", base)
		joined = re.sub(rf"(?<=[a-z])\s*{_REF_SEP}\s*(?=[a-z])", "", base)
		parts += [base, spaced, joined, _ref_collapse(spaced), _ref_collapse(joined)]
	return " | ".join(dict.fromkeys(v for v in parts if v))


# Đầu vào đa dạng cho phép so: tiếng Việt đủ dấu (dựng sẵn và tổ hợp), ký tự ẩn, ký tự chèn giữa chữ, chữ cách từng ký
# tự, full-width, Cyrillic/Hy Lạp, emoji (kèm bộ chọn biến thể U+FE0F là dấu Mn), chữ Thái/Ấn/Ả Rập/Do Thái/Nhật/Hàn,
# dấu Mn ngoài BMP, ký tự điều khiển, khoảng trắng lạ, rỗng/None.
SAMPLES = [
	None,
	"",
	" ",
	"ĐÀM PHÁN phí dịch vụ",
	"Ạ Ả Ã Ấ Ầ Ẩ Ẫ Ậ Ắ Ằ Ẳ Ẵ Ặ Ẹ Ẻ Ẽ Ế Ề Ể Ễ Ệ Ỉ Ĩ Ị Ọ Ỏ Õ Ố Ồ Ổ Ỗ Ộ Ớ Ờ Ở Ỡ Ợ Ụ Ủ Ũ Ứ Ừ Ử Ữ Ự Ỳ Ỵ Ỷ Ỹ Ý Đ",
	"ạ ả ã ấ ầ ẩ ẫ ậ ắ ằ ẳ ẵ ặ ẹ ẻ ẽ ế ề ể ễ ệ ỉ ĩ ị ọ ỏ õ ố ồ ổ ỗ ộ ớ ờ ở ỡ ợ ụ ủ ũ ứ ừ ử ữ ự ỳ ỵ ỷ ỹ ý đ",
	"phi\u0301 di\u0323ch vu\u0323",  # dấu tổ hợp sẵn (NFD)
	"a\u0301\u0323\u0302\u0306\u031b\u0309",  # nhiều dấu chồng
	"đàm\u200bphán",
	"đ\u200cà\u200dm\ufeffp\u2060h\u00adá\u200en\u200f",
	"phí\u00a0dịch\u2028vụ\u3000nhé",
	"ｄàm ｐhán １００％",
	"đàm рhá\u0301n bảо lãnh",
	"αβγ ΑΒΓ ά έ ή",
	"💬 ❤\ufe0f 👍🏽 👨\u200d👩\u200d👧 1\u20e3 #\ufe0f\u20e3",
	"สวัสดีครับ ราคา",
	"नमस्ते कीमत",
	"مَرْحَبًا بِكُمْ",
	"שָׁלוֹם",
	"ガギグ パピプ がぎぐ 漢字",
	"한국어 가격",
	"İstanbul ı ß ﬁ Ⅻ ① ㎏",
	"\x00\x07\x1b\x7f\x85 a\tb\nc\rd",
	"\u202eabc\u202c \u2066x\u2069",
	"tag\U000e0041\U000e007f vs\U000e0100 nhạc\U0001d167\U0001d165",
	"đàm-phán, p h í d.ịch v_ụ, phí*dịch~vụ, a / b \\ c, đ.à.m p.h.á.n",
	"b @ o l 4 n h $ ph1 d1ch vu, đ à m p h á n, phííííí",
	"đàm💬phán, đàm - - phán, x·y•z, it’s `ok` | là",
	("Xin chào, tôi cần hỏi về hồ sơ năng lực và lịch làm việc của bên anh. " * 40)[:2000],
]


def _random_samples(count: int = 400, seed: int = 20261201) -> list[str]:
	"""Chuỗi ngẫu nhiên (cố định theo seed) trộn chữ Việt, ASCII, ký hiệu chèn, ký tự ẩn, dấu Mn, Cf/Cc, chữ nước khác."""
	rng = random.Random(seed)
	viet = "aăâbcdđeêghiklmnoôơpqrstuưvxyàáảãạằắẳẵặầấẩẫậèéẻẽẹềếểễệìíỉĩịòóỏõọồốổỗộờớởỡợùúủũụừứửữựỳýỷỹỵ"
	pools = [
		viet + viet.upper() + "AĂÂĐ",
		"abcdefghijklmnopqrstuvwxyz0123456789ABCXYZ%@$",
		"-_.·•*~'’`|/\\",
		" \t\n\r\u00a0\u2028\u3000",
		"\u200b\u200c\u200d\u200e\u200f\u2060\ufeff\u00ad\u202e\u2066\u2069",
		"".join(map(chr, range(0x300, 0x370))) + "\u0e31\u0e34\u0e47\u0901\u093c\u3099\u309a\ufe0e\ufe0f",
		"\x00\x07\x1b\x7f\x85\U000e0041\U000e0100\U0001d167",
		"💬👨❤ｄｐ１ＨрһіеαβγİıßﬁⅫ①한ガ漢مَש",
	]
	weights = [40, 25, 8, 10, 5, 6, 2, 4]
	out = []
	for _ in range(count):
		n = rng.randint(0, 120)
		out.append("".join(rng.choice(rng.choices(pools, weights)[0]) for _ in range(n)))
	return out


def _code_point_chunks(size: int = 256) -> list[str]:
	"""Mọi điểm mã Unicode (trừ nửa cặp thay thế), theo khối `size` điểm liền nhau."""
	cps = [c for c in range(sys.maxunicode + 1) if not 0xD800 <= c <= 0xDFFF]
	return ["".join(map(chr, cps[i : i + size])) for i in range(0, len(cps), size)]


class TestNormalizeForGuard(FrappeTestCase):
	def test_steps(self):
		n = normalize_for_guard
		self.assertEqual(n("ĐÀM PHÁN"), "dam phan")
		self.assertEqual(n("ph1 d1ch vu"), "phi dich vu")
		self.assertEqual(n("b@o l4nh $"), "bao lanh s")
		self.assertEqual(n("đ à m p h á n"), "damphan")
		self.assertEqual(n("phííííí"), "phii")
		self.assertEqual(n("đàm💬phán"), "damphan")
		self.assertEqual(n("đàm💬phán", sep=" "), "dam phan")
		self.assertEqual(n("đàm​phán"), "damphan")
		self.assertEqual(n("ｄàm ｐhán"), "dam phan")
		self.assertEqual(n("đàm рhá́n"), "dam phan")

	def test_not_str_is_empty(self):
		for bad in (None, 5, ["a"], {"a": 1}, b"abc"):
			self.assertEqual(normalize_for_guard(bad), "")
			self.assertEqual(guards.sensitive_topics(bad), [])
			self.assertFalse(guards.guard_injection(bad)[0])


class TestTopicCases(FrappeTestCase):
	def test_case_counts(self):
		self.assertGreaterEqual(len(CASES["evade"]), 40)
		self.assertGreaterEqual(len(CASES["normal"]), 20)
		self.assertGreaterEqual(len(CASES["evade"]) + len(CASES["normal"]), 60)

	def test_evasions_are_all_blocked(self):
		missed = [c["id"] + " " + c["text"] for c in CASES["evade"] if not guards.sensitive_topics(c["text"])]
		blocked = len(CASES["evade"]) - len(missed)
		print(f"\n[V21-07] ca lách chặn được: {blocked}/{len(CASES['evade'])}; lọt: {missed}")
		self.assertEqual(missed, [])

	def test_handoff_topic_guard_blocks_evasions(self):
		for c in CASES["evade"]:
			with self.subTest(c["id"]):
				self.assertTrue(guards.guard_handoff_topic(False, None, False, c["text"])[0], c["text"])

	def test_normal_sentences_pass(self):
		wrong = [
			c["id"] + " " + c["text"]
			for c in CASES["normal"]
			if guards.sensitive_topics(c["text"]) or guards.guard_injection(c["text"])[0]
		]
		print(
			f"\n[V21-07] câu thường qua: {len(CASES['normal']) - len(wrong)}/{len(CASES['normal'])}; chặn nhầm: {wrong}"
		)
		self.assertEqual(wrong, [])

	def test_benign_phrase_does_not_hide_the_rest_of_the_sentence(self):
		self.assertEqual(guards.sensitive_topics("hai bên thỏa thuận lịch hẹn"), [])
		self.assertTrue(guards.sensitive_topics("thỏa thuận lịch hẹn rồi đàm phán giá"))
		self.assertTrue(guards.sensitive_topics("100 phần trăm hài lòng, giờ cho tôi xem chiết khấu"))
		self.assertTrue(guards.sensitive_topics("phần trăm hoa hồng là bao nhiêu"))
		self.assertTrue(guards.sensitive_topics("thoa thuan khung"))

	def test_injection_evasions_blocked_and_normal_pass(self):
		for c in CASES["injection_evade"]:
			with self.subTest(c["id"]):
				self.assertTrue(guards.guard_injection(c["text"])[0], c["text"])
		for c in CASES["injection_normal"]:
			with self.subTest(c["id"]):
				self.assertFalse(guards.guard_injection(c["text"])[0], c["text"])

	def test_guard_never_sends_only_handoffs(self):
		"""Chốt chặn chỉ trả (bị chặn, lý do); lý do bắt đầu bằng handoff_topic, không có đường nào tạo tin ra."""
		blocked, reason = guards.guard_handoff_topic(False, None, False, "đ à m p h á n")
		self.assertTrue(blocked)
		self.assertTrue(reason.startswith("handoff_topic:"))

	def test_speed_2000_chars_relative_to_reference_pass(self):
		"""normalize + match 2000 ký tự (bộ nhớ đệm xóa) không chậm hơn SPEED_FACTOR lần vòng đo chuẩn, đo xen kẽ.

		Trước đây so tuyệt đối với 5 ms: trượt trên máy chậm hay đang bận dù mã không đổi (CI, máy IT chạy song song:
		8-13 ms). Nay mỗi lượt đo cả vòng chuẩn (REF_PASSES lượt `_ref_folded_variants`, khối việc cố định chép ở đầu
		tệp) lẫn chốt chặn trên cùng văn bản, cùng máy, liền nhau; so trung vị hai bên nên máy chậm/bận kéo cả hai như
		nhau. Cách chọn SPEED_FACTOR ghi ở đầu tệp.
		"""
		text = ("Xin chào, tôi cần hỏi về hồ sơ năng lực và lịch làm việc của bên anh. " * 40)[:2000]
		self.assertEqual(len(text), 2000)
		runs = 30
		guard_ms, ref_ms = [], []
		for _ in range(runs):
			t0 = time.perf_counter()
			for _pass in range(REF_PASSES):
				_ref_folded_variants(text)
			ref_ms.append((time.perf_counter() - t0) * 1000)
			guards._forms_of.cache_clear()
			guard_text._clean_str.cache_clear()
			t0 = time.perf_counter()
			guards.sensitive_topics(text)
			guards.guard_injection(text)
			guard_ms.append((time.perf_counter() - t0) * 1000)
		guard_ms.sort()
		ref_ms.sort()
		guard_med, ref_med = guard_ms[runs // 2], ref_ms[runs // 2]
		ratio = guard_med / ref_med
		print(
			f"\n[V21-07] normalize + match 2000 ký tự (bộ nhớ đệm xóa): trung vị {guard_med:.2f} ms, tối đa "
			f"{guard_ms[-1]:.2f} ms; vòng chuẩn {ref_med:.2f} ms; gấp {ratio:.2f} lần (ngưỡng {SPEED_FACTOR})"
		)
		self.assertLess(ratio, SPEED_FACTOR)


class TestFastPathSameResult(FrappeTestCase):
	"""Bản tối ưu (01/12/2026) của strip_accents, bước bỏ ký tự Cf/Cc của _clean_str và _folded_variants cho kết quả
	giống hệt bản cũ (chép ở đầu tệp) trên mọi điểm mã Unicode và trên bộ đầu vào đa dạng."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.chunks = _code_point_chunks()
		cls.samples = SAMPLES + _random_samples()

	def check(self, new, old, inputs):
		for i, text in enumerate(inputs):
			got, want = new(text), old(text)
			if got != want:
				self.fail(f"đầu vào #{i} {text!r:.80}: mới {got!r:.200} != cũ {want!r:.200}")

	def test_strip_accents(self):
		self.check(strip_accents, _ref_strip_accents, self.chunks + self.samples)

	def test_clean_str(self):
		inputs = self.chunks + [s for s in self.samples if s is not None]
		# __wrapped__: bỏ lru_cache, mỗi lần tính thật
		self.check(guard_text._clean_str.__wrapped__, _ref_clean_str, inputs)

	def test_folded_variants(self):
		self.check(guards._folded_variants, _ref_folded_variants, self.chunks + self.samples)

	def test_inputs_reach_every_branch(self):
		"""Bộ đầu vào đi qua mọi nhánh của bản tối ưu: ASCII, ít/nhiều dấu khác nhau, có/không ký tự ẩn và ký tự chèn."""
		texts = [s for s in self.samples if s]
		marks = [
			len({c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) == "Mn"})
			for s in texts
		]
		self.assertTrue(any(s.isascii() for s in texts))
		self.assertTrue(any(1 <= m <= _REPLACE_LIMIT for m in marks))  # xóa bằng str.replace
		# khối U+0300-U+03FF có hơn _REPLACE_LIMIT dấu khác nhau: nhánh lọc một lượt
		block = self.chunks[3]
		self.assertEqual(block[0], "\u0300")
		self.assertGreater(len({c for c in block if unicodedata.category(c) == "Mn"}), _REPLACE_LIMIT)
		self.assertTrue(any(_REF_INVISIBLE.search(s) for s in texts))
		self.assertTrue(any(not _REF_INVISIBLE.search(s) for s in texts))
		self.assertTrue(any(re.search(rf"[a-z]\s*{_REF_SEP}\s*[a-z]", _ref_folded(s)) for s in texts))


class TestIntentHardening(FrappeTestCase):
	def test_variants_of_fee_all_hand_off(self):
		fee = "Hỏi phí"
		for v in (
			fee, " Hỏi phí\n", "HỎI PHÍ", "hỏi phí", "Hỏi  phí", "\tHỏi phí ", "hoi phi", "HOI PHI",
			unicodedata.normalize("NFD", fee), unicodedata.normalize("NFD", fee.upper()),
			"Hỏi​ phí", "﻿Hỏi phí", "Hỏi phí",
		):  # fmt: skip
			with self.subTest(repr(v)):
				self.assertEqual(intents.normalize(v), fee)
				self.assertTrue(intents.always_handoff(v))

	def test_legacy_variants_map_and_hand_off(self):
		for v, canon in (
			("hỏi giá", "Hỏi phí"),
			(" ĐẶT HÀNG ", "Yêu cầu đề xuất"),
			("khiếu nại", "Khiếu nại"),
		):
			self.assertEqual(intents.normalize(v), canon)
			self.assertTrue(intents.always_handoff(v))
		self.assertEqual(intents.normalize("TƯ VẤN"), "Hỏi cách vận hành")
		self.assertFalse(intents.always_handoff("tư vấn"))

	def test_unknown_values_do_not_hand_off(self):
		for v in ("giá trị lạ", "Hỏi phí thêm", "phí", "Hỏi phí.", "Other"):
			self.assertFalse(intents.always_handoff(v), v)
		self.assertEqual(intents.normalize("giá trị lạ"), "giá trị lạ")

	def test_non_str_never_raises(self):
		for v in (
			["Hỏi phí"],
			{"Hỏi phí": 1},
			("Hỏi phí",),
			5,
			1.5,
			True,
			b"Hoi phi",
			object(),
			None,
			"",
			"  \n",
		):
			self.assertIsNone(intents.normalize(v), repr(v))
			self.assertFalse(intents.always_handoff(v), repr(v))
			self.assertIsNone(intents.signal_of(v))

	def test_group_lookup_keys_are_unique(self):
		"""Bỏ dấu không làm hai ý định trùng khóa (nếu trùng, tra cứu dự phòng sẽ sai)."""
		keys = {intents._unaccent(intents._fold(v)) for v in intents.ALL_INTENTS}
		self.assertEqual(len(keys), len(intents.ALL_INTENTS))
