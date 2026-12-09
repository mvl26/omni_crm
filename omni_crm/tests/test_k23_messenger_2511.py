"""K23: các lỗ hổng trong 9 cuộc trò chuyện Messenger với khách thật 25–27/11/2026 — mỗi lỗ hổng một nhóm test.

1. Nhân viên đang trò chuyện với khách (nhắn từ hộp thư Page) mà bot vẫn chen vào trả lời song song.
2. Khách gửi địa chỉ giao hàng / số điện thoại, bot ghi thành tên mặt hàng.
3. Khách nói "mình không lấy nữa" giữa lúc bot hỏi dở: bot hỏi lại câu cũ.
4. "Ok c", "ok b" không được coi là lời ừ.
"""

from __future__ import annotations

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from omni_crm.script import classify, router, understand
from omni_crm.tests.test_k2_flow import FlowCase

STAFF_CONF = router.STAFF_ACTIVE_CONF


class TestPure(FrappeTestCase):
	def test_addresses_and_phones_are_not_goods(self):  # lỗ hổng 2
		for said in (
			"Số 1, ấp Mẫu Một, xã Thử Nghiệm, Huyện Ví Dụ, Tỉnh Giả Định. 0123.456.789",
			"0120000999 / Địa chỉ số 5 đường Mẫu, phường Thử Nghiệm, quận Ví Dụ",
			"Địa chỉ thôn Mẫu, xã Thử Nghiệm, huyện Giả Định",
			"0123456789",
		):
			self.assertTrue(understand.looks_like_contact(said), said)
		for goods in ("xi lanh 1 3", "bơm tiêm 5ml", "dây truyền dịch Hanaco 09A-12-21G", "kim luồn 22G", "găng tay nitrile size M", "băng dính lụa 2,5cm x 5m"):
			self.assertFalse(understand.looks_like_contact(goods), goods)

	def test_clean_drops_goods_that_are_an_address(self):
		said = "Số 1, ấp Mẫu Một, xã Thử Nghiệm, Huyện Ví Dụ, Tỉnh Giả Định. 0123.456.789"
		raw = {"quan_he": "TRA_LOI", "cac_y": [{"y_dinh": "BAOGIA", "do_tin_cay": 0.8}], "slots": {"mat_hang": [{"ten": said}]}}
		self.assertEqual(understand.clean(raw, said)["slots"]["mat_hang"], [])
		raw = {"quan_he": "TRA_LOI", "cac_y": [], "slots": {"mat_hang": [{"ten": "xi lanh 1 3"}]}}
		self.assertEqual(understand.clean(raw, "Xi lanh 1 3")["slots"]["mat_hang"], [{"ten": "xi lanh 1 3"}])

	def test_not_buying_any_more_is_a_postpone(self):  # lỗ hổng 3
		for said in ("Mk ko lấy nữa", "Mình không lấy nữa", "Thôi bạn ạ, mình không mua nữa", "thôi e k đặt nữa"):
			self.assertTrue(classify.is_postpone(said), said)
		for said in ("mình lấy 2 kiện nữa", "không lấy kim, lấy dây truyền thôi", "số lượng để sau"):
			self.assertFalse(classify.is_postpone(said), said)

	def test_short_ok_to_a_person(self):  # lỗ hổng 4
		for said in ("Ok c", "ok b", "oki ah", "Ok e"):
			self.assertTrue(classify.is_ack_only(said), said)
		self.assertFalse(classify.is_ack_only("ok cho mình 2 kiện"))


class TestStaffIsTalking(FlowCase):  # lỗ hổng 1
	def _staff(self, text, minutes_ago):
		frappe.get_doc(
			{
				"doctype": "Omni Inbound Message", "dedupe_key": frappe.generate_hash(length=12), "channel": self.channel.name,
				"channel_type": self.channel.channel_type, "event_type": "oa_echo", "identity": self.ident1, "lead": self.lead1,
				"identity_key": frappe.db.get_value("Omni Identity", self.ident1, "identity_key"),
				"external_message_id": frappe.generate_hash(length=10), "text": text, "status": "Done",
				"received_at": add_to_date(now_datetime(), minutes=-minutes_ago),
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()

	def test_bot_keeps_quiet_while_staff_is_talking(self):
		self.greeted()
		before = len(self.sent())
		self._staff("Bên em còn hàng anh nha, anh lấy bao nhiêu ạ", 2)
		self.assertTrue(self.turn("1 kiện là bao nhiêu cái"))
		self.assertEqual(len(self.sent()), before)

	def test_bot_answers_again_after_staff_has_been_gone(self):
		self.greeted()
		before = len(self.sent())
		self._staff("Bên em còn hàng anh nha", router.STAFF_ACTIVE_MINUTES + 5)
		self.turn("cho anh xem menu")
		self.assertGreater(len(self.sent()), before)

	def test_switch_off_keeps_the_old_behaviour(self):
		self.greeted()
		before = len(self.sent())
		self._staff("Bên em còn hàng anh nha", 2)
		frappe.conf[STAFF_CONF] = 0
		try:
			self.turn("cho anh xem menu")
		finally:
			frappe.conf.pop(STAFF_CONF, None)
		self.assertGreater(len(self.sent()), before)


class TestAckOnePerLine(FrappeTestCase):
	"""03/12 (người phụ trách): câu xác nhận nhiều mặt hàng viết mỗi mặt hàng một dòng cho dễ nhìn."""

	ITEMS = "ỐNG SERUM TCBIO, TĂM BÔNG TCBIO, ỐNG NƯỚC TIỂU VÔ KHUẨN TCBIO"
	QTY = "ỐNG SERUM: 1 THÙNG; TĂM BÔNG: 30 GÓI; ỐNG NƯỚC TIỂU VÔ KHUẨN: 1000 ỐNG"

	def test_many_goods_are_listed_one_per_line(self):
		from omni_crm.script.flows import collect

		text = collect.ack_text([("items", self.ITEMS), ("quantity", self.QTY), ("need_by", "Trong 1 tuần")])
		self.assertEqual(
			text,
			"3 mặt hàng:\n1. ỐNG SERUM TCBIO: 1 THÙNG\n2. TĂM BÔNG TCBIO: 30 GÓI\n3. ỐNG NƯỚC TIỂU VÔ KHUẨN TCBIO: 1000 ỐNG\nThời gian cần hàng Trong 1 tuần",
		)

	def test_lines_already_recorded_are_used(self):
		from omni_crm.script.flows import collect

		lines = [{"ten": "bơm tiêm 5ml", "sl": "200 hộp"}, {"ten": "găng tay", "sl": ""}]
		self.assertEqual(collect.ack_text([("quantity", "bơm tiêm 5ml: 200 hộp")], lines), "2 mặt hàng:\n1. bơm tiêm 5ml: 200 hộp\n2. găng tay")

	def test_one_good_stays_on_one_line(self):
		from omni_crm.script.flows import collect

		self.assertEqual(collect.ack_text([("items", "bơm kim tiêm"), ("quantity", "30 cái")]), "mặt hàng bơm kim tiêm; số lượng 30 cái")
