"""V2-01 (E6, ADR 0006): mọi job nền Omni chạy được bằng người dùng Guest như worker RQ thật.

Job do webhook đẩy ra thừa hưởng người dùng Guest; job do sale đẩy ra thừa hưởng người dùng đó; tác vụ theo lịch chạy bằng
Administrator. Test này (1) dò mã nguồn để mọi chỗ `frappe.enqueue(` mới buộc phải đăng ký ở đây, (2) chạy từng điểm vào
bằng Guest.
"""

import re
from pathlib import Path
from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from omni_crm.bot import analyze, reply
from omni_crm.channels.telephony import callbacks
from omni_crm.pipeline import outbound, worker
from omni_crm.tests.test_outbound import OutboundTestCase

APP = Path(__file__).resolve().parent.parent

# Điểm vào của job -> tệp chứa lời gọi enqueue. Thêm job mới = thêm dòng ở đây và test chạy bằng Guest bên dưới.
ENQUEUE_SITES = {
	# pipeline.worker.process_identity; script.gather.run (bot kịch bản, gom tin: do webhook đẩy ra, test Guest bên dưới)
	"omni_crm/ingest/gateway.py": 2,
	"omni_crm/pipeline/outbound.py": 1,  # pipeline.outbound.send_outbound
	"omni_crm/bot/analyze.py": 1,  # bot.analyze.analyze_batch
	# kho_tep.luu_bai.luu_bai (ADR 0037, hook on_update của bài đã đăng; test Guest: test_v3_37_kho_tep::TestLuuBai)
	"omni_crm/kho_tep/luu_bai.py": 1,
	"omni_crm/bot/reply.py": 1,  # bot.reply.reply_batch
	"omni_crm/channels/telephony/callbacks.py": 1,  # channels.telephony.callbacks.process_missed_call
	"omni_crm/prospect/importer.py": 1,  # prospect.importer.run_job (V2-03; test Guest: test_prospect_import::TestJobAndAccess)
	"omni_crm/crm_bridge/fast_email.py": 1,  # crm_bridge.fast_email.send (test Guest: test_fast_email)
	"omni_crm/intake_files/runner.py": 1,  # intake_files.runner.run qua kick (test Guest: test_intake_files_integration)
	"omni_crm/channels/facebook_comment/posts.py": 1,  # ADR 0038: posts.fetch_post (test Guest: test_facebook_comment)
	# Job do người dùng đã đăng nhập hoặc tác vụ theo lịch đẩy ra (không phải webhook), chạy bằng người đó / Administrator:
	"omni_crm/script/brain.py": 1,  # script.brain.sync_document (doc_event của Omni Script Node)
	"omni_crm/marketing/kb.py": 1,  # marketing.kb.index_document (người sửa tài liệu Kho tri thức)
	"omni_crm/marketing/planner.py": 1,  # marketing.planner.run_turn (người chat với trợ lý marketing)
	"omni_crm/marketing/api.py": 1,  # marketing.scoring.score_item (API, người dùng bấm chấm điểm bài)
	"omni_crm/marketing/publisher/dispatch.py": 1,  # marketing.publisher.run.publish_target (lịch dispatch_due)
}


class TestEnqueueRegistry(FrappeTestCase):
	def test_every_enqueue_call_site_is_registered(self):
		found: dict[str, int] = {}
		for path in APP.rglob("*.py"):
			rel = path.relative_to(APP.parent).as_posix()
			if "/tests/" in rel:
				continue
			n = len(re.findall(r"^\s*frappe\.enqueue\(", path.read_text(encoding="utf-8"), flags=re.M))
			if n:
				found[rel] = n
		self.assertEqual(found, ENQUEUE_SITES)


class TestJobsRunAsGuest(OutboundTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.set_user, "Administrator")

	def test_process_identity_as_guest(self):
		frappe.set_user("Guest")
		self.assertIn(worker.process_identity("Zalo OA:khong-co-ai", debounce_seconds=0), ("idle", "done"))

	def test_script_gather_as_guest(self):
		from omni_crm.script import gather

		frappe.set_user("Guest")
		self.assertIn(gather.run("Zalo OA:khong-co-ai"), ("idle", "done"))

	def test_bot_jobs_as_guest_do_not_raise_permission_error(self):
		frappe.set_user("Guest")
		analyze.analyze_batch("khong-co-lo")
		self.assertIsInstance(reply.reply_batch("khong-co-lo"), str)

	def test_missed_call_job_as_guest(self):
		frappe.set_user("Guest")
		callbacks.process_missed_call("OCALL-khong-co", None)  # không có cuộc gọi: không ném PermissionError
		self.assertEqual(frappe.session.user, "Guest")  # trả lại người dùng cũ

	def test_send_outbound_job_as_guest_sandbox(self):
		self.sandbox(True)
		name = self.queue()
		frappe.set_user("Guest")
		with mock.patch("frappe.enqueue"):
			self.assertEqual(outbound.send_outbound(name), "Sent")
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Omni Outbound Message", name, "status"), "Sent")
