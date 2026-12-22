"""View "Phễu" của trang Leads (ADR 0042): cột Lạnh/Ấm/Nóng, loại khỏi phễu, lọc kênh, hộp thư, gửi hàng loạt."""

from __future__ import annotations

from unittest import mock

import frappe

from omni_crm.api import pipeline
from omni_crm.tests.bridge_helpers import USERS
from omni_crm.tests.test_inbox import InboxTestCase

SALE1, SALE2, _SALE3 = USERS
LEAD = "CRM Lead"


def _col(data: dict, temperature: str) -> dict:
	return next(c for c in data["columns"] if c["temperature"] == temperature)


def _names(col: dict) -> list[str]:
	return [r["name"] for r in col["rows"]]


class TestBoard(InboxTestCase):
	def test_sale_sees_only_own_leads_in_cold(self):
		self.as_user(SALE1)
		data = pipeline.board()
		self.assertIn(self.lead1, _names(_col(data, "Lạnh")))
		self.assertNotIn(self.lead2, _names(_col(data, "Lạnh")))
		card = next(r for r in _col(data, "Lạnh")["rows"] if r["name"] == self.lead1)
		self.assertEqual(card["first_channel"], "Zalo OA")
		self.assertEqual(card["estimated_value"], 0)
		self.assertIsNone(card["task"])

	def test_move_round_trip_updates_counts_and_persists(self):
		self.as_user(SALE1)
		before = {c["temperature"]: c["total"] for c in pipeline.board()["columns"]}
		for step in ("Ấm", "Nóng", "Ấm", "Lạnh"):
			pipeline.move(self.lead1, step)
			self.assertEqual(frappe.db.get_value(LEAD, self.lead1, "omni_temperature"), step)
			self.assertIn(self.lead1, _names(_col(pipeline.board(), step)))
		after = {c["temperature"]: c["total"] for c in pipeline.board()["columns"]}
		self.assertEqual(before, after)

	def test_move_rejects_unknown_column_and_foreign_lead(self):
		self.as_user(SALE1)
		with self.assertRaises(frappe.ValidationError):
			pipeline.move(self.lead1, "Sôi")
		with self.assertRaises(frappe.PermissionError):
			pipeline.move(self.lead2, "Ấm")

	def test_discard_sets_junk_without_deleting(self):
		self.as_user(SALE1)
		pipeline.discard(self.lead1)
		self.assertEqual(frappe.db.get_value(LEAD, self.lead1, "status"), "Junk")
		self.assertEqual(frappe.db.get_value(LEAD, self.lead1, "lost_reason"), "Other")
		for col in pipeline.board()["columns"]:
			self.assertNotIn(self.lead1, _names(col))

	def test_merged_and_closed_leads_are_hidden(self):
		frappe.db.set_value(LEAD, self.lead1, "omni_merged_into", self.lead2)
		frappe.db.set_value(LEAD, self.lead2, "status", "Unqualified")
		for col in pipeline.board()["columns"]:
			self.assertNotIn(self.lead1, _names(col))
			self.assertNotIn(self.lead2, _names(col))

	def test_search_by_organization_and_paging(self):
		frappe.db.set_value(LEAD, self.lead1, "organization", "Bệnh viện TD338")
		self.as_user(SALE1)
		self.assertEqual(_names(_col(pipeline.board(search="TD338"), "Lạnh")), [self.lead1])
		self.assertEqual(_col(pipeline.board(search="khong-co-ai-td338"), "Lạnh")["total"], 0)
		page = pipeline.column("Lạnh", start=0, page_length=1)
		self.assertEqual(len(page["rows"]), 1)

	def test_next_task_shows_earliest_open_task(self):
		for title, days, status in (
			("Gọi lại", 2, "Todo"),
			("Gửi báo giá", 1, "Todo"),
			("Xong rồi", 0, "Done"),
		):
			frappe.get_doc(
				{
					"doctype": "CRM Task",
					"title": title,
					"status": status,
					"due_date": frappe.utils.add_days(frappe.utils.now_datetime(), days),
					"reference_doctype": LEAD,
					"reference_docname": self.lead1,
				}
			).insert(ignore_permissions=True)
		card = next(r for r in _col(pipeline.board(), "Lạnh")["rows"] if r["name"] == self.lead1)
		self.assertEqual(card["task"]["title"], "Gửi báo giá")
		self.assertFalse(card["task"]["overdue"])


def _task(lead: str, title: str, days: int, status: str = "Todo") -> None:
	frappe.get_doc(
		{
			"doctype": "CRM Task",
			"title": title,
			"status": status,
			"due_date": frappe.utils.add_days(frappe.utils.now_datetime(), days),
			"reference_doctype": LEAD,
			"reference_docname": lead,
		}
	).insert(ignore_permissions=True)


class TestBoardSummary(InboxTestCase):
	"""Số liệu cả phễu và bộ lọc nhanh tính trên máy chủ, không phụ thuộc số thẻ đã tải (extra/pipeline-giao-dien)."""

	def setUp(self):
		super().setUp()
		self.lead3 = self.make_lead("TD338 Lan", SALE1)
		frappe.db.set_value(LEAD, self.lead1, "omni_estimated_value", 120_000_000)
		frappe.db.set_value(LEAD, self.lead3, {"omni_estimated_value": 30_000_000, "omni_temperature": "Ấm"})
		_task(self.lead1, "Gọi lại TD338", -1)  # quá hạn
		_task(self.lead1, "Gửi báo giá TD338", 3)
		_task(self.lead3, "Đã xong TD338", -2, "Done")  # việc đã đóng không tính

	def test_summary_counts_whole_funnel_with_one_card_per_column(self):
		self.as_user(SALE1)
		full = pipeline.board(page_length=100)
		self.assertTrue(all(not c["has_more"] for c in full["columns"]))
		every = [r for c in full["columns"] for r in c["rows"]]
		data = pipeline.board(page_length=1)
		summary = data["summary"]
		self.assertEqual(summary, full["summary"])
		self.assertEqual(summary["total"], len(every))
		self.assertEqual(summary["by_column"], {c["temperature"]: c["total"] for c in full["columns"]})
		self.assertEqual(summary["value"], sum(r["estimated_value"] for r in every))
		self.assertEqual(summary["overdue"], sum(1 for r in every if r["task"] and r["task"]["overdue"]))
		self.assertEqual(summary["no_task"], sum(1 for r in every if not r["task"]))
		self.assertIn(self.lead3, [r["name"] for r in every if not r["task"]])
		self.assertEqual(
			_col(data, "Ấm")["value"], sum(r["estimated_value"] for r in _col(full, "Ấm")["rows"])
		)
		self.assertGreaterEqual(_col(data, "Lạnh")["value"], 120_000_000)

	def test_summary_follows_search(self):
		self.as_user(SALE1)
		summary = pipeline.board(search="TD338 Lan")["summary"]
		self.assertEqual(summary["total"], 1)
		self.assertEqual(summary["value"], 30_000_000)
		self.assertEqual((summary["overdue"], summary["no_task"]), (0, 1))

	def test_task_filter_pages_on_server_and_keeps_summary(self):
		self.as_user(SALE1)
		plain = pipeline.board()
		overdue = pipeline.board(task_filter="overdue")
		self.assertEqual(overdue["summary"], plain["summary"])
		rows = [r for c in overdue["columns"] for r in c["rows"]]
		self.assertIn(self.lead1, [r["name"] for r in rows])
		self.assertTrue(all(r["task"] and r["task"]["overdue"] for r in rows))
		self.assertEqual(sum(c["total"] for c in overdue["columns"]), plain["summary"]["overdue"])
		notask = pipeline.board(task_filter="notask")
		rows = [r for c in notask["columns"] for r in c["rows"]]
		self.assertIn(self.lead3, [r["name"] for r in rows])
		self.assertNotIn(self.lead1, [r["name"] for r in rows])
		self.assertTrue(all(not r["task"] for r in rows))
		page = pipeline.column("Lạnh", task_filter="overdue", page_length=1)
		self.assertEqual(page["rows"][0]["name"], self.lead1)
		self.assertEqual(page["value"], sum(r["estimated_value"] for r in _col(overdue, "Lạnh")["rows"]))
		with self.assertRaises(frappe.ValidationError):
			pipeline.board(task_filter="soi")

	def test_new_lead_with_temperature_lands_in_that_column(self):
		doc = frappe.get_doc(
			{"doctype": LEAD, "first_name": "TD338 Moi", "lead_owner": SALE1, "omni_temperature": "Nóng"}
		)
		doc.flags.ignore_permissions = True
		with mock.patch("frappe.enqueue"):
			doc.insert()
		self.as_user(SALE1)
		self.assertIn(doc.name, _names(_col(pipeline.board(), "Nóng")))


class TestLeadFilters(InboxTestCase):
	"""Bộ lọc Nguồn / Người được giao / Ngày tạo của Phễu: máy chủ lọc cả phễu, số liệu tổng quan theo bộ lọc."""

	def setUp(self):
		super().setUp()
		if not frappe.db.exists("CRM Lead Source", "TD338 Nguon"):
			frappe.get_doc({"doctype": "CRM Lead Source", "source_name": "TD338 Nguon"}).insert(ignore_permissions=True)
		self.lead3 = self.make_lead("TD338 Hoa", SALE1)
		frappe.db.set_value(LEAD, self.lead1, {"source": "TD338 Nguon", "_assign": frappe.as_json([SALE1])})
		frappe.db.set_value(LEAD, self.lead3, {"source": None, "_assign": "[]"})

	def _all(self, **kw) -> list[str]:
		return [r["name"] for c in pipeline.board(page_length=100, **kw)["columns"] for r in c["rows"]]

	def test_source_filter_and_unset_source(self):
		self.as_user(SALE1)
		self.assertEqual(self._all(source="TD338 Nguon"), [self.lead1])
		none = self._all(source=pipeline.SOURCE_NONE)
		self.assertIn(self.lead3, none)
		self.assertNotIn(self.lead1, none)
		self.assertEqual(pipeline.board(source="TD338 Nguon")["summary"]["total"], 1)
		page = pipeline.column("Lạnh", source="TD338 Nguon", page_length=1)
		self.assertEqual([r["name"] for r in page["rows"]], [self.lead1])

	def test_assigned_me_user_and_nobody(self):
		self.as_user(SALE1)
		self.assertIn(self.lead1, self._all(assigned=pipeline.ASSIGNED_ME))
		self.assertNotIn(self.lead3, self._all(assigned=pipeline.ASSIGNED_ME))
		self.assertEqual(self._all(assigned=SALE1), self._all(assigned=pipeline.ASSIGNED_ME))
		nobody = self._all(assigned=pipeline.ASSIGNED_NONE)
		self.assertIn(self.lead3, nobody)
		self.assertNotIn(self.lead1, nobody)

	def test_created_filter(self):
		self.as_user(SALE1)
		frappe.db.set_value(LEAD, self.lead3, "creation", frappe.utils.add_days(frappe.utils.now_datetime(), -40))
		recent = self._all(created="7d")
		self.assertIn(self.lead1, recent)
		self.assertNotIn(self.lead3, recent)
		self.assertIn(self.lead3, self._all())
		self.assertIn(self.lead1, self._all(created="today"))
		with self.assertRaises(frappe.ValidationError):
			pipeline.board(created="nam-ngoai")

	def test_filters_combine_with_search(self):
		self.as_user(SALE1)
		self.assertEqual(self._all(search="TD338 Hoa", source="TD338 Nguon"), [])
		self.assertEqual(self._all(search="TD338 Hoa", assigned=pipeline.ASSIGNED_NONE), [self.lead3])

	def test_filter_options_have_no_customer_data(self):
		self.as_user(SALE1)
		opts = pipeline.filter_options()
		self.assertIn("TD338 Nguon", opts["sources"])
		self.assertIn(SALE1, [u["name"] for u in opts["users"]])
		self.assertNotIn("Administrator", [u["name"] for u in opts["users"]])
		self.assertEqual(set(opts), {"sources", "users"})


class TestRestore(InboxTestCase):
	def test_restore_undoes_discard(self):
		self.as_user(SALE1)
		before = frappe.db.get_value(LEAD, self.lead1, ["status", "lost_reason", "lost_notes"], as_dict=True)
		res = pipeline.discard(self.lead1)
		self.assertEqual((res["previous_status"], res["reason_set"]), (before.status, True))
		pipeline.restore(self.lead1, res["previous_status"], clear_reason=1)
		after = frappe.db.get_value(LEAD, self.lead1, ["status", "lost_reason", "lost_notes"], as_dict=True)
		self.assertEqual(after.status, before.status)
		self.assertFalse(after.lost_reason)
		self.assertFalse(after.lost_notes)
		self.assertIn(self.lead1, _names(_col(pipeline.board(), "Lạnh")))

	def test_restore_keeps_reason_set_by_someone_else(self):
		frappe.db.set_value(LEAD, self.lead1, {"lost_reason": "Other", "lost_notes": "Khách hẹn năm sau"})
		self.as_user(SALE1)
		res = pipeline.discard(self.lead1)
		self.assertFalse(res["reason_set"])
		pipeline.restore(self.lead1, res["previous_status"], clear_reason=0)
		row = frappe.db.get_value(LEAD, self.lead1, ["lost_reason", "lost_notes"], as_dict=True)
		self.assertEqual((row.lost_reason, row.lost_notes), ("Other", "Khách hẹn năm sau"))

	def test_restore_rejects_bad_requests(self):
		self.as_user(SALE1)
		with self.assertRaises(frappe.ValidationError):
			pipeline.restore(self.lead1, "New")  # chưa bị loại
		pipeline.discard(self.lead1)
		for status in ("Junk", "Converted", "Khong-co"):
			with self.assertRaises(frappe.ValidationError):
				pipeline.restore(self.lead1, status)
		with self.assertRaises(frappe.PermissionError):
			pipeline.restore(self.lead2, "New")


class TestChannels(InboxTestCase):
	def test_sale_lists_enabled_channels_without_secrets(self):
		self.as_user(SALE1)
		rows = pipeline.channels()["channels"]
		mine = next(r for r in rows if r["name"] == self.channel.name)
		self.assertEqual(set(mine), {"name", "channel_name", "channel_type", "group"})

	def test_channel_filter_keeps_leads_of_that_channel(self):
		frappe.db.set_value(LEAD, self.lead2, {"lead_owner": SALE1, "omni_first_channel": "Email"})
		frappe.db.delete("Omni Inbound Message", {"name": self.zalo2})
		self.as_user(SALE1)
		names = _names(_col(pipeline.board(channel=self.channel.name), "Lạnh"))
		self.assertIn(self.lead1, names)
		self.assertNotIn(self.lead2, names)
		self.assertIn(self.lead2, _names(_col(pipeline.board(), "Lạnh")))


class TestConversations(InboxTestCase):
	def setUp(self):
		super().setUp()
		# mốc "đã đọc" nằm ở cache theo người dùng, không rollback cùng DB: xóa để tên Lead dùng lại không dính mốc cũ
		frappe.cache.hdel("_user_settings", f"{pipeline.INBOUND}::{SALE1}")

	def test_one_row_per_lead_and_channel_with_unread(self):
		self.as_user(SALE1)
		data = pipeline.conversations()
		keys = {r["key"] for r in data["rows"]}
		self.assertIn(f"{self.lead1}|Zalo OA", keys)
		self.assertIn(f"{self.lead1}|Email", keys)
		self.assertNotIn(f"{self.lead2}|Zalo OA", keys)
		self.assertGreaterEqual(data["unread"].get("zalo", 0), 1)
		zalo_only = pipeline.conversations(group="zalo")["rows"]
		self.assertTrue(all(r["group"] == "zalo" for r in zalo_only))

	def test_mark_read_and_reply_clear_unread(self):
		self.as_user(SALE1)
		key = f"{self.lead1}|Zalo OA"
		pipeline.mark_read(self.lead1, "Zalo OA")
		row = next(r for r in pipeline.conversations()["rows"] if r["key"] == key)
		self.assertFalse(row["unread"])
		frappe.set_user("Administrator")
		self.make_inbound(self.lead1, self.ident1, "Zalo OA", "tin mới sau khi đọc", -1)
		self.as_user(SALE1)
		row = next(r for r in pipeline.conversations()["rows"] if r["key"] == key)
		self.assertTrue(row["unread"])
		self.assertEqual(row["last_text"], "tin mới sau khi đọc")

	def test_mark_read_needs_lead_access(self):
		self.as_user(SALE1)
		with self.assertRaises(frappe.PermissionError):
			pipeline.mark_read(self.lead2, "Zalo OA")

	def test_open_conversation_picks_latest_inbound_channel(self):
		self.as_user(SALE1)
		self.assertEqual(pipeline.open_conversation(self.lead1)["channel_type"], "Email")

	def test_thread_is_read_only_for_email(self):
		self.as_user(SALE1)
		data = pipeline.thread(self.lead1, "Email")
		self.assertEqual([i["text"] for i in data["items"]], ["thư báo giá"])
		self.assertFalse(data["can_reply"])


class TestBulkOffer(InboxTestCase):
	def _patches(self):
		return (
			mock.patch.object(pipeline, "_template_type", return_value=""),
			mock.patch.object(pipeline, "_filled", return_value="Ưu đãi tháng 12"),
		)

	def test_preview_counts_by_channel_and_skips_no_chat(self):
		lead3 = self.make_lead("TD338 Khong Kenh", SALE1)
		self.as_user(SALE1)
		p1, p2 = self._patches()
		with p1, p2:
			data = pipeline.bulk_offer_preview(["Lạnh"], "mau-1")
		self.assertEqual(data["by_channel"], {"Zalo OA": 1})
		self.assertGreaterEqual(data["no_channel"], 1)
		self.assertNotIn("targets", data)
		self.assertTrue(frappe.db.exists(LEAD, lead3))

	def test_send_uses_inbox_send_and_never_confirms_paid(self):
		self.as_user(SALE1)
		p1, p2 = self._patches()
		with (
			p1,
			p2,
			mock.patch.object(
				pipeline.inbox, "send_zalo", return_value={"status": "confirm_required"}
			) as send,
		):
			res = pipeline.bulk_offer_send(["Lạnh"], "mau-1")
		send.assert_called_once_with(self.lead1, "Ưu đãi tháng 12")
		self.assertEqual((res["queued"], res["needs_paid"]), (0, 1))

	def test_needs_a_column(self):
		self.as_user(SALE1)
		p1, p2 = self._patches()
		with p1, p2, self.assertRaises(frappe.ValidationError):
			pipeline.bulk_offer_preview([], "mau-1")
