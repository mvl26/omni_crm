# ruff: noqa: RUF001
"""docs 44 giai đoạn 3: báo cáo chiến dịch tách theo nền tảng (có YouTube), chi phí mỗi Lead theo chiến dịch và theo video."""

from __future__ import annotations

import io
from datetime import timedelta

import frappe

from omni_crm.marketing import report, rules
from omni_crm.tests.test_v3_10_report import ITEM, PREFIX, TARGET, ReportCase


class NenTangCase(ReportCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Omni Campaign", self.camp.name, {"platform": "Google", "spend": 3000000})

	def yt_target(self, item, views=None, status=rules.T_SUCCESS, days=0) -> str:
		item_status = frappe.db.get_value(ITEM, item, "status")
		frappe.db.set_value(ITEM, item, "status", rules.I_DRAFT)
		doc = frappe.get_doc(
			{
				"doctype": TARGET,
				"content_item": item,
				"platform": rules.YOUTUBE,
				"post_format": "yt_video",
				"scheduled_at": self.when + timedelta(days=days),
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(ITEM, item, "status", item_status)
		values = {"status": status}
		if views is not None:
			values.update(video_views=views, insights_fields="video_views")
		frappe.db.set_value(TARGET, doc.name, values)
		return doc.name

	def src_lead(self, source=None, item=None, ad_platform=None, converted=0, campaign=None) -> str:
		doc = frappe.get_doc(
			{
				"doctype": "CRM Lead",
				"first_name": f"{PREFIX} khách {frappe.generate_hash(length=4)}",
				"omni_campaign": campaign or self.camp.name,
				"omni_content_item": item,
				"omni_utm_source": source,
				"omni_ad_platform": ad_platform,
			}
		).insert(ignore_permissions=True)
		if converted:
			frappe.db.set_value("CRM Lead", doc.name, "converted", 1)
		return doc.name

	def sample(self):
		video = self.item("Video SPD 60 giây")
		self.yt_target(video, views=500)
		self.src_lead("youtube", video, converted=1)
		self.src_lead("YouTube", video)  # utm viết hoa vẫn là YouTube
		self.src_lead("facebook")
		self.src_lead(None, ad_platform="Meta")  # Meta Lead Ads không có utm
		self.src_lead(None)
		return video


class TestLeadPlatform(NenTangCase):
	def test_mapping(self):
		f = report.lead_platform
		self.assertEqual(f("youtube", None), rules.YOUTUBE)
		self.assertEqual(f("yt", None), rules.YOUTUBE)
		self.assertEqual(f("fb", "Google"), rules.FACEBOOK)  # utm thắng omni_ad_platform
		self.assertEqual(f("zalo", None), rules.ZALO)
		self.assertEqual(f("google", None), report.GOOGLE)
		self.assertEqual(f("bao-moi", None), report.OTHER)
		self.assertEqual(f(None, "Meta"), rules.FACEBOOK)
		self.assertEqual(f("", "Website"), report.UNKNOWN)


class TestByPlatform(NenTangCase):
	def test_platform_campaign_and_video_numbers(self):
		video = self.sample()
		bp = report.build({"campaign": self.camp.name})["by_platform"]
		rows = {r["platform"]: r for r in bp["platforms"]}
		self.assertEqual(list(rows), [rules.FACEBOOK, rules.YOUTUBE, report.UNKNOWN])
		self.assertEqual((rows[rules.YOUTUBE]["leads"], rows[rules.YOUTUBE]["deals"]), (2, 1))
		self.assertEqual((rows[rules.YOUTUBE]["posts"], rows[rules.YOUTUBE]["video_views"]), (1, 500))
		self.assertIsNone(rows[rules.YOUTUBE]["reach"])  # chưa có chỉ số: None, không phải 0
		self.assertEqual(rows[rules.FACEBOOK]["leads"], 2)
		self.assertEqual(rows[report.UNKNOWN]["leads"], 1)

		(camp,) = bp["campaigns"]
		self.assertEqual((camp["spend"], camp["leads"], camp["deals"]), (3000000.0, 5, 1))
		self.assertEqual(camp["cost_per_lead"], 600000)
		self.assertIn(f"{rules.YOUTUBE} 2", camp["lead_platforms"])

		(v,) = bp["videos"]
		self.assertEqual((v["name"], v["leads"], v["deals"], v["video_views"]), (video, 2, 1, 500))
		self.assertEqual((v["spend"], v["cost_per_lead"]), (3000000.0, 1500000))

	def test_two_videos_in_campaign_have_no_per_video_cost(self):
		self.sample()
		second = self.item("Video thứ hai")
		self.yt_target(second, views=10, days=40)  # ngoài khoảng ngày vẫn tính là video của chiến dịch
		bp = report.build(
			{"campaign": self.camp.name, "to_date": str((self.when + timedelta(days=1)).date())}
		)["by_platform"]
		self.assertTrue(bp["videos"])
		self.assertTrue(all(v["cost_per_lead"] is None and v["spend"] is None for v in bp["videos"]))

	def test_multi_platform_campaign_has_no_per_video_cost(self):
		self.sample()
		frappe.db.set_value("Omni Campaign", self.camp.name, "platform", "Đa kênh")
		(v,) = report.build({"campaign": self.camp.name})["by_platform"]["videos"]
		self.assertIsNone(v["cost_per_lead"])

	def test_manual_video_draft_without_target_and_campaign_without_posts(self):
		draft = self.item("Video YouTube: SPD đăng tay", status=rules.I_DRAFT)
		self.src_lead("youtube", draft)
		self.src_lead("youtube", draft)
		today = str(frappe.utils.today())
		bp = report.build({"from_date": today, "to_date": today})["by_platform"]
		mine = [c for c in bp["campaigns"] if c["campaign"] == self.camp.name]
		self.assertEqual(len(mine), 1)  # chiến dịch không có bài đã đăng vẫn có dòng
		self.assertEqual(mine[0]["leads"], 2)
		(v,) = [v for v in bp["videos"] if v["name"] == draft]
		self.assertEqual((v["leads"], v["video_views"], v["cost_per_lead"]), (2, None, 1500000))

	def test_platform_filter_keeps_one_row_and_hides_campaign_cost(self):
		self.sample()
		bp = report.build({"campaign": self.camp.name, "platform": rules.YOUTUBE})["by_platform"]
		self.assertEqual([r["platform"] for r in bp["platforms"]], [rules.YOUTUBE])
		(camp,) = bp["campaigns"]
		self.assertEqual((camp["leads"], camp["spend"], camp["cost_per_lead"]), (2, None, None))
		bp = report.build({"campaign": self.camp.name, "platform": rules.FACEBOOK})["by_platform"]
		self.assertEqual(bp["videos"], [])

	def test_no_spend_means_dash(self):
		self.sample()
		frappe.db.set_value("Omni Campaign", self.camp.name, "spend", 0)
		bp = report.build({"campaign": self.camp.name})["by_platform"]
		self.assertIsNone(bp["campaigns"][0]["cost_per_lead"])
		self.assertIsNone(bp["videos"][0]["cost_per_lead"])

	def test_excel_has_platform_and_video_sheets(self):
		from openpyxl import load_workbook

		self.sample()
		wb = load_workbook(io.BytesIO(report.to_xlsx(report.build({"campaign": self.camp.name}))))
		self.assertEqual(wb.sheetnames[-2:], ["Theo nen tang", "Video YouTube"])
		ws = wb["Theo nen tang"]
		values = [[c.value for c in row] for row in ws.iter_rows()]
		self.assertIn([rules.YOUTUBE, 1, "—", "—", "—", 500, 2, 1], values)
		vid = [[c.value for c in row] for row in wb["Video YouTube"].iter_rows()]
		self.assertEqual(vid[1][4:], [2, 1, 3000000, 1500000])
