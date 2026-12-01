"""ADR 0037 (spd/docs/40): kho tệp mã hóa MYE1 của CRM.

- MYE1 (nguyên mã spd/docs/29 mục 6) và chính sách loại tệp chung ERP/CRM (thuần, không cần DB).
- Tệp đính kèm CRM Lead/Deal vào kho crm-files: không ghi đĩa site, mở có kiểm quyền, Messenger/Zalo/Data Import/
  marketing không đổi, MinIO ngừng, xóa, chép bù, kéo về.
- Lưu bài ĐÃ ĐĂNG vào crm-luu-tru: bài nháp và Chế độ thử không lưu, sửa sau khi đăng thêm phiên bản.
- Chỉ bài đã duyệt mới đưa ảnh lên crm-media (sửa ADR 0033).

Phần lớn test dùng kho giả trong bộ nhớ. `TestKhoThat` chạy boto3 thật khi có OMNI_S3_TEST_ENDPOINT (moto_server), với
hai bucket `crm-luu-tru` và `crm-files` đã tạo sẵn. Khóa chủ trong test sinh ngẫu nhiên mỗi lần chạy.
"""

from __future__ import annotations

import base64
import copy
import io
import json
import os
import shutil
import struct
import tempfile
import zipfile
from unittest import mock

import frappe
from cryptography.exceptions import InvalidTag
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from omni_crm.kho_tep import cau_hinh, chinh_sach, kho, luu_bai, mye1
from omni_crm.kho_tep import tep_lead_deal as tl
from omni_crm.marketing import rules, s3_media

PREFIX = "TM337"
SETTINGS = "Omni Kho Tep Settings"
ITEM, TARGET = "Omni Content Item", "Omni Content Target"
PNG = bytes.fromhex(
	"89504e470d0a1a0a0000000d4948445200000001000000010806000000"
	"1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


def _pdf() -> bytes:
	"""PDF một trang hợp lệ (Frappe đọc PDF bằng pypdf để chặn PDF có JavaScript)."""
	from pypdf import PdfWriter

	w = PdfWriter()
	w.add_blank_page(width=72, height=72)
	buf = io.BytesIO()
	w.write(buf)
	return buf.getvalue()


PDF = _pdf()


def pdf_js() -> bytes:
	"""PDF có JavaScript ở /OpenAction của Catalog."""
	from pypdf import PdfWriter
	from pypdf.generic import DictionaryObject, NameObject, TextStringObject

	w = PdfWriter()
	w.add_blank_page(width=72, height=72)
	act = DictionaryObject(
		{NameObject("/S"): NameObject("/JavaScript"), NameObject("/JS"): TextStringObject("app.alert(1)")}
	)
	w._root_object[NameObject("/OpenAction")] = w._add_object(act)
	buf = io.BytesIO()
	w.write(buf)
	return buf.getvalue()


SALE = "tm337-sale@example.com"
KHAC = "tm337-khac@example.com"


def ooxml(extra: dict | None = None, content_types: bool = True, part: str = "word/document.xml") -> bytes:
	buf = io.BytesIO()
	with zipfile.ZipFile(buf, "w") as z:
		if content_types:
			z.writestr("[Content_Types].xml", "<Types/>")
		z.writestr(part, "<x/>")
		for k, v in (extra or {}).items():
			z.writestr(k, v)
	return buf.getvalue()


def odf(mime: str, extra: dict | None = None) -> bytes:
	buf = io.BytesIO()
	with zipfile.ZipFile(buf, "w") as z:
		z.writestr(zipfile.ZipInfo("mimetype"), mime)
		z.writestr("content.xml", "<office:document-content/>")
		for k, v in (extra or {}).items():
			z.writestr(k, v)
	return buf.getvalue()


# ================================================================ thuần: MYE1, chính sách


class TestMye1(FrappeTestCase):
	def test_giai_dung_va_cac_kieu_tan_cong(self):
		kek, other = os.urandom(32), os.urandom(32)
		blob = mye1.encrypt(b"bao gia 0012", "2026/11/abc", kek, "crm-2026-11")
		self.assertEqual(blob[:4], b"MYE1")
		self.assertEqual(mye1.decrypt(blob, "2026/11/abc", {"crm-2026-11": kek}), b"bao gia 0012")
		self.assertEqual(
			len(blob) - len(b"bao gia 0012"), 106, "kid 11 ký tự: dài hơn 106 byte (tài liệu 29)"
		)
		with self.assertRaises(InvalidTag):
			mye1.decrypt(blob, "2026/11/abc", {"crm-2026-11": other})  # sai khóa chủ
		bad = bytearray(blob)
		bad[-1] ^= 1
		with self.assertRaises(InvalidTag):
			mye1.decrypt(bytes(bad), "2026/11/abc", {"crm-2026-11": kek})  # sửa một byte
		with self.assertRaises(InvalidTag):
			mye1.decrypt(blob, "2026/11/xyz", {"crm-2026-11": kek})  # tráo sang object khác
		with self.assertRaises(KeyError):
			mye1.decrypt(blob, "2026/11/abc", {"erp-2026-11": kek})  # không có khóa chủ đó
		self.assertNotEqual(blob, mye1.encrypt(b"bao gia 0012", "2026/11/abc", kek, "crm-2026-11"))
		self.assertEqual(mye1.kid_of(blob), "crm-2026-11")

	def test_doc_duoc_tep_cua_erp_va_xoay_khoa(self):
		"""Cùng định dạng với ERP: tệp mã bằng khóa cũ (kid khác) vẫn đọc được khi có khóa đó."""
		old, new = os.urandom(32), os.urandom(32)
		blob = mye1.encrypt(b"x", "k", old, "crm-2025-01")
		self.assertEqual(mye1.decrypt(blob, "k", {"crm-2026-11": new, "crm-2025-01": old}), b"x")
		klen = blob[4]
		(wlen,) = struct.unpack(">H", blob[5 + klen + 12 : 5 + klen + 14])
		self.assertEqual(wlen, 48)


class TestChinhSach(FrappeTestCase):
	"""Tệp chung ERP/CRM (commit 52db6bf): không chặn theo loại; chia mức an toàn / có thể chứa mã / có thể chạy mã."""

	def an_toan(self, name, data):
		kq = chinh_sach.kiem(name, data)
		self.assertTrue(kq.ok, f"{name}: {kq.ly_do}")
		self.assertIsNone(kq.canh_bao, f"{name}: {kq.ly_do}")
		return kq

	def muc(self, name, data, canh_bao):
		kq = chinh_sach.kiem(name, data)
		self.assertTrue(kq.ok, f"{name}: {kq.ly_do}")
		self.assertEqual(kq.canh_bao, canh_bao, name)
		self.assertFalse(kq.inline, name)
		if canh_bao == chinh_sach.CHAY_MA:
			self.assertEqual(kq.loai, "application/octet-stream", name)
		return kq

	def test_ban_chep_trung_tep_chung_cua_erp(self):
		import hashlib
		import pathlib

		from omni_crm.kho_tep import chinh_sach_tep

		data = pathlib.Path(chinh_sach_tep.__file__).read_bytes()
		self.assertEqual(
			hashlib.sha256(data).hexdigest(),
			"cfef16baac43e889ea49bde2aa92c9dfa8fce2a6ea06fbffa7a3be3f141f3e18",
			"chép lại nguyên tệp chinh_sach_tep.py từ ERP (miyano_kho_tep), không sửa, không ruff format",
		)

	def test_an_toan(self):
		self.assertTrue(self.an_toan("Báo giá.PDF", PDF).inline)
		self.assertTrue(self.an_toan("a.jpg", b"\xff\xd8\xff\xe0rest").inline)
		self.assertTrue(self.an_toan("a.png", PNG).inline)
		self.an_toan("a.gif", b"GIF89a....")
		self.an_toan("a.webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ")
		self.assertFalse(self.an_toan("a.heic", b"\x00\x00\x00\x18ftypheic....").inline)
		self.assertFalse(self.an_toan("hop-dong.docx", ooxml()).inline)
		self.an_toan("bang.xlsx", ooxml(part="xl/workbook.xml"))
		self.an_toan("trinh-bay.pptx", ooxml(part="ppt/presentation.xml"))
		self.an_toan("a.odt", odf("application/vnd.oasis.opendocument.text"))
		self.an_toan("ghi-chu.txt", "Tiếng Việt có dấu".encode())
		self.an_toan("ds.csv", "\ufeffma,ten\n1,Bệnh viện".encode())
		self.an_toan("clip.mp4", b"\x00\x00\x00\x20ftypisom....")
		self.an_toan("a.m4a", b"\x00\x00\x00\x20ftypM4A ")
		self.an_toan("a.mp3", b"ID3\x04\x00....")

	def test_co_the_chua_ma_nhan_nhung_chi_tai_ve(self):
		ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 504
		for name in ("a.doc", "a.xls", "a.ppt"):
			self.muc(name, ole, chinh_sach.CHUA_MA)
		self.muc("goi.zip", ooxml(), chinh_sach.CHUA_MA)

	def test_co_the_chay_ma_nhan_nhung_octet_stream(self):
		for name in ("x.exe", "x.msi", "x.bat", "x.ps1", "x.js", "x.sh", "x.py", "x.lnk"):
			self.muc(name, b"MZ....", chinh_sach.CHAY_MA)
		for name in ("a.html", "a.svg", "a.xhtml"):
			self.muc(name, b"<svg onload=alert(1)>", chinh_sach.CHAY_MA)
		for name in ("a.docm", "a.xlsm", "a.pptm"):
			self.muc(name, ooxml(), chinh_sach.CHAY_MA)
		self.muc("tron-macro.docx", ooxml({"word/vbaProject.bin": "x"}), chinh_sach.CHAY_MA)
		self.muc("anh.jpg", PNG, chinh_sach.CHAY_MA)  # nội dung không khớp đuôi
		self.muc("gia.pdf", b"<html><script>", chinh_sach.CHAY_MA)
		self.muc("hoa-don.xml", b"<?xml version='1.0'?><HDon/>", chinh_sach.CHAY_MA)  # CRM: xml là "chạy mã"
		self.muc("khong-duoi", PDF, chinh_sach.CHAY_MA)
		self.muc("bao-gia.pdf.exe", PDF, chinh_sach.CHAY_MA)
		self.muc("pdf-js.pdf", pdf_js(), chinh_sach.CHAY_MA)  # JavaScript ở OpenAction (Frappe bỏ sót)
		self.assertTrue(chinh_sach.pdf_co_javascript(pdf_js()))
		self.assertFalse(chinh_sach.pdf_co_javascript(PDF))

	def test_van_tu_choi_rong_qua_lon(self):
		self.assertFalse(chinh_sach.kiem("rong.pdf", b"").ok)
		kq = chinh_sach.kiem("to.pdf", PDF + b"0" * chinh_sach.TOI_DA)
		self.assertFalse(kq.ok)
		self.assertIn("25 MB", kq.ly_do)

	def test_xml_cua_erp(self):
		self.assertIsNone(
			chinh_sach.kiem("hoa-don.xml", b"<?xml version='1.0'?><HDon/>", cho_xml=True).canh_bao
		)

	def test_tieu_de_phat(self):
		h = chinh_sach.tieu_de_phat("application/pdf", "Báo giá 0012.pdf")
		self.assertTrue(h["Content-Disposition"].startswith("inline;"))
		self.assertEqual(h["Content-Security-Policy"], "sandbox")
		self.assertEqual(h["X-Content-Type-Options"], "nosniff")
		self.assertIn("no-store", h["Cache-Control"])
		self.assertIn("filename*=UTF-8''B%C3%A1o%20gi%C3%A1%200012.pdf", h["Content-Disposition"])
		h = chinh_sach.tieu_de_phat(chinh_sach.CHO_PHEP[".docx"][0], "hop dong.docx")
		self.assertTrue(h["Content-Disposition"].startswith("attachment;"))
		self.assertEqual(h["Content-Security-Policy"], "sandbox")
		for name, loai in (
			("a.svg", "image/svg+xml"),
			("a.html", "text/html"),
			("a.js", "text/javascript"),
			("a.exe", ""),
		):
			h = chinh_sach.tieu_de_phat(loai, name)
			self.assertEqual(h["Content-Type"], "application/octet-stream", name)
			self.assertTrue(h["Content-Disposition"].startswith("attachment;"), name)
		h = chinh_sach.tieu_de_phat("application/pdf", "a.pdf", canh_bao=chinh_sach.CHAY_MA)
		self.assertEqual(h["Content-Type"], "application/octet-stream")
		self.assertTrue(h["Content-Disposition"].startswith("attachment;"))
		h = chinh_sach.tieu_de_phat("application/zip", "a.zip", canh_bao=chinh_sach.CHUA_MA)
		self.assertTrue(h["Content-Disposition"].startswith("attachment;"))
		self.assertTrue(
			chinh_sach.tieu_de_phat("image/png", "a.png")["Content-Disposition"].startswith("inline")
		)
		self.assertTrue(
			chinh_sach.tieu_de_phat("video/mp4", "a.mp4")["Content-Disposition"].startswith("attachment")
		)
		h = chinh_sach.tieu_de_phat("application/pdf", "a.pdf", mo_pdf=False)
		self.assertTrue(h["Content-Disposition"].startswith("attachment"))
		self.assertEqual(
			chinh_sach.tieu_de_phat("image/png", 'a"\r\nX: y.png')["Content-Disposition"].count("\n"), 0
		)


# ================================================================ dùng DB


class FakeKho:
	"""Hai bucket giả: (muc, key) -> bytes; `down` = MinIO ngừng."""

	def __init__(self):
		self.objects: dict[tuple[str, str], bytes] = {}
		self.down = False

	def _check(self):
		if self.down:
			raise kho.KhoLoi("Kho tệp: ghi không được (EndpointConnectionError)")

	def put(self, muc, key, body):
		self._check()
		self.objects[(muc, key)] = body

	def get(self, muc, key):
		self._check()
		if (muc, key) not in self.objects:
			raise kho.KhoLoi("Kho tệp: đọc không được (NoSuchKey)")
		return self.objects[(muc, key)]

	def delete(self, muc, key):
		self._check()
		self.objects.pop((muc, key), None)


def fake_request(path: str, method: str = "POST", form: dict | None = None) -> None:
	from werkzeug.test import EnvironBuilder
	from werkzeug.wrappers import Request

	frappe.local.request = Request(EnvironBuilder(path=path, method=method).get_environ())
	frappe.local.form_dict = frappe._dict(form or {})


def cleanup() -> None:
	frappe.db.rollback()
	frappe.set_user("Administrator")
	leads = frappe.get_all("CRM Lead", {"first_name": ["like", f"{PREFIX}%"]}, pluck="name")
	camps = frappe.get_all("Omni Campaign", {"campaign_name": ["like", f"{PREFIX}%"]}, pluck="name")
	items = frappe.get_all(ITEM, {"campaign": ["in", camps or [""]]}, pluck="name")
	arch = frappe.get_all(luu_bai.ARCHIVE, {"content_item": ["in", items or [""]]}, pluck="name")
	frappe.db.delete("Omni Content Archive File", {"parent": ["in", arch or [""]]})
	frappe.db.delete(luu_bai.ARCHIVE, {"name": ["in", arch or [""]]})
	frappe.db.delete(TARGET, {"content_item": ["in", items or [""]]})
	frappe.db.delete("Omni Content Media", {"parent": ["in", items or [""]]})
	frappe.db.delete(ITEM, {"name": ["in", items or [""]]})
	frappe.db.delete("Omni Campaign", {"name": ["in", camps or [""]]})
	frappe.db.delete("Omni Channel", {"channel_name": ["like", f"{PREFIX}%"]})
	frappe.db.delete(tl.KHO, {"ten_tep": ["like", f"{PREFIX.lower()}%"]})
	for f in frappe.get_all(
		"File", {"file_name": ["like", f"{PREFIX.lower()}%"]}, ["name", "file_url", "is_private"]
	):
		url = str(f.file_url or "")
		if url.startswith(("/files/", "/private/files/")):
			try:
				os.remove(
					frappe.get_site_path(
						("private" if url.startswith("/private") else "public"),
						"files",
						url.rsplit("/", 1)[-1],
					)
				)
			except OSError:
				pass
		frappe.db.delete("File", {"name": f.name})
	frappe.db.delete("Comment", {"reference_name": ["in", (leads + items) or [""]]})
	for lead in leads:
		frappe.db.delete("CRM Lead", {"name": lead})
	frappe.db.sql("delete from tabSingles where doctype=%s", SETTINGS)
	frappe.db.commit()


def ensure_user(email: str, roles: list[str]) -> None:
	if not frappe.db.exists("User", email):
		u = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		)
		u.flags.no_welcome_mail = True
		u.insert(ignore_permissions=True)
		u.add_roles(*roles)
		frappe.db.commit()


# Các hook của khối ADR 0037 mà them_hooks_kho_tep.py (spd/docs/40 mục 10) nối vào hooks.py trên máy CRM. Repo cố ý
# không có khối đó, nên trên CI hay bench mới không có hook nào trong số này. Lịch cron của khối không cần cho test.
HOOK_KHO_TEP = {
	"override_doctype_class": {"File": ["omni_crm.kho_tep.tep_file.OmniKhoFile"]},
	"doc_events": {"Omni Content Item": {"on_update": ["omni_crm.kho_tep.luu_bai.on_item_update"]}},
	"page_renderer": ["omni_crm.kho_tep.tep_lead_deal.KhoTepRenderer"],
}


def _hook_con_thieu(get_hooks) -> dict:
	"""Phần của HOOK_KHO_TEP chưa có trong hooks đang nạp (máy đã nối khối thì không thiếu gì)."""
	thieu = {}
	for hook, them in HOOK_KHO_TEP.items():
		co = get_hooks(hook)
		if isinstance(them, list):
			con = [p for p in them if p not in (co or [])]
		else:
			con = {}
			for key, val in them.items():
				dang_co = (co or {}).get(key) or ([] if isinstance(val, list) else {})
				if isinstance(val, list):
					moi = [p for p in val if p not in dang_co]
				else:
					moi = {ev: [p for p in ps if p not in (dang_co.get(ev) or [])] for ev, ps in val.items()}
					moi = {ev: ps for ev, ps in moi.items() if ps}
				if moi:
					con[key] = moi
		if con:
			thieu[hook] = con
	return thieu


def gan_hook_kho_tep(case: FrappeTestCase) -> None:
	"""Gắn tạm các hook ADR 0037 còn thiếu vào kết quả `frappe.get_hooks` (đường Frappe đọc hook thật: lớp File,
	doc_events, page_renderer) cho tới hết test; không ghi gì vào hooks.py hay cache hook trên redis."""
	goc = frappe.get_hooks
	thieu = _hook_con_thieu(goc)
	if not thieu:
		return

	def get_hooks(hook=None, default="_KEEP_DEFAULT_LIST", app_name=None):
		out = goc(hook, default, app_name)
		if app_name not in (None, "omni_crm"):
			return out
		if hook is None:
			out = frappe._dict(copy.deepcopy(dict(out)))
			for name, them in thieu.items():
				frappe.append_hook(out, name, copy.deepcopy(them))
			return out
		if hook not in thieu:
			return out
		kieu = dict if isinstance(thieu[hook], dict) else list
		tam = {hook: copy.deepcopy(out) if isinstance(out, kieu) else kieu()}
		frappe.append_hook(tam, hook, copy.deepcopy(thieu[hook]))
		return tam[hook]

	def xoa_cache_hook():
		frappe.controllers.get(frappe.local.site, {}).pop("File", None)  # lớp File đã nạp
		frappe.local.doc_events_hooks = None  # frappe.get_doc_hooks() nạp lại

	patcher = mock.patch.object(frappe, "get_hooks", get_hooks)
	patcher.start()
	case.addCleanup(xoa_cache_hook)
	case.addCleanup(patcher.stop)
	xoa_cache_hook()


class KhoCase(FrappeTestCase):
	"""Cấu hình kho trong thư mục tạm, khóa chủ ngẫu nhiên, kho giả."""

	that = False

	def setUp(self):
		frappe.set_user("Administrator")
		gan_hook_kho_tep(self)
		cleanup()
		self.dir = tempfile.mkdtemp(prefix="tm337-")
		self.addCleanup(shutil.rmtree, self.dir, True)
		kek = os.path.join(self.dir, "crm.kek")
		with open(kek, "w") as fh:
			fh.write(base64.b64encode(os.urandom(32)).decode() + "\n")
		conf = os.path.join(self.dir, "crm.conf")
		endpoint = (
			os.environ.get("OMNI_S3_TEST_ENDPOINT", "http://s3.test:9000")
			if self.that
			else "http://s3.test:9000"
		)
		with open(conf, "w") as fh:
			fh.write(
				f"ENDPOINT={endpoint}\nKID=crm-2026-11\nKEK_FILE={kek}\nLOCAL_DIR={self.dir}/may\n"
				"LUU_TRU_ACCESS_KEY=test\nLUU_TRU_SECRET_KEY=test\nFILES_ACCESS_KEY=test\nFILES_SECRET_KEY=test\n"
			)
		old = frappe.local.conf.get("omni_kho_tep_conf")
		frappe.local.conf["omni_kho_tep_conf"] = conf
		self.addCleanup(lambda: frappe.local.conf.update({"omni_kho_tep_conf": old}))
		cau_hinh.xoa_cache()
		self.addCleanup(cau_hinh.xoa_cache)
		self.kho = FakeKho()
		if not self.that:
			for name in ("put", "get", "delete"):
				mock.patch.object(kho, name, side_effect=getattr(self.kho, name)).start()
			self.addCleanup(mock.patch.stopall)
		old_req, old_form = getattr(frappe.local, "request", None), frappe.local.form_dict
		self.addCleanup(lambda: setattr(frappe.local, "request", old_req))
		self.addCleanup(lambda: setattr(frappe.local, "form_dict", old_form))
		self.addCleanup(cleanup)
		self.set(tep_bat=1, luu_bai_bat=1, chi_chuyen_bai_da_duyet=1, giu_ban_ma_tren_may=1)
		ensure_user(SALE, ["Sales Manager"])
		ensure_user(KHAC, ["Marketing User"])

	def set(self, **values):
		frappe.db.set_single_value(SETTINGS, values)
		frappe.db.commit()

	def lead(self) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "CRM Lead",
				"first_name": f"{PREFIX} {frappe.generate_hash(length=5)}",
				"email": f"{frappe.generate_hash(length=6)}@tm337.test",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		return doc.name

	def upload(self, doctype, name, file_name, content, folder="Home/Attachments", private=1, commit=True):
		"""Như `upload_file` của Frappe: ô tải lên CRM/Desk gửi `folder`, tab Messenger/Zalo thì không (folder=None)."""
		form = {"doctype": doctype, "docname": name, "is_private": str(private)}
		if folder is not None:
			form["folder"] = folder
		fake_request("/api/method/upload_file", form=form)
		doc = frappe.get_doc(
			{
				"doctype": "File",
				"attached_to_doctype": doctype,
				"attached_to_name": name,
				"folder": folder or "Home",
				"file_name": f"{PREFIX.lower()}-{frappe.generate_hash(length=4)}-{file_name}",
				"is_private": private,
				"content": content,
			}
		).save(ignore_permissions=True)
		frappe.local.request = None
		if commit:
			frappe.db.commit()
		return doc

	def render_tai(self, url, user):
		"""Như `render` nhưng giữ ?tai=1 (đã đặt trong form_dict)."""
		from frappe.website.path_resolver import PathResolver

		form = frappe.local.form_dict
		frappe.set_user(user)
		fake_request(url + "?tai=1", method="GET", form=dict(form))
		_endpoint, renderer = PathResolver(url.lstrip("/")).resolve()
		res = renderer.render()
		frappe.set_user("Administrator")
		return res

	def rec(self, url):
		return frappe.get_doc(tl.KHO, tl.ma_tu_url(url))

	def render(self, url, user):
		from frappe.website.path_resolver import PathResolver

		frappe.set_user(user)
		fake_request(url, method="GET")
		_endpoint, renderer = PathResolver(url.lstrip("/")).resolve()
		self.assertIsInstance(renderer, tl.KhoTepRenderer)
		res = renderer.render()
		frappe.set_user("Administrator")
		return res


class TestTepLeadDeal(KhoCase):
	def test_tai_len_vao_kho_khong_ghi_dia(self):
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		self.assertTrue(f.file_url.startswith("/kho-tep/kt"), f.file_url)
		self.assertFalse(os.path.exists(frappe.get_site_path("private", "files", f.file_name)))
		rec = self.rec(f.file_url)
		self.assertEqual(
			(rec.ref_doctype, rec.ref_name, rec.tren_minio, rec.ban_tren_may), ("CRM Lead", lead, 1, 1)
		)
		self.assertRegex(rec.object_key, r"^\d{4}/\d{2}/[0-9a-f]{32}$")
		self.assertNotIn("pdf", rec.object_key)
		blob = self.kho.objects[(kho.FILES, rec.object_key)]
		self.assertEqual(blob[:4], b"MYE1")
		self.assertNotIn(b"%PDF", blob)
		with open(os.path.join(self.dir, "may", "crm-files", *rec.object_key.split("/")), "rb") as fh:
			self.assertEqual(fh.read()[:4], b"MYE1")
		self.assertEqual(frappe.get_doc("File", f.name).get_content(), PDF)
		self.assertEqual(rec.loai, "application/pdf")
		deal_lead = self.lead()
		self.assertTrue(self.upload("CRM Lead", deal_lead, "anh.png", PNG).file_url.startswith("/kho-tep/"))

	def test_tab_messenger_va_tai_lieu_khac_khong_doi(self):
		lead = self.lead()
		tab = self.upload(
			"CRM Lead", lead, "gui-khach.pdf", PDF, folder=None
		)  # tab Messenger/Zalo: không có folder
		self.assertTrue(tab.file_url.startswith("/private/files/"), tab.file_url)
		zip_tab = self.upload(
			"CRM Lead", lead, "goi.zip", b"PK\x03\x04xx", folder=None
		)  # tab vẫn nhận ZIP như cũ
		self.assertTrue(zip_tab.file_url.startswith("/private/files/"))
		other = self.upload("Data Import", "khong-co", "du-lieu.csv", b"a,b\n", private=1)
		self.assertTrue(other.file_url.startswith("/private/files/"))
		khong_gan = self.upload(None, None, "x.png", PNG, private=0)
		self.assertTrue(khong_gan.file_url.startswith("/files/"))
		code = frappe.get_doc(
			{
				"doctype": "File",
				"attached_to_doctype": "CRM Lead",
				"attached_to_name": lead,
				"file_name": f"{PREFIX.lower()}-chuyen-tiep.pdf",
				"content": PDF,
				"is_private": 1,
			}
		).insert(ignore_permissions=True)  # tệp do mã tạo (chuyển tiếp Messenger): không có request
		self.assertTrue(code.file_url.startswith("/private/files/"))
		self.set(tep_bat=0)
		off = self.upload("CRM Lead", lead, "tat.pdf", PDF)
		self.assertTrue(off.file_url.startswith("/private/files/"))

	def test_doi_rieng_tu_tep_dia_trung_noi_dung_khong_keo_tep_kho(self):
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		self.assertIsNone(frappe.db.get_value("File", f.name, "content_hash"))
		tab = self.upload(
			"CRM Lead", lead, "cung-noi-dung.pdf", PDF, folder=None
		)  # tệp tab, trên đĩa, trùng nội dung
		doc = frappe.get_doc("File", tab.name)
		doc.is_private = 0
		doc.save(ignore_permissions=True)  # Frappe trỏ mọi File cùng content_hash sang đường mới
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("File", f.name, "file_url"), f.file_url)

	def test_ghi_am_va_anh_dai_dien_o_lai_dia(self):
		lead = self.lead()
		fake_request("/api/method/upload_file", form={"folder": "Home"})
		for name, field in (("ghi-am-20261126-101500.webm", None), (f"{PREFIX.lower()}-avatar.png", "image")):
			doc = frappe.get_doc(
				{
					"doctype": "File",
					"attached_to_doctype": "CRM Lead",
					"attached_to_name": lead,
					"attached_to_field": field,
					"file_name": name,
					"content": PNG if field else b"\x1aE\xdf\xa3",
					"is_private": 1,
				}
			)
			self.assertFalse(tl.la_tep_dinh_kem_lead_deal(doc), name)

	def test_khong_chan_theo_loai_nhung_ghi_muc_canh_bao(self):
		"""Chốt 26/11/2026: mọi loại đều vào kho (mã hóa); chỉ từ chối tệp rỗng. Mức cảnh báo lưu theo tệp."""
		lead = self.lead()
		for name, data, muc in (
			("cai.exe", b"MZ\x90", chinh_sach.CHAY_MA),
			("a.svg", b"<svg/>", chinh_sach.CHAY_MA),
			("a.docm", ooxml(), chinh_sach.CHAY_MA),
			("pdf-js.pdf", pdf_js(), chinh_sach.CHAY_MA),
			("doi-duoi.png", PDF, chinh_sach.CHAY_MA),
			("goi.zip", ooxml(), chinh_sach.CHUA_MA),
			("bao-gia.pdf", PDF, ""),
		):
			f = self.upload("CRM Lead", lead, name, data)
			self.assertTrue(f.file_url.startswith("/kho-tep/"), name)
			rec = self.rec(f.file_url)
			self.assertEqual(rec.canh_bao or "", muc, name)
			if muc == chinh_sach.CHAY_MA:
				self.assertEqual(rec.loai, "application/octet-stream", name)
		with self.assertRaises((frappe.ValidationError, OSError)):  # tệp rỗng: Frappe từ chối như cũ
			self.upload("CRM Lead", lead, "rong.pdf", b"")
		frappe.db.rollback()

	def test_tep_nguy_hiem_co_trang_canh_bao_roi_moi_tai_ve(self):
		"""Người phụ trách chốt 26/11: cho lưu tệp chạy được, html, svg, macro (mã hóa), nhưng chỉ tải về, có cảnh báo."""
		lead = self.lead()
		for name, data in (
			("x.svg", b"<svg onload=alert(1)/>"),
			("cai.exe", b"MZ\x90"),
			("goi.zip", ooxml()),
		):
			url = self.upload("CRM Lead", lead, name, data).file_url
			res = self.render(url, SALE)
			self.assertEqual(res.headers["Content-Type"].split(";")[0], "text/html")
			self.assertIn("mã độc", res.get_data(as_text=True))
			self.assertIn("default-src 'none'", res.headers["Content-Security-Policy"])
			self.assertNotIn(data, res.get_data())
			frappe.local.form_dict = frappe._dict(tai="1")
			res = self.render_tai(url, SALE)
			self.assertEqual(res.get_data(), data)
			if not name.endswith(".zip"):
				self.assertEqual(res.headers["Content-Type"], "application/octet-stream")
			self.assertTrue(res.headers["Content-Disposition"].startswith("attachment;"))
			self.assertEqual(res.headers["Content-Security-Policy"], "sandbox")
			self.assertEqual(res.headers["X-Content-Type-Options"], "nosniff")
			self.assertEqual(self.render_tai(url, KHAC).status_code, 403)

	def test_qua_25_mb(self):
		lead = self.lead()
		old = frappe.local.conf.get("max_file_size")
		frappe.local.conf["max_file_size"] = 60 * 1024 * 1024
		self.addCleanup(lambda: frappe.local.conf.update({"max_file_size": old}))
		with self.assertRaises(frappe.ValidationError) as cm:
			self.upload("CRM Lead", lead, "to.pdf", PDF + b"0" * (25 * 1024 * 1024))
		self.assertIn("25 MB", str(cm.exception))

	def test_mo_tep_kiem_quyen_va_header(self):
		lead = self.lead()
		pdf = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		docx = self.upload("CRM Lead", lead, "hop-dong.docx", ooxml())
		res = self.render(pdf.file_url, "Guest")
		self.assertEqual(res.status_code, 302)
		self.assertTrue(res.headers["Location"].startswith("/login?redirect-to=/kho-tep/"))
		self.assertEqual(self.render(pdf.file_url, KHAC).status_code, 403)
		logs = frappe.db.count("Access Log", {"reference_document": lead, "user": SALE})
		res = self.render(pdf.file_url, SALE)
		self.assertEqual(frappe.db.count("Access Log", {"reference_document": lead, "user": SALE}), logs + 1)
		self.assertEqual(res.status_code, 200)
		self.assertEqual(res.get_data(), PDF)
		self.assertEqual(res.headers["Content-Type"], "application/pdf")
		self.assertEqual(res.headers["Content-Security-Policy"], "sandbox")
		self.assertEqual(res.headers["X-Content-Type-Options"], "nosniff")
		self.assertIn("no-store", res.headers["Cache-Control"])
		self.assertTrue(res.headers["Content-Disposition"].startswith("inline"))
		res = self.render(docx.file_url, SALE)
		self.assertTrue(res.headers["Content-Disposition"].startswith("attachment"))
		self.assertEqual(res.headers["Content-Security-Policy"], "sandbox")
		self.assertEqual(self.render("/kho-tep/kt" + "0" * 32, SALE).status_code, 404)
		self.set(mo_pdf_tren_trinh_duyet=0)
		self.assertTrue(
			self.render(pdf.file_url, SALE).headers["Content-Disposition"].startswith("attachment")
		)

	def test_hong_ban_tren_may_thi_lay_minio_hong_ca_hai_thi_bao_loi(self):
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		rec = self.rec(f.file_url)
		local = os.path.join(self.dir, "may", "crm-files", *rec.object_key.split("/"))
		with open(local, "r+b") as fh:
			fh.seek(-1, 2)
			fh.write(b"\x00")
		self.assertEqual(self.render(f.file_url, SALE).get_data(), PDF)
		with open(local, "rb") as fh:
			self.assertEqual(
				fh.read(), self.kho.objects[(kho.FILES, rec.object_key)], "bản trên máy đã sửa lại"
			)
		blob = bytearray(self.kho.objects[(kho.FILES, rec.object_key)])
		blob[-1] ^= 1
		self.kho.objects[(kho.FILES, rec.object_key)] = bytes(blob)
		with open(local, "wb") as fh:
			fh.write(bytes(blob))
		before = frappe.db.count("Error Log", {"method": ["like", "%không giải mã được%"]})
		res = self.render(f.file_url, SALE)
		self.assertEqual(res.status_code, 503)
		self.assertIn("hỏng", res.get_data(as_text=True))
		self.assertNotIn(b"%PDF", res.get_data())
		self.assertEqual(
			frappe.db.count("Error Log", {"method": ["like", "%không giải mã được%"]}), before + 1
		)
		log = frappe.get_all(
			"Error Log",
			{"method": ["like", "%không giải mã được%"]},
			["error"],
			order_by="creation desc",
			limit=1,
		)[0]
		self.assertIn(rec.object_key, log.error)
		self.assertNotIn(base64.b64encode(cau_hinh.doc().kek).decode(), log.error)

	def test_minio_ngung_luc_tai_len(self):
		lead = self.lead()
		self.kho.down = True
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		rec = self.rec(f.file_url)
		self.assertEqual((rec.tren_minio, rec.ban_tren_may), (0, 1))
		self.assertEqual(self.render(f.file_url, SALE).get_data(), PDF, "vẫn mở được từ bản trên máy")
		self.assertEqual(tl.day_cho()["day"], 0)
		self.kho.down = False
		self.assertEqual(tl.day_cho()["day"], 1)
		self.assertEqual(frappe.db.get_value(tl.KHO, rec.name, "tren_minio"), 1)
		self.assertIn((kho.FILES, rec.object_key), self.kho.objects)
		self.set(giu_ban_ma_tren_may=0)
		self.kho.down = True
		with self.assertRaises(tl.KhoTepLoi):
			self.upload("CRM Lead", lead, "khong-luu-duoc.pdf", PDF)

	def test_xoa_tep_va_ban_chep(self):
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		rec = self.rec(f.file_url)
		frappe.set_user(SALE)
		copy = frappe.get_doc(
			{
				"doctype": "File",
				"file_url": f.file_url,
				"file_name": f.file_name,
				"is_private": 1,
				"attached_to_doctype": "Comment",
				"attached_to_name": "tm337-comment",
				"folder": "Home/Attachments",
			}
		).insert(ignore_permissions=True)  # như crm/api/comment.py chép tệp sang ghi chú
		frappe.set_user("Administrator")
		frappe.db.commit()
		self.assertEqual(copy.file_url, f.file_url)
		self.assertEqual(frappe.get_doc("File", copy.name).get_content(), PDF)
		frappe.delete_doc("File", f.name, ignore_permissions=True)
		frappe.db.commit()
		self.assertEqual(
			frappe.db.get_value(tl.KHO, rec.name, "trang_thai"), tl.DANG_DUNG, "còn bản chép trỏ vào"
		)
		frappe.delete_doc("File", copy.name, ignore_permissions=True)
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value(tl.KHO, rec.name, "trang_thai"), tl.DA_XOA)
		self.assertNotIn((kho.FILES, rec.object_key), self.kho.objects)
		rac = os.path.join(self.dir, "may", "da-xoa", *rec.object_key.split("/"))
		self.assertTrue(os.path.exists(rac))
		self.assertFalse(
			os.path.exists(os.path.join(self.dir, "may", "crm-files", *rec.object_key.split("/")))
		)
		self.assertEqual(tl.don_thung_rac(ngay=30), 0)
		self.assertEqual(tl.don_thung_rac(ngay=-1), 1)
		self.assertEqual(self.render(f.file_url, SALE).status_code, 404)

	def test_khong_tu_tao_file_tro_vao_tep_cua_lead_khac(self):
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		frappe.set_user(KHAC)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{
					"doctype": "File",
					"file_url": f.file_url,
					"file_name": "lay.pdf",
					"is_private": 0,
					"attached_to_doctype": "User",
					"attached_to_name": KHAC,
				}
			).insert(ignore_permissions=True)
		frappe.db.rollback()
		own = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{PREFIX.lower()}-cua-toi.txt",
				"content": b"x",
				"is_private": 1,
			}
		).insert(ignore_permissions=True)
		own.file_url = f.file_url
		with self.assertRaises(frappe.PermissionError):
			own.save(ignore_permissions=True)
		frappe.db.rollback()
		frappe.set_user("Administrator")

	def test_thu_kem_tep_doi_rieng_tu_huy_giao_dich(self):
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "ds.csv", "ma,ten\n1,Bệnh viện Đa khoa\n".encode())
		queue_doc = frappe.get_doc(
			"File", {"name": f.name}
		)  # Email Queue đọc tệp đính kèm bằng get_content()
		self.assertEqual(queue_doc.get_content(), "ma,ten\n1,Bệnh viện Đa khoa\n")
		img = self.upload("CRM Lead", lead, "anh.png", PNG)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("File", img.name).save_file(content=PNG + b"x", overwrite=True)  # như nút Optimize
		frappe.db.rollback()
		pub = frappe.get_doc("File", f.name)
		pub.is_private = 0
		pub.save(ignore_permissions=True)  # nút Make Public của /crm (frappe.client.set_value)
		frappe.db.commit()
		self.assertEqual(frappe.db.get_value("File", f.name, "file_url"), f.file_url)
		self.assertEqual(self.render(f.file_url, "Guest").status_code, 302, "công khai vẫn phải đăng nhập")
		before = set(self.kho.objects)
		g = self.upload("CRM Lead", lead, "huy.pdf", PDF, commit=False)
		key = self.rec(g.file_url).object_key
		frappe.db.rollback()
		self.assertEqual(set(self.kho.objects), before, "hủy giao dịch: object đã ghi bị xóa")
		self.assertFalse(os.path.exists(os.path.join(self.dir, "may", "crm-files", *key.split("/"))))

	def test_chep_bu_va_keo_ve(self):
		lead = self.lead()
		self.set(tep_bat=0)
		cu = self.upload("CRM Lead", lead, "cu.pdf", PDF)
		dung_chung = self.upload("CRM Lead", lead, "dung-chung.png", PNG + b"1")
		frappe.get_doc(
			{
				"doctype": "File",
				"file_url": dung_chung.file_url,
				"file_name": dung_chung.file_name,
				"is_private": 1,
				"attached_to_doctype": ITEM,
				"attached_to_name": "x",
			}
		).insert(ignore_permissions=True)
		zipf = self.upload(
			"CRM Lead", lead, "hong.png", b"GIF89a khong phai png", folder=None
		)  # tab không kiểm loại
		frappe.db.commit()
		self.set(tep_bat=1)
		thu = tl.chep_bu()
		self.assertTrue(thu["chay_thu"])
		self.assertGreaterEqual(thu["se_chuyen"], 1)
		self.assertTrue(cu.file_url.startswith("/private/files/"))
		self.assertEqual(
			frappe.db.get_value("File", cu.name, "file_url"), cu.file_url, "chạy thử không đổi gì"
		)
		that = tl.chep_bu(dry_run=0)
		self.assertGreaterEqual(that["da_chuyen"], 1, that)
		new = frappe.db.get_value("File", cu.name, "file_url")
		self.assertTrue(tl.la_kho(new))
		self.assertFalse(
			os.path.exists(frappe.get_site_path("private", "files", cu.file_url.rsplit("/", 1)[-1]))
		)
		self.assertEqual(frappe.get_doc("File", cu.name).get_content(), PDF)
		self.assertTrue(
			frappe.db.get_value("File", dung_chung.name, "file_url").startswith("/private/files/")
		)
		self.assertGreaterEqual(that["bo_qua"].get("dùng chung với tài liệu khác", 0), 1)
		hong = frappe.db.get_value(
			"File", zipf.name, "file_url"
		)  # không chặn theo loại: vẫn vào kho, có cảnh báo
		self.assertTrue(tl.la_kho(hong))
		self.assertEqual(self.rec(hong).canh_bao, chinh_sach.CHAY_MA)
		with self.assertRaises(frappe.ValidationError):
			tl.keo_ve(dry_run=0)  # phải tắt tep_bat trước
		self.set(tep_bat=0)
		self.assertGreaterEqual(tl.keo_ve()["tong"], 1)
		res = tl.keo_ve(dry_run=0)
		self.assertGreaterEqual(res["da_keo"], 1, res)
		back = frappe.db.get_value("File", cu.name, ["file_url", "is_private"], as_dict=True)
		self.assertTrue(back.file_url.startswith("/private/files/"))
		with open(frappe.get_site_path("private", "files", back.file_url.rsplit("/", 1)[-1]), "rb") as fh:
			self.assertEqual(fh.read(), PDF)

	def test_frappe_15_co_hook_ghi_xoa_khong_co_hook_doc(self):
		"""Điều kiện của thiết kế: Frappe v15 gọi write_file / delete_file_data_content nhưng get_content đọc thẳng đĩa."""
		import inspect

		from frappe.core.doctype.file.file import File

		self.assertIn('get_hook_method("write_file")', inspect.getsource(File.save_file))
		self.assertIn(
			'get_hook_method("delete_file_data_content")', inspect.getsource(File.delete_file_data_content)
		)
		self.assertIn("open(file_path", inspect.getsource(File.get_content))
		from omni_crm.kho_tep.tep_file import OmniKhoFile

		self.assertIsInstance(frappe.get_doc({"doctype": "File"}), OmniKhoFile)


class LuuBaiCase(KhoCase):
	def item(self, media=None, video=None, caption="Miyano giới thiệu SPD cho phòng khám") -> str:
		camp = frappe.get_doc(
			{
				"doctype": "Omni Campaign",
				"campaign_name": f"{PREFIX} {frappe.generate_hash(length=6)}",
				"platform": "Đa kênh",
				"status": "Đang chạy",
			}
		).insert(ignore_permissions=True)
		doc = frappe.get_doc(
			{
				"doctype": ITEM,
				"campaign": camp.name,
				"title": f"{PREFIX} bài thử",
				"caption": caption,
				"media": media,
				"video": video,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		return doc.name

	def file(self, ext=".png", content=None, private=0) -> frappe._dict:
		doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{PREFIX.lower()}-{frappe.generate_hash(length=6)}{ext}",
				"content": content or (PNG + frappe.generate_hash(length=8).encode()),
				"is_private": private,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		return doc

	def target(self, item, status=rules.T_SUCCESS, post_id="571684352685074_1221", fmt="fb_photo"):
		ch = frappe.db.get_value("Omni Channel", {"channel_name": f"{PREFIX}-page"}, "name")
		if not ch:
			ch = (
				frappe.get_doc(
					{
						"doctype": "Omni Channel",
						"channel_name": f"{PREFIX}-page",
						"channel_type": "Meta Lead Ads",
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		t = frappe.get_doc(
			{
				"doctype": TARGET,
				"content_item": item,
				"platform": rules.FACEBOOK,
				"channel_account": ch,
				"post_format": fmt,
				"scheduled_at": add_to_date(now_datetime(), minutes=30),
			}
		).insert(ignore_permissions=True)
		vals = {"status": status}
		if status == rules.T_SUCCESS:
			vals.update(
				external_post_id=post_id,
				permalink="https://www.facebook.com/571684352685074/posts/1221",
				published_at=now_datetime(),
			)
		frappe.db.set_value(TARGET, t.name, vals)
		frappe.db.commit()
		return t.name

	def archives(self, item):
		return frappe.get_all(
			luu_bai.ARCHIVE,
			{"content_item": item},
			["name", "phien_ban", "trang_thai", "object_key"],
			order_by="phien_ban asc",
		)


class TestLuuBai(LuuBaiCase):
	def test_bai_nhap_va_che_do_thu_khong_luu(self):
		item = self.item()
		self.assertIsNone(luu_bai.luu_bai(item))
		self.target(item, status=rules.T_SCHEDULED)
		self.assertIsNone(luu_bai.luu_bai(item))
		self.target(item, post_id=f"dryrun-{PREFIX}")  # Chế độ thử: "Đăng thành công" giả
		self.assertIsNone(luu_bai.luu_bai(item))
		self.target(item, fmt="fb_link", post_id="571684352685074_1300")
		self.assertTrue(luu_bai.luu_bai(item))
		self.assertEqual(len(self.archives(item)), 1)
		data = luu_bai.doc_ban_luu(self.archives(item)[0].name)
		self.assertEqual(
			[t["ma_bai_tren_nen_tang"] for t in data["dang_tren"]],
			["571684352685074_1300"],
			"không có bài thử",
		)
		self.assertEqual(luu_bai.quet()["luu"], 0)

	def test_luu_bai_da_dang_ma_hoa_va_mo_lai(self):
		img = self.file()
		vid = self.file(".mp4", b"\x00\x00\x00\x20ftypisom" + os.urandom(64))
		item = self.item(media=img.file_url, video=vid.file_url)
		self.target(item)
		name = luu_bai.luu_bai(item)
		a = frappe.get_doc(luu_bai.ARCHIVE, name)
		self.assertEqual((a.phien_ban, a.trang_thai, a.so_tep), (1, luu_bai.DA_LUU, 2))
		self.assertRegex(a.object_key, r"^\d{4}/\d{2}/[0-9a-f]{32}$")
		blob = self.kho.objects[(kho.LUU_TRU, a.object_key)]
		self.assertEqual(blob[:4], b"MYE1")
		self.assertNotIn(b"Miyano", blob)
		data = luu_bai.doc_ban_luu(name)
		self.assertEqual(data["bai"]["noi_dung"], "Miyano giới thiệu SPD cho phòng khám")
		self.assertEqual(data["dang_tren"][0]["ma_bai_tren_nen_tang"], "571684352685074_1221")
		self.assertTrue(data["dang_tren"][0]["link"].startswith("https://"))
		self.assertEqual({t["vai_tro"] for t in data["tep"]}, {"anh_chinh", "video"})
		for t in data["tep"]:
			b = self.kho.objects[(kho.LUU_TRU, t["khoa_object"])]
			self.assertEqual(b[:4], b"MYE1")
		img_row = next(t for t in data["tep"] if t["vai_tro"] == "anh_chinh")
		self.assertTrue(
			kho.giai_ma(
				self.kho.objects[(kho.LUU_TRU, img_row["khoa_object"])], img_row["khoa_object"]
			).startswith(PNG)
		)
		from omni_crm.kho_tep import api

		frappe.set_user(KHAC)  # Marketing User đọc được bản lưu
		out = api.xem_ban_luu(name)
		self.assertTrue(out["khop_csdl"])
		res = api.tai_tep_ban_luu(name, 0)
		self.assertTrue(res.get_data().startswith(PNG))
		self.assertEqual(res.headers["Content-Security-Policy"], "sandbox")
		frappe.set_user(SALE)  # Sales Manager không có vai trò marketing: không đọc được
		with self.assertRaises(frappe.PermissionError):
			api.xem_ban_luu(name)
		frappe.set_user("Administrator")

	def test_sua_sau_khi_dang_them_phien_ban(self):
		img = self.file()
		item = self.item(media=img.file_url)
		t1 = self.target(item)
		v1 = luu_bai.luu_bai(item)
		self.assertIsNone(luu_bai.luu_bai(item), "không đổi gì: không thêm phiên bản")
		frappe.db.set_value(TARGET, t1, {"reach": 50, "likes": 3, "insights_synced_at": now_datetime()})
		self.assertIsNone(luu_bai.luu_bai(item), "số liệu đổi: không thêm phiên bản")
		frappe.db.set_value(ITEM, item, "caption", "Nội dung đã sửa sau khi đăng")
		v2 = luu_bai.luu_bai(item)
		self.assertNotEqual(v1, v2)
		rows = self.archives(item)
		self.assertEqual([r.phien_ban for r in rows], [1, 2])
		self.assertEqual(luu_bai.doc_ban_luu(v2)["bai"]["noi_dung"], "Nội dung đã sửa sau khi đăng")
		self.assertEqual(luu_bai.doc_ban_luu(v1)["bai"]["noi_dung"], "Miyano giới thiệu SPD cho phòng khám")
		k1 = frappe.get_doc(luu_bai.ARCHIVE, v1).tep[0].object_key
		self.assertEqual(
			frappe.get_doc(luu_bai.ARCHIVE, v2).tep[0].object_key, k1, "ảnh không đổi: dùng lại bản mã cũ"
		)
		self.target(item, post_id="571684352685074_1222")  # đăng thêm một nền tảng
		self.assertEqual(luu_bai.quet()["luu"], 1)
		self.assertEqual(len(self.archives(item)), 3)

	def test_minio_ngung_thi_cho_luu_va_quet_luu_lai(self):
		item = self.item(media=self.file().file_url)
		self.target(item)
		self.kho.down = True
		name = luu_bai.luu_bai(item)
		self.assertEqual(frappe.db.get_value(luu_bai.ARCHIVE, name, "trang_thai"), luu_bai.CHO_LUU)
		self.kho.down = False
		self.assertEqual(luu_bai.quet()["luu"], 1)
		self.assertEqual(frappe.db.get_value(luu_bai.ARCHIVE, name, "trang_thai"), luu_bai.DA_LUU)
		self.assertEqual(len(self.archives(item)), 1)

	def test_tep_qua_lon_bo_qua_svg_van_luu_co_canh_bao(self):
		svg = self.file(".svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>")
		item = self.item(media=svg.file_url)
		frappe.db.set_value("File", svg.name, "file_size", 30 * 1024 * 1024)
		big = self.file(".mp4", b"\x00\x00\x00\x20ftypisom" + os.urandom(16))
		frappe.db.set_value(ITEM, item, "video", big.file_url)
		frappe.db.set_value("File", big.name, "file_size", 30 * 1024 * 1024)
		frappe.db.set_value("File", svg.name, "file_size", 100)
		self.target(item)
		data = luu_bai.doc_ban_luu(luu_bai.luu_bai(item))
		by = {t["vai_tro"]: t for t in data["tep"]}
		self.assertEqual(by["anh_chinh"]["trang_thai"], "Đã lưu")  # chốt 26/11: không chặn theo loại
		self.assertEqual(by["anh_chinh"]["canh_bao"], chinh_sach.CHAY_MA)
		self.assertEqual(by["video"]["trang_thai"], "Bỏ qua")
		self.assertIn("25 MB", by["video"]["ly_do"])

	def test_hook_xep_hang_va_chep_bu(self):
		item = self.item()
		self.target(item)
		with mock.patch.object(frappe, "enqueue") as enq:
			doc = frappe.get_doc(ITEM, item)
			doc.flags.status_via_rules = True
			doc.status = rules.I_PUBLISHED
			doc.save(ignore_permissions=True)
		self.assertTrue(
			any(c.args and c.args[0] == "omni_crm.kho_tep.luu_bai.luu_bai" for c in enq.call_args_list)
		)
		thu = luu_bai.chep_bu()
		self.assertIn(item, thu["bai"])
		self.assertEqual(self.archives(item), [])
		luu_bai.chep_bu(dry_run=0)
		self.assertEqual(len(self.archives(item)), 1)
		self.assertEqual(frappe.db.get_value(luu_bai.ARCHIVE, {"content_item": item}, "ly_do"), "Chép bù")
		self.set(luu_bai_bat=0)
		self.assertIsNone(luu_bai.luu_bai(self.item()))

	def test_job_luu_bai_chay_bang_guest(self):
		"""Job nền luu_bai (sổ enqueue ở test_job_users) chạy được cả bằng Guest, như worker RQ không đăng nhập."""
		item = self.item(media=self.file().file_url)
		self.target(item)
		frappe.set_user("Guest")
		try:
			name = luu_bai.luu_bai(item)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(luu_bai.ARCHIVE, name, "trang_thai"), luu_bai.DA_LUU)
		key = frappe.db.get_value(luu_bai.ARCHIVE, name, "object_key")
		self.assertEqual(self.kho.objects[(kho.LUU_TRU, key)][:4], b"MYE1")


class TestChiBaiDaDuyet(LuuBaiCase):
	"""Sửa ADR 0033 (câu 8): bài nháp không đưa ảnh lên crm-media, duyệt (lên lịch) thì mới đưa."""

	def setUp(self):
		super().setUp()
		from omni_crm.tests.test_v3_33_media_storage import FakeS3, configure

		configure()  # bật kho ảnh S3 giả; hàm này đặt chi_chuyen_bai_da_duyet = 0 cho test cũ
		self.set(chi_chuyen_bai_da_duyet=1)
		self.s3 = FakeS3()
		for name, fn in (
			("put_object", self.s3.put),
			("get_object", self.s3.get),
			("delete_object", self.s3.delete),
		):
			mock.patch.object(s3_media, name, side_effect=fn).start()

	def test_nhap_giu_tren_may_duyet_thi_chuyen(self):
		from omni_crm.marketing import approval

		img = self.file()
		item = self.item(media=img.file_url)
		self.assertTrue(
			frappe.db.get_value(ITEM, item, "media").startswith("/files/"), "bài nháp: ảnh ở lại máy CRM"
		)
		s3_media.push_pending()
		self.assertTrue(frappe.db.get_value(ITEM, item, "media").startswith("/files/"))
		counts = s3_media.pending_count()
		self.assertGreaterEqual(counts["held_not_approved"], 1)
		doc = frappe.get_doc(ITEM, item)
		approval._set_item_status(doc, rules.I_SCHEDULED)
		frappe.db.commit()
		self.assertTrue(
			s3_media.is_public_url(frappe.db.get_value(ITEM, item, "media")), "đã duyệt: ảnh lên crm-media"
		)
		self.set(chi_chuyen_bai_da_duyet=0)
		item2 = self.item(media=self.file().file_url)
		self.assertTrue(
			s3_media.is_public_url(frappe.db.get_value(ITEM, item2, "media")), "tắt công tắc: như cũ"
		)


@__import__("unittest").skipUnless(os.environ.get("OMNI_S3_TEST_ENDPOINT"), "cần OMNI_S3_TEST_ENDPOINT")
class TestKhoThat(LuuBaiCase):
	"""boto3 thật (moto_server hoặc MinIO thử) với hai bucket crm-luu-tru, crm-files."""

	that = True

	def test_hai_bucket_that(self):
		from omni_crm.kho_tep import api

		self.assertTrue(api.kiem_kho()["ok"])
		lead = self.lead()
		f = self.upload("CRM Lead", lead, "bao-gia.pdf", PDF)
		rec = self.rec(f.file_url)
		self.assertEqual(kho.get(kho.FILES, rec.object_key)[:4], b"MYE1")
		self.assertEqual(self.render(f.file_url, SALE).get_data(), PDF)
		item = self.item(media=self.file().file_url)
		self.target(item)
		name = luu_bai.luu_bai(item)
		key = frappe.db.get_value(luu_bai.ARCHIVE, name, "object_key")
		self.assertEqual(kho.get(kho.LUU_TRU, key)[:4], b"MYE1")
		self.assertEqual(luu_bai.doc_ban_luu(name)["bai"]["tieu_de"], f"{PREFIX} bài thử")
		with self.assertRaises(kho.KhoLoi):
			kho.get(kho.FILES, key)  # bản lưu bài không nằm trong crm-files
		frappe.delete_doc("File", f.name, ignore_permissions=True)
		frappe.db.commit()
		with self.assertRaises(kho.KhoLoi):
			kho.get(kho.FILES, rec.object_key)
