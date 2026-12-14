"""Hook has_permission của omni_crm theo cách hiểu của Frappe 16 (ERP chạy Frappe 16.65.0 từ 11/12/2026).

Frappe 16 đổi has_controller_permissions: hook trả giá trị "falsy" là TỪ CHỐI, kể cả None (Frappe 15 coi None là
"không ý kiến"). Ba hook trong omni_crm/permissions.py từng trả None cho nhóm toàn quyền (Omni Admin, System Manager),
nên trên ERP chính nhóm này bị chặn mở Omni Inbound/Outbound Message, Identity, Care Log, Duplicate Candidate…
(đo trên ERP 14/12/2026). Bench thử chạy Frappe 15: test thay has_controller_permissions bằng bản nguyên văn của
v16.65.0. Thêm một test đọc mã: không hook has_permission nào của app trả None.
"""

import ast
import inspect
import textwrap
from unittest import mock

import frappe
import frappe.permissions
from frappe.tests.utils import FrappeTestCase

TOAN_QUYEN = "quyen16_admin@example.com"
SALES = "quyen16_sales@example.com"


def has_controller_permissions_v16(doc, ptype, user=None, debug=False) -> bool:
	"""Nguyên văn frappe/permissions.py của Frappe v16.65.0 (bỏ dòng ghi debug)."""
	if not user:
		user = frappe.session.user

	hooks = frappe.get_hooks("has_permission")
	methods = hooks.get(doc.doctype, []) + hooks.get("*", [])

	for method in reversed(methods):
		controller_permission = frappe.call(method, doc=doc, ptype=ptype, user=user, debug=debug)
		if not controller_permission:
			return bool(controller_permission)

	return True


def hook_cua_app() -> dict[str, list[str]]:
	"""{hàm hook của omni_crm: [DocType]}"""
	out: dict[str, list[str]] = {}
	for dt, ds in frappe.get_hooks("has_permission").items():
		for m in ds:
			if m.startswith("omni_crm."):
				out.setdefault(m, []).append(dt)
	return out


def _user(email: str, role: str) -> None:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Q16",
				"send_welcome_email": 0,
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)
	frappe.db.commit()


class TestHookKhongTraNone(FrappeTestCase):
	def test_moi_hook_has_permission_tra_true_hoac_false(self):
		hooks = hook_cua_app()
		self.assertGreaterEqual(len(hooks), 3)
		for duong in hooks:
			ham = frappe.get_attr(duong)
			dau = inspect.getsourcelines(ham)[1] - 1  # số dòng trong tệp = dau + lineno của AST
			f = ast.parse(textwrap.dedent(inspect.getsource(ham))).body[0]
			with self.subTest(hook=duong):
				for n in ast.walk(f):
					if isinstance(n, ast.Return):
						self.assertIsNotNone(
							n.value, f"{duong}: 'return' trống ở dòng {dau + n.lineno} (trả None)"
						)
						self.assertFalse(
							isinstance(n.value, ast.Constant) and n.value.value is None,
							f"{duong}: 'return None' ở dòng {dau + n.lineno}",
						)
					if isinstance(n, ast.IfExp):
						for nhanh in (n.body, n.orelse):
							self.assertFalse(
								isinstance(nhanh, ast.Constant) and nhanh.value is None,
								f"{duong}: biểu thức '... if ... else ...' có nhánh None ở dòng {dau + n.lineno}",
							)
				self.assertIsInstance(
					f.body[-1], ast.Return, f"{duong}: phải kết thúc bằng return (không rơi ra None)"
				)


class TestTheoFrappe16(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_user(TOAN_QUYEN, "Omni Admin")
		_user(SALES, "Sales User")

	def setUp(self):
		va = mock.patch.object(
			frappe.permissions, "has_controller_permissions", has_controller_permissions_v16
		)
		va.start()
		self.addCleanup(va.stop)
		self.doctypes = sorted({dt for ds in hook_cua_app().values() for dt in ds})

	def test_ban_thay_dung_cach_frappe16(self):
		"""Hook trả None thì bản v16 chặn: các test dưới đúng là đang kiểm theo cách của Frappe 16."""
		with (
			mock.patch.object(frappe, "get_hooks", return_value={"Omni Identity": ["mot.hook"]}),
			mock.patch.object(frappe, "call", return_value=None),
		):
			self.assertFalse(
				frappe.permissions.has_controller_permissions(
					frappe._dict(doctype="Omni Identity"), "read", user=SALES
				)
			)

	def test_toan_quyen_mo_duoc_ban_ghi(self):
		"""Omni Admin đọc được bản ghi của mọi DocType có hook (trên ERP 14/12: bị chặn hết)."""
		self.assertGreaterEqual(len(self.doctypes), 8)
		for dt in self.doctypes:
			with self.subTest(doctype=dt):
				self.assertTrue(frappe.has_permission(dt, "read", doc=frappe.new_doc(dt), user=TOAN_QUYEN))

	def test_sales_khong_co_lead_van_bi_chan(self):
		"""Luật cho người ngoài nhóm toàn quyền không đổi: bản ghi không gắn Lead (hay nhà thầu) xem được thì chặn."""
		for dt in self.doctypes:
			with self.subTest(doctype=dt):
				self.assertFalse(frappe.has_permission(dt, "read", doc=frappe.new_doc(dt), user=SALES))
