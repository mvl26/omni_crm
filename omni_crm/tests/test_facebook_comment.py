"""Kênh Facebook Comment (ADR 0038) trên site thật: file intake -> bình luận -> Lead, echo, sửa/ẩn/gỡ, trả lời công khai,
nhắn riêng, bot (công tắc riêng, D3), trang theo bài, nút Connect Page. Dữ liệu được commit thật nên dọn thủ công (TD38)."""

import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import get_system_timezone, now_datetime

from omni_crm.api import facebook_comment as api
from omni_crm.bot import auto_send, reply
from omni_crm.channels.facebook_comment import client as fb_client
from omni_crm.channels.facebook_comment import comments, posts, private_reply
from omni_crm.channels.facebook_comment.adapter import FacebookCommentAdapter
from omni_crm.channels.meta_messenger import connect
from omni_crm.channels.meta_messenger.client import PERMANENT, MessengerError
from omni_crm.channels.registry import get_adapter
from omni_crm.ingest.events import OutboundRequest
from omni_crm.intake_files import mapper, runner
from omni_crm.pipeline import outbound
from omni_crm.tests.ads_helpers import SALE, make_users, work

PREFIX = "TD38"
CH = f"{PREFIX} binh luan"
PAGE = "td38page"
POST_ID = f"{PAGE}_td38post1"
USER = "td38user0001"
USER2 = "td38user0002"


def local(iso):
	"""Giờ của site (múi giờ hệ thống) cho một thời điểm ISO có múi giờ, dạng chuỗi như datetime naive."""
	return str(datetime.fromisoformat(iso).astimezone(ZoneInfo(get_system_timezone())).replace(tzinfo=None))


def stamp(dt=None):
	return (dt or now_datetime()).strftime("%Y-%m-%dT%H:%M:%S+07:00")


def cenv(
	cid,
	*,
	who=USER,
	name="Nguyễn Văn A",
	text="Sản phẩm này giá bao nhiêu ạ?",
	verb="add",
	parent=None,
	at=None,
	**over,
):
	"""Envelope intake của một sự kiện bình luận (cùng dạng miyano-intake `_comment_event`)."""
	out = who == PAGE
	value = {
		"item": "comment",
		"verb": verb,
		"comment_id": cid,
		"post_id": POST_ID,
		"parent_id": parent or POST_ID,
		"message": text,
	}
	if who:
		value["from"] = {"id": who, "name": name}
	key = f"facebook_comment:{cid}" if verb == "add" else f"facebook_comment:{cid}:{verb}:{stamp(at)}"
	base = {
		"schema": "1",
		"event_key": key,
		"channel": "facebook_comment",
		"kind": "comment",
		"direction": "out" if out else "in",
		"occurred_at": stamp(at),
		"received_at": stamp(),
		"sender": {"type": "page" if out else "fb_user", "value": who, "display_name": name if who else None},
		"content": {"text": text, "attachments": []},
		"thread_ref": f"facebook_comment:{POST_ID}",
		"campaign": {},
		"source": {"account": PAGE, "signature_verified": True},
		"raw": {"entry_id": PAGE, "change": {"field": "feed", "value": value}},
	}
	base.update(over)
	return base


def cleanup():
	frappe.db.rollback()
	frappe.set_user("Administrator")
	leads = set(frappe.get_all("Omni Inbound Message", filters={"channel": CH}, pluck="lead"))
	leads.update(
		frappe.get_all("Omni Identity", filters={"identity_key": ["like", "%td38user%"]}, pluck="lead")
	)
	leads.discard(None)
	lead_list = list(leads) or [""]
	for dt in ("Comment", "Communication", "ToDo"):
		frappe.db.delete(dt, {"reference_name": ["in", lead_list]})
	frappe.db.delete("Omni Care Log", {"lead": ["in", lead_list]})
	frappe.db.delete("Omni Bot Draft", {"channel": CH})
	frappe.db.delete("Omni Outbound Message", {"channel": CH})
	frappe.db.delete("Omni Inbound Message", {"channel": CH})
	frappe.db.delete("Omni Identity", {"identity_key": ["like", "%td38%"]})
	frappe.db.delete("Omni Facebook Post", {"page_id": PAGE})
	for lead in leads:
		frappe.delete_doc("CRM Lead", lead, force=True, ignore_permissions=True, delete_permanently=True)
	frappe.db.delete("Omni Channel", {"channel_name": CH})
	frappe.db.commit()


class CommentCase(FrappeTestCase):
	enabled = True

	def setUp(self):
		cleanup()
		self.addCleanup(cleanup)
		frappe.cache().delete_keys("omni:")
		self.tmp = tempfile.TemporaryDirectory()
		self.addCleanup(self.tmp.cleanup)
		self.root = Path(self.tmp.name)
		self.dir = self.root / "inbox" / now_datetime().strftime("%Y/%m/%d") / "facebook_comment"
		self.dir.mkdir(parents=True)
		conf = mock.patch.dict(
			frappe.conf,
			{
				"omni_intake_dir": str(self.root),
				"omni_intake_kinds": ["facebook_comment"],
				"omni_intake_channels": {"Facebook Comment": CH},
			},
		)
		conf.start()
		self.addCleanup(conf.stop)
		for name, value in (("fb_comment_enabled", self.enabled), ("sandbox", True)):
			p = mock.patch(f"omni_crm.flags.{name}", return_value=value)
			p.start()
			self.addCleanup(p.stop)
		frappe.get_doc(
			{
				"doctype": "Omni Channel",
				"channel_name": CH,
				"channel_type": "Facebook Comment",
				"meta_page_id": PAGE,
				"enabled": 1,
				"outbound_enabled": 1,
			}
		).insert()
		frappe.db.commit()

	def put(self, name, env):
		(self.dir / f"{name}.json").write_text(json.dumps(env, ensure_ascii=False), encoding="utf-8")

	def run_intake(self):
		with mock.patch("frappe.enqueue"):
			return runner.run()

	def rows(self):
		return frappe.get_all(
			"Omni Inbound Message",
			filters={"channel": CH},
			fields=[
				"name",
				"event_type",
				"identity_key",
				"identity",
				"status",
				"lead",
				"text",
				"external_message_id",
				"fb_post",
				"fb_comment_state",
				"fb_comment_edited_at",
				"reply_to_mid",
			],
			order_by="creation asc",
		)

	def comment(self, cid="c1", **kw):
		"""Nạp một bình luận của khách và chạy worker; trả dòng bình luận."""
		self.put(cid, cenv(cid, **kw))
		self.run_intake()
		row = comments.find(CH, cid, ["name", "identity_key"])
		work(row.identity_key)
		frappe.db.commit()
		return frappe.db.get_value(
			"Omni Inbound Message", row.name, ["name", "lead", "identity", "status"], as_dict=True
		)


class TestMapper(FrappeTestCase):
	def test_binh_luan_moi_cua_khach(self):
		m = mapper.with_channel(cenv("c1"), mapper.map_envelope(cenv("c1")), CH)
		self.assertEqual(m.channel_type, "Facebook Comment")
		ev = m.event
		self.assertEqual(
			(ev.event_type, ev.external_message_id, ev.external_sender_id), ("message", "c1", USER)
		)
		self.assertEqual(ev.sender_profile["post_id"], POST_ID)
		self.assertEqual(ev.sender_profile["parent_id"], "")  # cha là bài: không phải trả lời bình luận
		self.assertEqual(ev.sender_profile["display_name"], "Nguyễn Văn A")

	def test_trang_binh_luan_la_echo_va_thieu_from_la_ignored(self):
		env = cenv("c2", who=PAGE, parent="c1")
		ev = mapper.with_channel(env, mapper.map_envelope(env), CH).event
		self.assertEqual(ev.event_type, "oa_echo")
		self.assertEqual(ev.sender_profile["parent_id"], "c1")
		env = cenv("c3", who=None)
		self.assertEqual(mapper.with_channel(env, mapper.map_envelope(env), CH).event.event_type, "ignored")

	def test_hanh_dong_khong_tao_tin_moi(self):
		for verb in ("edited", "hide", "unhide", "remove"):
			self.assertEqual(mapper.map_envelope(cenv("c1", verb=verb)).comment_action, verb)
		self.assertIsNone(mapper.map_envelope(cenv("c1")).comment_action)

	def test_thieu_ma_binh_luan_thi_bo(self):
		env = cenv("c1")
		env["raw"]["change"]["value"].pop("post_id")
		self.assertEqual(mapper.with_channel(env, mapper.map_envelope(env), CH).skip, mapper.SKIP_EMPTY)

	def test_anh_trong_binh_luan_chi_giu_duong_dan(self):
		env = cenv(
			"c1",
			content={
				"text": "",
				"attachments": [{"type": "photo", "url": "https://cdn/x.jpg", "path": None}],
			},
		)
		(att,) = mapper.with_channel(env, mapper.map_envelope(env), CH).event.attachments
		self.assertEqual((att["type"], att["url"]), ("image", "https://cdn/x.jpg"))


class TestSwitchOff(CommentCase):
	enabled = False

	def test_tat_cong_tac_thi_giu_file(self):
		self.put("c1", cenv("c1"))
		stats = self.run_intake()
		self.assertEqual(stats["thieu_kenh"], 1)
		self.assertEqual(self.rows(), [])
		self.assertTrue((self.dir / "c1.json").exists())


class TestIngest(CommentCase):
	def test_binh_luan_thanh_lead_va_bai(self):
		row = self.comment("c1")
		self.assertEqual(row.status, "Done")
		self.assertTrue(row.lead)
		self.assertEqual(frappe.db.get_value("CRM Lead", row.lead, "source"), "Facebook bình luận")
		self.assertEqual(frappe.db.get_value("CRM Lead", row.lead, "first_name"), "Nguyễn Văn A")
		(r,) = self.rows()
		self.assertEqual((r.fb_post, r.fb_comment_state), (POST_ID, comments.VISIBLE))
		post = frappe.get_doc("Omni Facebook Post", POST_ID)
		self.assertEqual((post.page_id, post.comment_count), (PAGE, 1))

	def test_trang_khac_bi_bo(self):
		self.put("c1", cenv("c1", source={"account": "trang-khac", "signature_verified": True}))
		self.assertEqual(self.run_intake()["bo_qua"], 1)

	def test_trang_tra_loi_tren_facebook_gan_vao_khach(self):
		row = self.comment("c1")
		self.put("c2", cenv("c2", who=PAGE, name="Miyano", text="Dạ em gửi anh thông tin ạ", parent="c1"))
		self.run_intake()
		echo = next(r for r in self.rows() if r.external_message_id == "c2")
		self.assertEqual((echo.event_type, echo.reply_to_mid), ("oa_echo", "c1"))
		work(echo.identity_key)
		frappe.db.commit()
		out = frappe.get_all(
			"Omni Outbound Message",
			filters={"channel": CH, "external_message_id": "c2"},
			fields=["status", "message_kind", "reply_to_mid", "lead"],
		)
		self.assertEqual(len(out), 1)
		self.assertEqual(
			(out[0].status, out[0].message_kind, out[0].reply_to_mid, out[0].lead),
			("Sent", "Trả lời bình luận", "c1", row.lead),
		)

	def test_trang_tu_binh_luan_duoi_bai_chi_luu(self):
		self.put("c9", cenv("c9", who=PAGE, name="Miyano", text="Mời mọi người xem"))
		self.run_intake()
		(r,) = self.rows()
		self.assertEqual((r.event_type, r.status, r.fb_post), ("ignored", "Ignored", POST_ID))

	def test_echo_cua_cau_crm_da_dang_bi_bo(self):
		row = self.comment("c1")
		frappe.get_doc(
			{
				"doctype": "Omni Outbound Message",
				"channel": CH,
				"identity": row.identity,
				"lead": row.lead,
				"text": "x",
				"source": "Sale",
				"status": "Sent",
				"external_message_id": "c5",
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
		self.put("c5", cenv("c5", who=PAGE, name="Miyano", text="x", parent="c1"))
		self.assertEqual(self.run_intake()["bo_qua"], 1)

	def test_sua_an_hien_go(self):
		self.comment("c1")
		later = now_datetime() + timedelta(minutes=1)
		self.put("e", cenv("c1", verb="edited", text="Đã sửa: giá sỉ?", at=later))
		self.put("h", cenv("c1", verb="hide", at=later + timedelta(minutes=1)))
		self.run_intake()
		(r,) = self.rows()
		self.assertEqual((r.text, r.fb_comment_state), ("Đã sửa: giá sỉ?", comments.HIDDEN))
		self.assertTrue(r.fb_comment_edited_at)
		self.put("u", cenv("c1", verb="unhide", at=later + timedelta(minutes=2)))
		self.put("r", cenv("c1", verb="remove", at=later + timedelta(minutes=3)))
		self.run_intake()
		self.assertEqual(self.rows()[0].fb_comment_state, comments.REMOVED)
		# sự kiện cũ đến muộn không quay ngược trạng thái
		self.put("old", cenv("c1", verb="unhide", at=later))
		self.run_intake()
		self.assertEqual(self.rows()[0].fb_comment_state, comments.REMOVED)

	def test_hanh_dong_tren_binh_luan_chua_co_thi_bo(self):
		self.put("h", cenv("khong-co", verb="hide"))
		self.assertEqual(self.run_intake()["bo_qua"], 1)


class TestSend(CommentCase):
	def queue(self, row, text="Dạ em gửi thông tin ạ", **extras):
		with mock.patch("frappe.enqueue"):
			name = outbound.queue_outbound(
				OutboundRequest(CH, row.identity, text, None, "Sale", extras=extras or None),
				user="Administrator",
			)
		frappe.db.commit()
		return name

	def test_tra_loi_cong_khai_qua_api(self):
		row = self.comment("c1")
		with mock.patch("frappe.enqueue"):
			out = api.reply(row.name, "Dạ em gửi thông tin ạ")
		frappe.db.commit()
		doc = frappe.db.get_value(
			"Omni Outbound Message", out["outbound"], ["message_kind", "reply_to_mid", "status"], as_dict=True
		)
		self.assertEqual(
			(doc.message_kind, doc.reply_to_mid, doc.status), ("Trả lời bình luận", "c1", "Queued")
		)
		self.assertEqual(outbound.send_outbound(out["outbound"]), "Sent")  # sandbox: không gọi Meta

	def test_tin_ra_khong_chon_binh_luan_thi_tra_loi_binh_luan_cuoi(self):
		row = self.comment("c1")
		self.comment("c2", text="Còn hàng không shop?")
		name = self.queue(row)
		self.assertEqual(frappe.db.get_value("Omni Outbound Message", name, "reply_to_mid"), "c2")

	def test_khach_go_binh_luan_thi_khong_tra_loi(self):
		row = self.comment("c1")
		frappe.db.set_value("Omni Inbound Message", row.name, "fb_comment_state", comments.REMOVED)
		frappe.db.commit()
		with self.assertRaises(frappe.ValidationError):
			api.reply(row.name, "Dạ")

	def test_nhan_rieng_mot_lan_trong_7_ngay(self):
		row = self.comment("c1")
		with mock.patch("frappe.enqueue"):
			out = api.private_reply(row.name)
		frappe.db.commit()
		doc = frappe.db.get_value(
			"Omni Outbound Message", out["outbound"], ["message_kind", "text"], as_dict=True
		)
		self.assertEqual(doc.message_kind, "Nhắn riêng")
		self.assertTrue(doc.text.startswith("Chào anh/chị"))
		self.assertEqual(
			frappe.db.get_value("Omni Inbound Message", row.name, "fb_private_reply"), out["outbound"]
		)
		self.assertEqual(outbound.send_outbound(out["outbound"]), "Sent")  # chính tin này không tự chặn
		with self.assertRaises(frappe.ValidationError):
			api.private_reply(row.name, "Lần hai")
		frappe.db.rollback()
		old = now_datetime() - timedelta(days=8)
		self.comment("c2", at=old)
		r2 = comments.find(CH, "c2", ["name"])
		frappe.db.set_value("Omni Inbound Message", r2.name, "received_at", old)
		frappe.db.commit()
		with self.assertRaises(frappe.ValidationError):
			api.private_reply(r2.name)

	def test_adapter_goi_dung_graph(self):
		row = self.comment("c1")
		doc = frappe.get_doc("Omni Channel", CH)
		with (
			mock.patch.object(fb_client.CommentClient, "_request", return_value={"id": "c1_reply"}) as req,
			mock.patch("omni_crm.flags.sandbox", return_value=False),
		):
			got = FacebookCommentAdapter().send(
				OutboundRequest(CH, row.identity, "Dạ", None, "Sale", extras={"quote_mid": "c1"}), doc
			)
		self.assertEqual(got, "c1_reply")
		self.assertEqual(req.call_args.args[:2], ("POST", "/c1/comments"))
		with (
			mock.patch.object(fb_client.CommentClient, "_request", return_value={"message_id": "m1"}) as req,
			mock.patch("omni_crm.flags.sandbox", return_value=False),
		):
			got = FacebookCommentAdapter().send(
				OutboundRequest(
					CH,
					row.identity,
					"Chào",
					None,
					"Sale",
					extras={"quote_mid": "c1", "message_kind": "Nhắn riêng"},
				),
				doc,
			)
		self.assertEqual(got, "m1")
		self.assertEqual(req.call_args.args[:2], ("POST", f"/{PAGE}/messages"))
		self.assertEqual(req.call_args.kwargs["json"]["recipient"], {"comment_id": "c1"})

	def test_an_binh_luan_ghi_trang_thai(self):
		row = self.comment("c1")
		self.assertEqual(api.set_hidden(row.name, 1)["state"], comments.HIDDEN)
		self.assertEqual(api.set_hidden(row.name, 0)["state"], comments.VISIBLE)

	def test_loi_thieu_quyen_noi_ro_quyen(self):
		err = fb_client._explain("reply", MessengerError(200, PERMANENT, "x"))
		self.assertIn("pages_manage_engagement", err.message_vi)
		err = fb_client._explain("comments", MessengerError(10, PERMANENT, "x"))
		self.assertIn("pages_read_user_content", err.message_vi)


class TestBot(CommentCase):
	def batch_of(self, row):
		return frappe.db.get_value("Omni Inbound Message", row.name, "batch_id")

	def test_cong_tac_rieng_va_khong_chay_bot_kich_ban(self):
		row = self.comment("c1")
		batch = self.batch_of(row)
		self.assertTrue(reply.is_comment_batch(batch))
		with (
			mock.patch("omni_crm.flags.fb_comment_bot_mode", return_value="Off"),
			mock.patch("frappe.enqueue") as enq,
		):
			self.assertFalse(reply.enqueue_reply(batch, row.lead))
			self.assertFalse(reply.enqueue_reply(batch, row.lead, script_first=True))
		enq.assert_not_called()
		with mock.patch("omni_crm.flags.fb_comment_bot_mode", return_value="Off"):
			self.assertEqual(reply._reply_batch(batch), "off")
		with (
			mock.patch("omni_crm.flags.fb_comment_bot_mode", return_value="Draft"),
			mock.patch("omni_crm.bot.reply._script_handled") as script,
			mock.patch("omni_crm.bot.reply.make_draft", return_value="NHAP") as draft,
		):
			self.assertEqual(reply._reply_batch(batch), "drafted")
		script.assert_not_called()
		self.assertEqual(draft.call_args.kwargs["mode"], "Draft")
		self.assertEqual(draft.call_args.kwargs["channel_type"], "Facebook Comment")

	def test_tu_gui_chi_khi_che_do_auto(self):
		row = self.comment("c1")
		draft = frappe._dict(
			identity=row.identity, channel=CH, lead=row.lead, batch_id=self.batch_of(row), question_group="X"
		)
		with (
			mock.patch("omni_crm.flags.auto_send_infra_allowed", return_value=True),
			mock.patch("omni_crm.bot.auto_send._group_on", return_value=True),
		):
			with mock.patch("omni_crm.flags.fb_comment_bot_mode", return_value="Draft"):
				self.assertEqual(auto_send._common_checks(draft, now_datetime()), "che_do_bot")
			with (
				mock.patch("omni_crm.flags.fb_comment_bot_mode", return_value="Auto"),
				mock.patch("omni_crm.bot.handoff.bot_active_now", return_value=True),
			):
				self.assertIsNone(auto_send._common_checks(draft, now_datetime()))

	def test_binh_luan_nap_lai_khong_tu_tra_loi(self):
		row = self.comment("c1")
		frappe.db.set_value("Omni Inbound Message", row.name, "sender_profile", json.dumps({"nap_lai": 1}))
		frappe.db.commit()
		with mock.patch("omni_crm.flags.fb_comment_bot_mode", return_value="Auto"):
			self.assertEqual(reply._reply_batch(self.batch_of(row)), "reloaded")

	def test_d3_tu_nhan_rieng_cau_mo_dau(self):
		row = self.comment("c1")
		batch = self.batch_of(row)
		self.assertEqual(private_reply.on_batch(batch, row.lead), "tat")  # chưa lưu = Manual
		with mock.patch("omni_crm.flags.fb_comment_private_reply_mode", return_value="Auto"):
			self.assertEqual(private_reply.on_batch(batch, row.lead), "khoa_ha_tang")
			with (
				mock.patch("omni_crm.flags.auto_send_infra_allowed", return_value=True),
				mock.patch("frappe.enqueue"),
			):
				self.assertEqual(private_reply.on_batch(batch, row.lead), "da_xep")
				self.assertEqual(private_reply.on_batch(batch, row.lead), "da_nhan_gan_day")
		out = frappe.get_all(
			"Omni Outbound Message",
			filters={"channel": CH},
			fields=["source", "message_kind", "reply_to_mid"],
		)
		self.assertEqual(
			[(o.source, o.message_kind, o.reply_to_mid) for o in out], [("System", "Nhắn riêng", "c1")]
		)

	def test_d3_chi_khi_hoi_gia_hoac_san_pham(self):
		self.assertTrue(private_reply.wants_private_reply("Giá bao nhiêu vậy shop", None))
		self.assertTrue(private_reply.wants_private_reply("ib mình nhé", None))
		self.assertTrue(private_reply.wants_private_reply("đẹp quá", "Hỏi phí"))
		self.assertFalse(private_reply.wants_private_reply("Đẹp quá", None))
		self.assertFalse(private_reply.wants_private_reply("giá bao nhiêu", "Khiếu nại"))


class TestPostsAndAccess(CommentCase):
	def test_trang_theo_bai_chi_cho_quan_ly(self):
		row = self.comment("c1")
		data = api.get_post(POST_ID)
		(c,) = data["comments"]
		self.assertEqual((c["name"], c["author"], c["lead"]), (row.name, "Nguyễn Văn A", row.lead))
		self.assertTrue(c["can_reply"] and c["can_hide"])
		self.assertEqual(api.list_posts()["posts"][0]["post_id"], POST_ID)
		make_users()
		frappe.set_user(SALE)
		with self.assertRaises(frappe.PermissionError):
			api.list_posts()
		with self.assertRaises(frappe.PermissionError):
			api.reload_post(POST_ID)

	def test_tab_binh_luan_cua_lead(self):
		row = self.comment("c1")
		with mock.patch("frappe.enqueue"):
			api.reply(row.name, "Dạ em chào anh")
		frappe.db.commit()
		data = api.get_comments("CRM Lead", row.lead)
		(post,) = data["posts"]
		(c,) = post["comments"]
		self.assertEqual(post["post_id"], POST_ID)
		self.assertEqual([r["text"] for r in c["replies"]], ["Dạ em chào anh"])

	def test_cau_trang_tra_loi_tren_facebook_hien_mot_lan(self):
		"""UIUX-P-4: echo đã thành tin ra `Sent` thì tab của Lead và trang theo bài chỉ hiện câu trả lời một lần."""
		row = self.comment("c1")
		self.put("c2", cenv("c2", who=PAGE, name="Miyano", text="Dạ em gửi anh thông tin ạ", parent="c1"))
		self.run_intake()

		def replies(comments_):
			(c,) = [c for c in comments_ if c["comment_id"] == "c1"]
			return [(r["doctype"], r["text"]) for r in c["replies"]]

		# Chưa qua worker: chỉ có bản echo, vẫn hiện ở trang theo bài.
		self.assertEqual(
			replies(api.get_post(POST_ID)["comments"]), [(comments.INBOUND, "Dạ em gửi anh thông tin ạ")]
		)
		work(comments.find(CH, "c2", ["identity_key"]).identity_key)
		frappe.db.commit()
		self.assertEqual(
			frappe.db.count("Omni Outbound Message", {"channel": CH, "external_message_id": "c2"}), 1
		)
		want = [(comments.OUTBOUND, "Dạ em gửi anh thông tin ạ")]
		self.assertEqual(replies(api.get_post(POST_ID)["comments"]), want)
		(post,) = api.get_comments("CRM Lead", row.lead)["posts"]
		self.assertEqual(replies(post["comments"]), want)

	def test_doc_noi_dung_bai_bang_guest(self):
		self.comment("c1")
		data = {
			"message": "Máy rửa tay",
			"permalink_url": "https://facebook.com/x",
			"created_time": "2026-12-03T03:00:00+0000",
		}
		frappe.set_user("Guest")
		try:
			with mock.patch.object(fb_client.CommentClient, "post", return_value=data):
				self.assertEqual(posts.fetch_post(CH, POST_ID), "ok")
		finally:
			frappe.set_user("Administrator")
		post = frappe.get_doc("Omni Facebook Post", POST_ID)
		self.assertEqual(post.message, "Máy rửa tay")
		self.assertEqual(str(post.created_time), local("2026-12-03T03:00:00+00:00"))  # UTC -> giờ của site

	def test_tai_lai_nap_binh_luan_chua_co(self):
		self.comment("c1")  # bài đã có trong CRM (trang theo bài chỉ liệt kê bài có bình luận)
		rows = [
			{
				"id": "g1",
				"message": "Giá sao ạ",
				"from": {"id": USER2, "name": "Trần B"},
				"created_time": "2026-12-03T03:00:00+0000",
			},
			{
				"id": "g2",
				"message": "Dạ",
				"from": {"id": PAGE, "name": "Miyano"},
				"parent": {"id": "g1"},
				"created_time": "2026-12-03T03:05:00+0000",
			},
		]
		with (
			mock.patch.object(fb_client.CommentClient, "post", return_value={}),
			mock.patch.object(fb_client.CommentClient, "comments", return_value=rows),
			mock.patch("frappe.enqueue"),
		):
			stats = api.reload_post(POST_ID)
		self.assertEqual((stats["doc_duoc"], stats["moi"]), (2, 2))
		self.assertEqual(frappe.db.get_value("Omni Facebook Post", POST_ID, "comment_count"), 3)
		g1 = comments.find(CH, "g1", ["event_type", "sender_profile"])
		self.assertEqual(g1.event_type, "message")
		self.assertIn("nap_lai", g1.sender_profile)
		self.assertEqual(comments.find(CH, "g2", ["event_type"]).event_type, "oa_echo")

	def test_adapter_dang_ky(self):
		self.assertIsInstance(get_adapter("Facebook Comment"), FacebookCommentAdapter)


class TestConnectFeed(FrappeTestCase):
	def fields(self, scopes, before):
		doc = frappe._dict(meta_app_id="1", get_password=lambda *a, **k: "s")
		with (
			mock.patch.object(connect, "_app", return_value=("1", "s", "cfg")),
			mock.patch.object(connect, "_grants", return_value=(scopes, [])),
		):
			return connect._fields_to_send(
				None, doc, "tok", before, list(dict.fromkeys([*before, *connect.PAGE_FIELDS]))
			)

	def test_feed_chi_dang_ky_khi_co_quyen_doc_noi_dung(self):
		base = ["pages_show_list", "pages_manage_metadata", "pages_messaging"]
		got = self.fields(base, [])
		self.assertNotIn("feed", got)
		self.assertNotIn("leadgen", got)
		got = self.fields([*base, "pages_read_user_content"], [])
		self.assertIn("feed", got)
		# Page đã có feed (đăng ký trước đó) thì giữ nguyên, không gỡ
		got = self.fields(base, ["feed"])
		self.assertIn("feed", got)

	def test_gio_graph(self):
		self.assertEqual(str(posts.graph_dt("2026-12-03T03:00:00+0000")), local("2026-12-03T03:00:00+00:00"))
		self.assertEqual(
			str(posts.graph_dt("2026-12-03T10:00:00")), "2026-12-03 10:00:00"
		)  # không múi giờ: giữ nguyên
		self.assertIsNone(posts.graph_dt("khong-phai-gio"))
