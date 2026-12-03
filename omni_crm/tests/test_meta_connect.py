"""Nút "Connect Facebook Page" (ADR 0028): state một lần gắn người dùng, đổi code, liệt kê Page không lộ token,
đăng ký webhook giữ trường đang có (leadgen), không đổi Page đã gắn, quyền Omni Admin, sandbox. Không gọi mạng.
Dữ liệu commit thật nên dọn thủ công (tiền tố TD28)."""

from unittest import mock
from urllib.parse import parse_qs, urlsplit

import frappe
from frappe.tests.utils import FrappeTestCase

from omni_crm.api import meta_connect as api
from omni_crm.channels.meta_messenger import connect
from omni_crm.channels.meta_messenger.client import MessengerError

CH = "TD28 messenger"
PAGE, OTHER_PAGE, APP = "571684352685074", "100000000000001", "1012569668539635"
SECRET, CONFIG = "td28-app-secret", "td28-config"


class Resp:
	def __init__(self, status, data):
		self.status_code, self._data = status, data

	def json(self):
		return self._data


def cleanup():
	frappe.db.rollback()
	frappe.set_user("Administrator")
	if frappe.db.exists("Omni Channel", CH):
		frappe.delete_doc("Omni Channel", CH, force=True, ignore_permissions=True, delete_permanently=True)
	frappe.db.commit()


def make_channel(**kw):
	values = {
		"doctype": "Omni Channel",
		"channel_name": CH,
		"channel_type": "Meta Messenger",
		"enabled": 0,
		"meta_app_id": APP,
		"meta_app_secret": SECRET,
		"meta_login_config_id": CONFIG,
	}
	values.update(kw)
	frappe.get_doc(values).insert(ignore_permissions=True)
	frappe.db.commit()


def state_of(url):
	return parse_qs(urlsplit(url).query)["state"][0]


class Graph:
	"""Giả lập Graph cho `requests.request`: ghi lại mọi lời gọi, trả theo (method, đường dẫn)."""

	def __init__(self, before=None, after=None, pages=None, grants=None, page_error=None, post_error=None):
		self.calls = []
		self.before = before if before is not None else ["leadgen", "feed"]
		self.after = after
		default = [{"id": PAGE, "name": "Miyano Viet Nam", "access_token": "PAGE-FROM-LIST"}]
		self.pages = default if pages is None else pages
		self.grants = grants  # phần "data" của /debug_token; None: Meta báo lỗi
		self.page_error = page_error  # mã lỗi Graph khi đọc thẳng GET /{PAGE}
		self.post_error = post_error  # phần "error" của Graph khi POST subscribed_apps
		self.subscribed = None

	def __call__(self, method, url, params=None, timeout=None, **kw):
		path = "/" + url.split("/", 4)[4]
		self.calls.append((method, path, dict(params or {})))
		if path == "/me/accounts":
			return Resp(200, {"data": self.pages})
		if path == "/debug_token" and self.grants is not None:
			return Resp(200, {"data": self.grants})
		if path == f"/{PAGE}" and method == "GET":
			if self.page_error:
				return Resp(400, {"error": {"code": self.page_error, "message": "no"}})
			return Resp(200, {"id": PAGE, "name": "Miyano Viet Nam", "access_token": "PAGETOK"})
		if path == f"/{PAGE}/subscribed_apps" and method == "POST":
			if self.post_error:
				return Resp(400, {"error": self.post_error})
			self.subscribed = params["subscribed_fields"].split(",")
			return Resp(200, {"success": True})
		if path == f"/{PAGE}/subscribed_apps":
			fields = self.before if self.subscribed is None else (self.after or self.subscribed)
			return Resp(
				200,
				{
					"data": [
						{"id": "999", "subscribed_fields": ["x"]},
						{"id": APP, "subscribed_fields": fields},
					]
				},
			)
		return Resp(404, {"error": {"code": 100}})


class TestMetaConnect(FrappeTestCase):
	def setUp(self):
		cleanup()
		self.addCleanup(cleanup)
		make_channel()
		patcher = mock.patch.object(connect.flags, "sandbox", return_value=False)
		patcher.start()
		self.addCleanup(patcher.stop)

	def login(self, code_status=200, code_data=None):
		"""start -> callback; trả (state, session)."""
		state = state_of(connect.start_url(CH))
		data = {"access_token": "USERTOK", "token_type": "bearer"} if code_data is None else code_data
		with mock.patch.object(connect.requests, "get", return_value=Resp(code_status, data)) as get:
			channel, session = connect.complete("CODE", state)
		self.assertEqual(channel, CH)
		self.exchange_params = get.call_args.kwargs["params"]
		return state, session

	def test_start_url_mo_hop_thoai_theo_cau_hinh(self):
		url = connect.start_url(CH)
		parts = urlsplit(url)
		q = {k: v[0] for k, v in parse_qs(parts.query).items()}
		self.assertEqual(parts.netloc, "www.facebook.com")
		self.assertTrue(parts.path.endswith("/dialog/oauth"))
		self.assertEqual((q["client_id"], q["config_id"], q["response_type"]), (APP, CONFIG, "code"))
		self.assertTrue(q["redirect_uri"].endswith("/api/method/omni_crm.api.meta_connect.callback"))
		self.assertNotIn(SECRET, url)
		info = frappe.cache().get_value(connect._state_key(q["state"]), expires=True)
		self.assertEqual(info, {"channel": CH, "user": "Administrator"})

	def test_thieu_cau_hinh_bao_dung_o(self):
		frappe.db.set_value("Omni Channel", CH, "meta_login_config_id", "")
		with self.assertRaises(frappe.ValidationError) as cm:
			connect.start_url(CH)
		self.assertIn("Facebook Login configuration ID", str(cm.exception))

	def test_kenh_khac_loai_bi_tu_choi(self):
		frappe.db.set_value("Omni Channel", CH, "channel_type", "Meta Lead Ads")
		with self.assertRaises(frappe.ValidationError):
			connect.start_url(CH)

	def test_sandbox_khong_mo_hop_thoai(self):
		with (
			mock.patch.object(connect.flags, "sandbox", return_value=True),
			self.assertRaises(frappe.ValidationError),
		):
			connect.start_url(CH)

	def test_chi_omni_admin(self):
		with mock.patch.object(connect.frappe, "get_roles", return_value=["System Manager"]):
			for call in (
				lambda: connect.start_url(CH),
				lambda: connect.complete("CODE", "x"),
				lambda: connect.list_pages("x"),
				lambda: connect.subscribe("x", PAGE),
			):
				with self.assertRaises(frappe.PermissionError):
					call()

	def test_doi_code_lay_token_va_state_chi_dung_mot_lan(self):
		state, session = self.login()
		self.assertEqual(self.exchange_params["client_secret"], SECRET)
		self.assertEqual(self.exchange_params["code"], "CODE")
		info = frappe.cache().get_value(connect._session_key(session), expires=True)
		self.assertEqual((info["channel"], info["token"]), (CH, "USERTOK"))
		with self.assertRaises(frappe.PermissionError):
			connect.complete("CODE", state)

	def test_state_cua_nguoi_khac_bi_tu_choi(self):
		state = state_of(connect.start_url(CH))
		with (
			mock.patch.dict(frappe.session, {"user": "td28.other@example.com"}),
			mock.patch.object(connect.frappe, "get_roles", return_value=["Omni Admin"]),
			mock.patch.object(connect.requests, "get") as get,
			self.assertRaises(frappe.PermissionError),
		):
			connect.complete("CODE", state)
		get.assert_not_called()

	def test_meta_tu_choi_code_khong_lo_bi_mat(self):
		state = state_of(connect.start_url(CH))
		bad = Resp(400, {"error": {"code": 100, "message": f"bad code for {SECRET}"}})
		with (
			mock.patch.object(connect.requests, "get", return_value=bad),
			self.assertRaises(MessengerError) as cm,
		):
			connect.complete("CODE", state)
		self.assertIn("100", cm.exception.message_vi)
		self.assertNotIn(SECRET, cm.exception.message_vi)

	def test_huy_hop_thoai(self):
		state = state_of(connect.start_url(CH))
		self.assertEqual(connect.cancel(state), CH)
		self.assertIsNone(connect.cancel(state))
		self.assertIsNone(connect.cancel(None))

	def test_danh_sach_page_khong_tra_token(self):
		_state, session = self.login()
		graph = Graph()
		with mock.patch("requests.request", side_effect=graph):
			out = connect.list_pages(session)
		self.assertEqual(out["pages"], [{"id": PAGE, "name": "Miyano Viet Nam"}])
		self.assertNotIn("PAGE-FROM-LIST", str(out))
		self.assertEqual(graph.calls[0][:2], ("GET", "/me/accounts"))
		self.assertEqual(graph.calls[0][2]["access_token"], "USERTOK")

	def test_me_accounts_rong_doc_thang_page_da_tick(self):
		# Page thuộc Business Portfolio: /me/accounts rỗng nhưng token mang Page đã tick (yhct 22/11/2026)
		_state, session = self.login()
		grants = {
			"scopes": ["pages_show_list", "pages_manage_metadata", "pages_messaging", "public_profile"],
			"granular_scopes": [
				{"scope": "pages_show_list", "target_ids": [PAGE]},
				{"scope": "pages_messaging", "target_ids": [PAGE]},
			],
		}
		graph = Graph(pages=[], grants=grants)
		with mock.patch("requests.request", side_effect=graph):
			out = connect.list_pages(session)
		self.assertEqual(out["pages"], [{"id": PAGE, "name": "Miyano Viet Nam"}])
		self.assertNotIn("details", out)
		self.assertNotIn("PAGETOK", str(out))
		self.assertNotIn(SECRET, str(out))
		debug = [c for c in graph.calls if c[1] == "/debug_token"]
		self.assertEqual(debug[0][2]["input_token"], "USERTOK")
		self.assertEqual(debug[0][2]["access_token"], f"{APP}|{SECRET}")
		self.assertEqual([c[:2] for c in graph.calls].count(("GET", f"/{PAGE}")), 1)

	def test_khong_doc_duoc_page_bao_chi_tiet(self):
		_state, session = self.login()
		grants = {
			"scopes": ["pages_show_list"],
			"granular_scopes": [{"scope": "pages_show_list", "target_ids": [PAGE]}],
		}
		graph = Graph(pages=[], grants=grants, page_error=10)
		with mock.patch("requests.request", side_effect=graph):
			out = connect.list_pages(session)
		self.assertEqual(out["pages"], [])
		self.assertIn("pages_show_list", out["details"])
		self.assertIn(f"{PAGE} (10)", out["details"])
		self.assertNotIn("USERTOK", str(out))
		self.assertNotIn(SECRET, str(out))

	def test_debug_token_loi_van_doc_page_dang_gan(self):
		# Meta bỏ target_ids (chọn mọi Page) hoặc debug_token lỗi: vẫn thử Page đang gắn với kênh
		frappe.db.set_value("Omni Channel", CH, "meta_page_id", PAGE)
		_state, session = self.login()
		graph = Graph(pages=[{"id": OTHER_PAGE, "name": "Khac"}])
		with mock.patch("requests.request", side_effect=graph):
			out = connect.list_pages(session)
		self.assertEqual([p["id"] for p in out["pages"]], [OTHER_PAGE, PAGE])
		self.assertEqual(out["current_page_id"], PAGE)

	def test_me_accounts_du_thi_khong_goi_them(self):
		frappe.db.set_value("Omni Channel", CH, "meta_page_id", PAGE)
		_state, session = self.login()
		graph = Graph()
		with mock.patch("requests.request", side_effect=graph):
			out = connect.list_pages(session)
		self.assertEqual([p["id"] for p in out["pages"]], [PAGE])
		self.assertEqual([c[1] for c in graph.calls], ["/me/accounts"])

	def test_dang_ky_giu_truong_dang_co_va_luu_ket_qua(self):
		_state, session = self.login()
		graph = Graph(before=["leadgen", "feed"])
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		post = [c for c in graph.calls if c[0] == "POST"]
		self.assertEqual(len(post), 1)
		# token Page lấy từ /me/accounts, không đọc thẳng /{PAGE}
		self.assertEqual(post[0][2]["access_token"], "PAGE-FROM-LIST")
		self.assertNotIn(("GET", f"/{PAGE}"), [c[:2] for c in graph.calls])
		self.assertEqual(graph.subscribed[:2], ["leadgen", "feed"])
		self.assertTrue(set(connect.PAGE_FIELDS) <= set(graph.subscribed))
		self.assertEqual(len(graph.subscribed), len(set(graph.subscribed)))
		self.assertEqual((out["page_id"], out["page_name"], out["missing"]), (PAGE, "Miyano Viet Nam", []))
		doc = frappe.get_doc("Omni Channel", CH)
		self.assertEqual(
			(doc.meta_page_id, doc.meta_page_name, doc.meta_connected_by),
			(PAGE, "Miyano Viet Nam", "Administrator"),
		)
		self.assertIn("leadgen", doc.meta_subscribed_fields)
		self.assertTrue(doc.meta_connected_at)
		# token Page của luồng này không thay token System User đang vận hành
		self.assertFalse(doc.get_password("meta_page_access_token", raise_exception=False))
		# phiên đã dùng xong
		self.assertIsNone(frappe.cache().get_value(connect._session_key(session), expires=True))

	def test_dang_ky_doc_thang_page_khi_me_accounts_thieu(self):
		_state, session = self.login()
		graph = Graph(pages=[])
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		post = [c for c in graph.calls if c[0] == "POST"]
		self.assertEqual(post[0][2]["access_token"], "PAGETOK")
		self.assertEqual(out["page_name"], "Miyano Viet Nam")

	def test_dang_ky_loi_bao_dung_buoc_va_cau_loi_graph(self):
		_state, session = self.login()
		leak = "EAAB" + "x" * 60
		graph = Graph(
			post_error={"code": 100, "error_subcode": 33, "message": f"Unsupported post request {leak}"}
		)
		with (
			mock.patch("requests.request", side_effect=graph),
			self.assertRaises(frappe.ValidationError) as cm,
		):
			connect.subscribe(session, PAGE)
		text = str(cm.exception)
		self.assertIn("subscribe the Page to webhook fields", text)
		self.assertIn("100", text)
		self.assertIn("33", text)
		self.assertIn("Unsupported post request", text)
		self.assertNotIn(leak, text)
		self.assertNotIn("USERTOK", text)
		self.assertNotIn("PAGE-FROM-LIST", text)
		self.assertNotIn("người nhận", text)
		# lỗi thì không ghi gì lên kênh
		self.assertFalse(frappe.db.get_value("Omni Channel", CH, "meta_connected_at"))

	def test_page_da_du_truong_thi_khong_gui(self):
		# yhct 23/11/2026: Page đã có đủ 7 trường; gửi lại bị Meta từ chối vì leadgen cần leads_retrieval
		_state, session = self.login()
		graph = Graph(before=[*connect.PAGE_FIELDS, "feed"])
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		self.assertEqual([c for c in graph.calls if c[0] == "POST"], [])
		self.assertEqual(out["missing"], [])
		self.assertEqual(out["fields"], [*connect.PAGE_FIELDS, "feed"])
		doc = frappe.get_doc("Omni Channel", CH)
		self.assertEqual(doc.meta_page_id, PAGE)
		self.assertIn("leadgen", doc.meta_subscribed_fields)

	def test_thieu_leadgen_khong_co_leads_retrieval(self):
		_state, session = self.login()
		graph = Graph(before=["messages"], grants={"scopes": ["pages_manage_metadata"]})
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		self.assertNotIn("leadgen", graph.subscribed)
		self.assertNotIn("feed", graph.subscribed)  # ADR 0038: feed cũng cần quyền riêng
		self.assertTrue(set(connect.PAGE_FIELDS) - {"leadgen", "feed"} <= set(graph.subscribed))
		self.assertEqual(out["missing"], ["leadgen", "feed"])

	def test_thieu_leadgen_co_leads_retrieval(self):
		_state, session = self.login()
		graph = Graph(before=["messages"], grants={"scopes": ["pages_manage_metadata", "leads_retrieval"]})
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		self.assertIn("leadgen", graph.subscribed)
		self.assertEqual(out["missing"], ["feed"])  # cấu hình đợt 1 không xin pages_read_user_content

	def test_feed_chi_khi_co_pages_read_user_content(self):
		"""ADR 0038: cấu hình đăng nhập đợt 2 (có pages_read_user_content) thì Page được đăng ký thêm `feed`."""
		_state, session = self.login()
		scopes = ["pages_manage_metadata", "leads_retrieval", "pages_read_user_content"]
		graph = Graph(before=["messages"], grants={"scopes": scopes})
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		self.assertIn("feed", graph.subscribed)
		self.assertEqual(out["missing"], [])

	def test_chi_thieu_leadgen_va_khong_co_quyen_thi_khong_gui(self):
		_state, session = self.login()
		before = [f for f in connect.PAGE_FIELDS if f != "leadgen"]
		graph = Graph(before=before, grants={"scopes": ["pages_manage_metadata"]})
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		self.assertEqual([c for c in graph.calls if c[0] == "POST"], [])
		self.assertEqual(out["missing"], ["leadgen"])

	def test_bao_truong_meta_khong_nhan(self):
		_state, session = self.login()
		graph = Graph(before=[], after=["messages"])
		with mock.patch("requests.request", side_effect=graph):
			out = connect.subscribe(session, PAGE)
		self.assertIn("leadgen", out["missing"])
		self.assertEqual(out["fields"], ["messages"])

	def test_khong_doi_sang_page_khac(self):
		frappe.db.set_value("Omni Channel", CH, "meta_page_id", PAGE)
		_state, session = self.login()
		graph = Graph()
		with mock.patch("requests.request", side_effect=graph), self.assertRaises(frappe.ValidationError):
			connect.subscribe(session, OTHER_PAGE)
		self.assertEqual(graph.calls, [])

	def test_page_id_sai_dang(self):
		_state, session = self.login()
		with self.assertRaises(frappe.ValidationError):
			connect.subscribe(session, "1/../me")

	def test_api_callback_chuyen_ve_form(self):
		state = state_of(connect.start_url(CH))
		with mock.patch.object(connect.requests, "get", return_value=Resp(200, {"access_token": "USERTOK"})):
			api.callback(code="CODE", state=state)
		location = frappe.local.response["location"]
		self.assertIn("/app/omni-channel/TD28%20messenger?fb_connect=", location)
		self.assertNotIn("USERTOK", location)

	def test_ghi_de_url_callback_qua_site_config(self):
		fixed = "https://yhct.miyano.com.vn/api/method/omni_crm.api.meta_connect.callback"
		with mock.patch.dict(frappe.conf, {connect.REDIRECT_CONF: fixed}):
			q = parse_qs(urlsplit(connect.start_url(CH)).query)
			self.assertEqual(q["redirect_uri"], [fixed])
			_state, _session = self.login()
		self.assertEqual(self.exchange_params["redirect_uri"], fixed)

	def test_api_callback_khi_huy(self):
		state = state_of(connect.start_url(CH))
		api.callback(state=state, error="access_denied", error_reason="user_denied")
		self.assertTrue(frappe.local.response["location"].endswith("?fb_connect_error=access_denied"))
		with self.assertRaises(frappe.PermissionError):
			api.callback(state=state, error="access_denied")
