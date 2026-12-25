"""Báo cáo marketing (V3-10, Prompt 6 mục 2-3). Truy vấn tổng hợp bằng SQL; chỉ số chưa có trả None (giao diện hiện
"—", không hiện 0 gây hiểu nhầm). Cột chỉ số của Omni Content Target là Int (mặc định 0) nên chỉ cộng khi tên chỉ số
có trong `insights_fields`.

Bộ lọc: chiến dịch, nền tảng, từ ngày, đến ngày (theo giờ đăng dự kiến của nền tảng; Lead theo ngày tạo Lead).

Theo nền tảng (docs 44 giai đoạn 3): Lead xếp nền tảng theo `omni_utm_source` (youtube → YouTube, facebook/fb → Facebook,
google → Google, …), thiếu utm thì theo `omni_ad_platform` (Meta Lead Ads → Facebook). Chi phí là "Chi phí thực tế"
(`spend`) của Omni Campaign, nên chi phí mỗi Lead chỉ tính được theo chiến dịch; chi phí mỗi Lead theo video chỉ có khi
chiến dịch nền tảng Google chỉ có một video (chi phí chiến dịch = chi phí video). Chi phí theo từng video cần giai đoạn 4.
"""

from __future__ import annotations

import io
from typing import Any

import frappe
from frappe import _
from frappe.utils import add_days, getdate

from omni_crm.marketing import rules
from omni_crm.marketing.publisher.errors import TERMINAL

ITEM = "Omni Content Item"
TARGET = "Omni Content Target"
DASH = "—"
ENGAGEMENT = ("likes", "comments", "shares")
GOOGLE, OTHER, UNKNOWN = "Google", "Khác", "(không rõ nguồn)"
SOURCE_PLATFORM = {
	**{v: k for k, v in rules.UTM_SOURCE.items()},  # facebook → Facebook, zalo → Zalo OA, tiktok, youtube
	"fb": rules.FACEBOOK,
	"meta": rules.FACEBOOK,
	"instagram": rules.FACEBOOK,
	"ig": rules.FACEBOOK,
	"yt": rules.YOUTUBE,
	"google": GOOGLE,
}
AD_PLATFORM = {"Meta": rules.FACEBOOK, "Google": GOOGLE}
PLATFORM_ORDER = (*rules.PLATFORMS, GOOGLE, OTHER, UNKNOWN)


def _metric(key: str) -> str:
	return f"sum(case when find_in_set('{key}', t.insights_fields) then t.{key} end)"


def _engagement() -> str:
	parts = " + ".join(
		f"case when find_in_set('{k}', t.insights_fields) then t.{k} else 0 end" for k in ENGAGEMENT
	)
	any_known = " or ".join(f"find_in_set('{k}', t.insights_fields)" for k in ENGAGEMENT)
	return f"sum(case when {any_known} then {parts} end)"


def parse_filters(filters: dict | str | None) -> dict[str, Any]:
	"""Chuẩn hóa bộ lọc: campaign, platform, from_date, to_date (ngày)."""
	f = frappe.parse_json(filters) if isinstance(filters, str) else dict(filters or {})
	out: dict[str, Any] = {}
	if f.get("campaign"):
		out["campaign"] = str(f["campaign"])
	if f.get("platform"):
		if f["platform"] not in rules.PLATFORMS:
			frappe.throw(_("Nền tảng không hợp lệ"))
		out["platform"] = f["platform"]
	for key in ("from_date", "to_date"):
		if f.get(key):
			out[key] = getdate(f[key])
	if out.get("from_date") and out.get("to_date") and out["to_date"] < out["from_date"]:
		frappe.throw(_("Đến ngày phải sau Từ ngày"))
	return out


def _target_where(f: dict) -> tuple[str, dict]:
	cond = ["1=1"]
	params: dict[str, Any] = {}
	if f.get("campaign"):
		cond.append("i.campaign = %(campaign)s")
		params["campaign"] = f["campaign"]
	if f.get("platform"):
		cond.append("t.platform = %(platform)s")
		params["platform"] = f["platform"]
	if f.get("from_date"):
		cond.append("t.scheduled_at >= %(from_dt)s")
		params["from_dt"] = f["from_date"]
	if f.get("to_date"):
		cond.append("t.scheduled_at < %(to_dt)s")
		params["to_dt"] = add_days(f["to_date"], 1)
	return " and ".join(cond), params


def post_rows(f: dict) -> list[dict]:
	"""Một dòng mỗi bài: nền tảng, trụ cột, giai đoạn, tiếp cận, tương tác, lượt bấm, số nền tảng thành công/lỗi."""
	where, params = _target_where(f)
	return frappe.db.sql(
		f"""select i.name, i.title, i.status, i.pillar, i.funnel_stage, i.campaign,
			group_concat(distinct t.platform order by t.platform separator ', ') as platforms,
			min(t.scheduled_at) as scheduled_at,
			{_metric("reach")} as reach, {_metric("impressions")} as impressions,
			{_metric("clicks")} as clicks, {_engagement()} as engagement, {_metric("video_views")} as video_views,
			sum(t.status = %(ok)s) as ok_targets, sum(t.status = %(failed)s) as failed_targets
		from `tab{ITEM}` i join `tab{TARGET}` t on t.content_item = i.name
		where {where}
		group by i.name
		order by min(t.scheduled_at) desc""",
		{**params, "ok": rules.T_SUCCESS, "failed": rules.T_FAILED},
		as_dict=True,
	)


def _lead_where(f: dict, campaigns: list[str]) -> tuple[str, dict]:
	cond = ["omni_campaign in %(campaigns)s"]
	params: dict[str, Any] = {"campaigns": tuple(campaigns) or ("",)}
	if f.get("from_date"):
		cond.append("creation >= %(from_dt)s")
		params["from_dt"] = f["from_date"]
	if f.get("to_date"):
		cond.append("creation < %(to_dt)s")
		params["to_dt"] = add_days(f["to_date"], 1)
	return " and ".join(cond), params


def _campaigns(f: dict, rows: list[dict]) -> list[str]:
	if f.get("campaign"):
		return [f["campaign"]]
	return sorted({r.campaign for r in rows})


def lead_counts(f: dict, campaigns: list[str]) -> dict[str, Any]:
	"""Số Lead theo chiến dịch nguồn (và đã chuyển Deal), theo bài đăng nguồn."""
	where, params = _lead_where(f, campaigns)
	total, deals = frappe.db.sql(
		f"select count(*), coalesce(sum(converted), 0) from `tabCRM Lead` where {where}", params
	)[0]
	by_item = dict(
		frappe.db.sql(
			f"""select omni_content_item, count(*) from `tabCRM Lead`
			where {where} and coalesce(omni_content_item, '') != '' group by omni_content_item""",
			params,
		)
	)
	return {"leads": int(total), "deals": int(deals), "by_item": by_item}


def lead_platform(utm_source: str | None, ad_platform: str | None) -> str:
	"""Nền tảng nguồn của một Lead: theo utm_source, thiếu thì theo omni_ad_platform."""
	source = (utm_source or "").strip().lower()
	if source:
		return SOURCE_PLATFORM.get(source, OTHER)
	return AD_PLATFORM.get(ad_platform or "", UNKNOWN)


def _scope_campaigns(f: dict, campaigns: list[str]) -> list[str]:
	"""Chiến dịch cho phần theo nền tảng: chiến dịch có bài trong phạm vi, cộng chiến dịch có Lead trong khoảng ngày
	(chiến dịch quảng cáo YouTube có thể chỉ có bài Nháp, không có nền tảng đăng nên không nằm trong danh sách bài)."""
	if f.get("campaign"):
		return [f["campaign"]]
	cond, params = ["coalesce(omni_campaign, '') != ''"], {}
	if f.get("from_date"):
		cond.append("creation >= %(from_dt)s")
		params["from_dt"] = f["from_date"]
	if f.get("to_date"):
		cond.append("creation < %(to_dt)s")
		params["to_dt"] = add_days(f["to_date"], 1)
	extra = frappe.db.sql_list(
		f"select distinct omni_campaign from `tabCRM Lead` where {' and '.join(cond)}", params
	)
	return sorted(set(campaigns) | set(extra))


def _platform_leads(f: dict, campaigns: list[str]) -> list[dict]:
	"""(nền tảng, chiến dịch, bài, đã thành Deal, số Lead) của các Lead trong phạm vi."""
	where, params = _lead_where(f, campaigns)
	rows = frappe.db.sql(
		f"""select omni_utm_source, omni_ad_platform, omni_campaign, coalesce(omni_content_item, '') as item,
			converted, count(*) as n
		from `tabCRM Lead` where {where}
		group by omni_utm_source, omni_ad_platform, omni_campaign, omni_content_item, converted""",
		params,
		as_dict=True,
	)
	return [
		{
			"platform": lead_platform(r.omni_utm_source, r.omni_ad_platform),
			"campaign": r.omni_campaign,
			"item": r.item,
			"converted": int(r.converted or 0),
			"n": int(r.n),
		}
		for r in rows
	]


def _target_metrics_by_platform(f: dict) -> dict[str, dict]:
	"""Số bài và chỉ số theo nền tảng đăng."""
	where, params = _target_where(f)
	rows = frappe.db.sql(
		f"""select t.platform, count(distinct i.name) as posts,
			{_metric("reach")} as reach, {_metric("clicks")} as clicks, {_engagement()} as engagement,
			{_metric("video_views")} as video_views
		from `tab{ITEM}` i join `tab{TARGET}` t on t.content_item = i.name
		where {where} and t.status = %(ok)s
		group by t.platform""",
		{**params, "ok": rules.T_SUCCESS},
		as_dict=True,
	)
	return {r.platform: r for r in rows}


def _ratio(cost: float | None, n: int) -> float | None:
	return round(cost / n, 0) if cost and n else None


def _campaign_info(campaigns: list[str]) -> dict[str, dict]:
	if not campaigns:
		return {}
	rows = frappe.get_all(
		"Omni Campaign",
		filters={"name": ["in", campaigns]},
		fields=["name", "campaign_name", "platform", "spend"],
	)
	return {r.name: r for r in rows}


def by_platform(f: dict, campaigns: list[str]) -> dict[str, Any]:
	"""Phần "Theo nền tảng": bảng nền tảng, bảng chiến dịch (chi phí mỗi Lead), bảng video YouTube."""
	scope = _scope_campaigns(f, campaigns)
	leads = _platform_leads(f, scope)
	metrics = _target_metrics_by_platform(f)
	only = f.get("platform")

	platforms = []
	for name in PLATFORM_ORDER:
		if only and name != only:
			continue
		rows = [r for r in leads if r["platform"] == name]
		m = metrics.get(name) or {}
		n = sum(r["n"] for r in rows)
		if not n and not m:
			continue
		platforms.append(
			{
				"platform": name,
				"posts": int(m.get("posts") or 0),
				"reach": None if m.get("reach") is None else int(m["reach"]),
				"engagement": None if m.get("engagement") is None else int(m["engagement"]),
				"clicks": None if m.get("clicks") is None else int(m["clicks"]),
				"video_views": None if m.get("video_views") is None else int(m["video_views"]),
				"leads": n,
				"deals": sum(r["n"] for r in rows if r["converted"]),
			}
		)

	info = _campaign_info(scope)
	camp_rows = []
	for name in scope:
		rows = [r for r in leads if r["campaign"] == name and (not only or r["platform"] == only)]
		c = info.get(name) or frappe._dict()
		spend = float(c.spend) if c.spend else None
		n = sum(r["n"] for r in rows)
		per = {}
		for r in rows:
			per[r["platform"]] = per.get(r["platform"], 0) + r["n"]
		camp_rows.append(
			{
				"campaign": name,
				"campaign_name": c.campaign_name or name,
				"platform": c.platform or "",
				"spend": None if only else spend,  # lọc một nền tảng: chi phí chiến dịch không tách được
				"leads": n,
				"deals": sum(r["n"] for r in rows if r["converted"]),
				"cost_per_lead": None if only else _ratio(spend, n),
				"lead_platforms": ", ".join(f"{k} {v}" for k, v in sorted(per.items())),
			}
		)

	return {"platforms": platforms, "campaigns": camp_rows, "videos": youtube_videos(f, scope, leads, info)}


def youtube_videos(f: dict, scope: list[str], leads: list[dict], info: dict[str, dict]) -> list[dict]:
	"""Mỗi video YouTube một dòng: bài có nền tảng YouTube, hoặc bài có Lead nguồn youtube (video đăng tay, bài Nháp)."""
	if f.get("platform") and f["platform"] != rules.YOUTUBE:
		return []
	yt_leads: dict[str, list[dict]] = {}
	for r in leads:
		if r["platform"] == rules.YOUTUBE and r["item"]:
			yt_leads.setdefault(r["item"], []).append(r)
	where, params = _target_where({**f, "platform": rules.YOUTUBE})
	posted = frappe.db.sql(
		f"""select i.name, {_metric("video_views")} as video_views
		from `tab{ITEM}` i join `tab{TARGET}` t on t.content_item = i.name
		where {where} group by i.name""",
		params,
		as_dict=True,
	)
	views = {r.name: r.video_views for r in posted}
	names = sorted(set(views) | set(yt_leads))
	if not names:
		return []
	items = {
		r.name: r
		for r in frappe.get_all(
			ITEM, filters={"name": ["in", names]}, fields=["name", "title", "campaign", "utm_content"]
		)
	}
	per_campaign = _video_counts({it.campaign for it in items.values()}, names, items)
	out = []
	for name in names:
		it = items.get(name)
		if not it or (scope and it.campaign not in scope):
			continue
		c = info.get(it.campaign) or frappe._dict()
		n = sum(r["n"] for r in yt_leads.get(name, []))
		# chi phí chiến dịch là chi phí của video chỉ khi chiến dịch Google có đúng một video
		own_cost = c.platform == GOOGLE and per_campaign.get(it.campaign) == 1 and bool(c.spend)
		v = views.get(name)
		out.append(
			{
				"name": name,
				"title": it.title,
				"campaign": it.campaign,
				"utm_content": it.utm_content or "",
				"video_views": None if v is None else int(v),
				"leads": n,
				"deals": sum(r["n"] for r in yt_leads.get(name, []) if r["converted"]),
				"spend": float(c.spend) if own_cost else None,
				"cost_per_lead": _ratio(float(c.spend), n) if own_cost else None,
			}
		)
	return sorted(out, key=lambda r: (-r["leads"], r["title"] or ""))


def _video_counts(campaigns: set[str], names: list[str], items: dict) -> dict[str, int]:
	"""Số video có thể có của mỗi chiến dịch, đếm rộng để không gán nhầm cả chi phí chiến dịch cho một video:
	bài có nền tảng YouTube (mọi trạng thái, mọi ngày) + bài chưa có nền tảng nào (video đăng tay là bài Nháp) + bài
	đang có Lead nguồn youtube."""
	if not campaigns:
		return {}
	rows = frappe.db.sql(
		f"""select i.campaign, i.name from `tab{ITEM}` i
		where i.campaign in %(c)s and (
			exists (select 1 from `tab{TARGET}` t where t.content_item = i.name and t.platform = %(yt)s)
			or not exists (select 1 from `tab{TARGET}` t where t.content_item = i.name))""",
		{"c": tuple(campaigns), "yt": rules.YOUTUBE},
	)
	seen = {(c, n) for c, n in rows} | {(items[n].campaign, n) for n in names if n in items}
	out: dict[str, int] = {}
	for c, _n in seen:
		out[c] = out.get(c, 0) + 1
	return out


def _sum(values: list) -> int | None:
	known = [v for v in values if v is not None]
	return int(sum(known)) if known else None


def errors(f: dict) -> list[dict]:
	"""Lỗi đăng tải gom theo loại lỗi và câu lỗi; lỗi quyền/token (terminal) kèm cờ mở Thiết lập > Mạng xã hội."""
	where, params = _target_where(f)
	rows = frappe.db.sql(
		f"""select t.error_type, t.last_error, count(*) as count, max(t.modified) as last_at,
			group_concat(distinct t.platform separator ', ') as platforms
		from `tab{TARGET}` t join `tab{ITEM}` i on i.name = t.content_item
		where {where} and t.status = %(failed)s
		group by t.error_type, t.last_error
		order by count(*) desc""",
		{**params, "failed": rules.T_FAILED},
		as_dict=True,
	)
	for r in rows:
		r["permission"] = r.error_type == TERMINAL
	return rows


def build(filters: dict | str | None) -> dict[str, Any]:
	"""Toàn bộ số liệu trang Báo cáo marketing."""
	f = parse_filters(filters)
	rows = post_rows(f)
	campaigns = _campaigns(f, rows)
	leads = lead_counts(f, campaigns)
	ok = sum(int(r.ok_targets or 0) for r in rows)
	failed = sum(int(r.failed_targets or 0) for r in rows)
	posts = []
	for r in rows:
		posts.append(
			{
				"name": r.name,
				"title": r.title,
				"campaign": r.campaign,
				"platforms": r.platforms,
				"pillar": r.pillar or "",
				"funnel_stage": r.funnel_stage or "",
				"scheduled_at": r.scheduled_at,
				"reach": None if r.reach is None else int(r.reach),
				"engagement": None if r.engagement is None else int(r.engagement),
				"clicks": None if r.clicks is None else int(r.clicks),
				"video_views": None if r.video_views is None else int(r.video_views),
				"leads": int(leads["by_item"].get(r.name, 0)),
				"status": r.status,
			}
		)
	pillars: dict[str, dict] = {}
	for p in posts:
		key = p["pillar"] or _("(chưa gán)")
		row = pillars.setdefault(key, {"pillar": key, "posts": 0, "engagement": [], "leads": 0})
		row["posts"] += 1
		row["engagement"].append(p["engagement"])
		row["leads"] += p["leads"]
	funnel_total = len(posts)
	funnel = []
	for stage in ("Nhận biết", "Cân nhắc", "Chuyển đổi"):
		n = sum(1 for p in posts if p["funnel_stage"] == stage)
		funnel.append(
			{
				"stage": stage,
				"posts": n,
				"percent": round(100 * n / funnel_total, 1) if funnel_total else None,
			}
		)
	statuses = [p["status"] for p in posts]
	return {
		"filters": {k: str(v) for k, v in f.items()},
		"campaigns": campaigns,
		"cards": {
			"total_posts": len(posts),
			"published_posts": sum(1 for s in statuses if s in (rules.I_PUBLISHED, rules.I_PARTIAL)),
			"waiting_review": sum(1 for s in statuses if s == rules.I_REVIEW),
			"processing": sum(1 for s in statuses if s in (rules.I_SCHEDULED, rules.I_PROCESSING)),
			"success_rate": round(100 * ok / (ok + failed), 1) if (ok + failed) else None,
			"reach": _sum([p["reach"] for p in posts]),
			"engagement": _sum([p["engagement"] for p in posts]),
			"video_views": _sum([p["video_views"] for p in posts]),
			"leads": leads["leads"],
			"deals": leads["deals"],
		},
		"pillars": [
			{**v, "engagement": _sum(v["engagement"])}
			for v in sorted(pillars.values(), key=lambda x: x["pillar"])
		],
		"funnel": funnel,
		"posts": posts,
		"errors": errors(f),
		"by_platform": by_platform(f, campaigns),
	}


def _cell(v: Any) -> Any:
	return DASH if v is None or v == "" else v


def to_xlsx(data: dict) -> bytes:
	"""Tệp Excel 6 trang: Tổng quan, Bài đăng, Trụ cột & phễu, Lỗi đăng tải, Theo nền tảng, Video YouTube.
	Chỉ số chưa có ghi "—"."""
	from openpyxl import Workbook

	wb = Workbook()
	ws = wb.active
	ws.title = "Tong quan"
	c = data["cards"]
	ws.append([_("Chỉ số"), _("Giá trị")])
	for label, key in (
		(_("Tổng bài"), "total_posts"),
		(_("Đã đăng"), "published_posts"),
		(_("Chờ duyệt"), "waiting_review"),
		(_("Đang lên lịch / xử lý"), "processing"),
		(_("Tỷ lệ đăng thành công (%)"), "success_rate"),
		(_("Lượt tiếp cận"), "reach"),
		(_("Lượt tương tác"), "engagement"),
		(_("Lượt xem video"), "video_views"),
		(_("Lead từ chiến dịch"), "leads"),
		(_("Lead đã thành Deal"), "deals"),
	):
		ws.append([label, _cell(c[key])])
	ws.append([])
	ws.append([_("Bộ lọc"), ", ".join(f"{k}={v}" for k, v in data["filters"].items()) or _("(tất cả)")])
	ws = wb.create_sheet("Bai dang")
	ws.append(
		[_("Bài viết"), _("Chiến dịch"), _("Kênh"), _("Trụ cột"), _("Giai đoạn"), _("Giờ đăng"),
		 _("Tiếp cận"), _("Tương tác"), _("Lượt bấm"), _("Lượt xem video"), _("Lead"), _("Trạng thái")]
	)  # fmt: skip
	for p in data["posts"]:
		ws.append(
			[p["title"], p["campaign"], p["platforms"], _cell(p["pillar"]), _cell(p["funnel_stage"]),
			 str(p["scheduled_at"] or ""), _cell(p["reach"]), _cell(p["engagement"]), _cell(p["clicks"]),
			 _cell(p["video_views"]), p["leads"], p["status"]]
		)  # fmt: skip
	ws = wb.create_sheet("Tru cot va pheu")
	ws.append([_("Trụ cột"), _("Số bài"), _("Tương tác"), _("Lead")])
	for p in data["pillars"]:
		ws.append([p["pillar"], p["posts"], _cell(p["engagement"]), p["leads"]])
	ws.append([])
	ws.append([_("Giai đoạn phễu"), _("Số bài"), _("%")])
	for p in data["funnel"]:
		ws.append([p["stage"], p["posts"], _cell(p["percent"])])
	ws = wb.create_sheet("Loi dang tai")
	ws.append([_("Loại lỗi"), _("Câu lỗi"), _("Nền tảng"), _("Số lần"), _("Gần nhất")])
	for e in data["errors"]:
		ws.append([_cell(e.error_type), _cell(e.last_error), e.platforms, e.count, str(e.last_at or "")])
	bp = data.get("by_platform") or {"platforms": [], "campaigns": [], "videos": []}
	ws = wb.create_sheet("Theo nen tang")
	ws.append(
		[_("Nền tảng"), _("Số bài"), _("Tiếp cận"), _("Tương tác"), _("Lượt bấm"), _("Lượt xem video"),
		 _("Lead"), _("Lead đã thành Deal")]
	)  # fmt: skip
	for p in bp["platforms"]:
		ws.append(
			[p["platform"], p["posts"], _cell(p["reach"]), _cell(p["engagement"]), _cell(p["clicks"]),
			 _cell(p["video_views"]), p["leads"], p["deals"]]
		)  # fmt: skip
	ws.append([])
	ws.append(
		[_("Chiến dịch"), _("Nền tảng chiến dịch"), _("Chi phí thực tế"), _("Lead"), _("Lead đã thành Deal"),
		 _("Chi phí mỗi Lead"), _("Lead theo nền tảng")]
	)  # fmt: skip
	for c in bp["campaigns"]:
		ws.append(
			[c["campaign_name"], _cell(c["platform"]), _cell(c["spend"]), c["leads"], c["deals"],
			 _cell(c["cost_per_lead"]), _cell(c["lead_platforms"])]
		)  # fmt: skip
	ws = wb.create_sheet("Video YouTube")
	ws.append(
		[_("Video (bài)"), _("Chiến dịch"), _("Mã bài"), _("Lượt xem (CRM)"), _("Lead từ YouTube"),
		 _("Lead đã thành Deal"), _("Chi phí"), _("Chi phí mỗi Lead")]
	)  # fmt: skip
	for v in bp["videos"]:
		ws.append(
			[v["title"], v["campaign"], _cell(v["utm_content"]), _cell(v["video_views"]), v["leads"], v["deals"],
			 _cell(v["spend"]), _cell(v["cost_per_lead"])]
		)  # fmt: skip
	ws.append([])
	ws.append(
		[
			_(
				"Chi phí theo video chỉ có khi chiến dịch nền tảng Google chỉ có một video; chi phí từng video cần giai đoạn 4."
			)
		]
	)
	buf = io.BytesIO()
	wb.save(buf)
	return buf.getvalue()
