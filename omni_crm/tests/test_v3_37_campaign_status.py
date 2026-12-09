"""Chiến dịch Nháp tự sang Đang chạy khi bài đầu tiên được duyệt (người phụ trách yêu cầu 03/12/2026)."""

from __future__ import annotations

import frappe

from omni_crm.marketing import approval, rules
from omni_crm.tests.test_v3_10_marketing import MarketingCase

CAMPAIGN = "Omni Campaign"


class TestCampaignStatus(MarketingCase):
	def _approve(self, campaign: str) -> None:
		it = self.item(campaign)
		self.target(it, rules.ZALO)
		approval.submit(it)
		frappe.set_user(self.manager)
		approval.approve(it)
		frappe.set_user("Administrator")

	def test_draft_campaign_runs_after_first_approval(self):
		c = self.campaign()
		self.assertEqual(frappe.db.get_value(CAMPAIGN, c, "status"), "Nháp")
		self._approve(c)
		self.assertEqual(frappe.db.get_value(CAMPAIGN, c, "status"), "Đang chạy")

	def test_submit_alone_keeps_draft(self):
		c = self.campaign()
		it = self.item(c)
		self.target(it, rules.ZALO)
		approval.submit(it)
		self.assertEqual(frappe.db.get_value(CAMPAIGN, c, "status"), "Nháp")

	def test_paused_campaign_is_not_touched(self):
		c = self.campaign(status="Tạm dừng")
		self._approve(c)
		self.assertEqual(frappe.db.get_value(CAMPAIGN, c, "status"), "Tạm dừng")
