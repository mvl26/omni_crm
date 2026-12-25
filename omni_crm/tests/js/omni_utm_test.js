// Chạy thử omni_utm.js bằng Node với window giả lập (không cần trình duyệt): node omni_utm_test.js
// test_ui_static.py gọi tệp này khi máy có node. In "OK <số ca>" nếu đạt, thoát mã 1 nếu hỏng.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const assert = require("assert");

const SRC = fs.readFileSync(path.join(__dirname, "../../public/js/omni_utm.js"), "utf8");
const DAY = 86400000;

function memStore(init) {
	const m = new Map(Object.entries(init || {}));
	return {
		getItem: (k) => (m.has(k) ? m.get(k) : null),
		setItem: (k, v) => m.set(k, String(v)),
		removeItem: (k) => m.delete(k),
		_m: m,
	};
}

// Một lần tải trang. local dùng lại giữa các lần (bộ nhớ lâu dài); session mới = phiên mới.
function load({ url, local, session, now, opt }) {
	const realNow = Date.now;
	const win = {
		location: { href: url, search: new URL(url).search },
		document: { referrer: "" },
		URLSearchParams,
		sessionStorage: session || memStore(),
		localStorage: local,
		OMNI_UTM: opt,
		crypto: { randomUUID: () => "uuid-1" },
	};
	win.window = win;
	Date.now = () => now;
	try {
		vm.runInNewContext(SRC, { window: win, Date, JSON, String, Number, Object });
		const p = win.OmniUtm.payload();
		return { win, p };
	} finally {
		Date.now = realNow;
	}
}

const T0 = 1798000000000;
const YES = JSON.stringify({ analytics: true, ads: false, version: "cookie-v1.0" });
const NO = JSON.stringify({ analytics: false, ads: false, version: "cookie-v1.0" });
let n = 0;
function ca(name, fn) {
	fn();
	n++;
}

ca("gbraid/wbraid trong phiên, không cần đồng ý, không ghi localStorage", () => {
	const local = memStore();
	const { p } = load({ url: "https://m.vn/lp?utm_source=google&gbraid=GB1&wbraid=WB1", local, now: T0 });
	assert.strictEqual(p.gbraid, "GB1");
	assert.strictEqual(p.wbraid, "WB1");
	assert.strictEqual(p.utm_source, "google");
	assert.strictEqual(local.getItem("omni_utm_90d"), null);
});

ca("có đồng ý: lượt bấm giữ 90 ngày, phiên sau không mã vẫn mang mã", () => {
	const local = memStore({ "mvl-consent": YES });
	load({ url: "https://m.vn/lp?gbraid=GB2&utm_campaign=c1", local, now: T0 });
	const { p } = load({ url: "https://m.vn/lien-he", local, now: T0 + 89 * DAY });
	assert.strictEqual(p.gbraid, "GB2");
	assert.strictEqual(p.utm_campaign, "c1");
	assert.strictEqual(p.landing_page, "https://m.vn/lien-he");
});

ca("quá 90 ngày: không mang mã và xóa bản cũ", () => {
	const local = memStore({ "mvl-consent": YES });
	load({ url: "https://m.vn/lp?gbraid=GB3", local, now: T0 });
	const { p } = load({ url: "https://m.vn/lien-he", local, now: T0 + 91 * DAY });
	assert.strictEqual(p.gbraid, undefined);
	assert.strictEqual(local.getItem("omni_utm_90d"), null);
});

ca("lượt bấm GẦN NHẤT thay lượt cũ (không trộn mã cũ)", () => {
	const local = memStore({ "mvl-consent": YES });
	load({ url: "https://m.vn/lp?gbraid=OLD&utm_source=google", local, now: T0 });
	load({ url: "https://m.vn/lp?fbclid=FB1&utm_source=facebook", local, now: T0 + DAY });
	const { p } = load({ url: "https://m.vn/lien-he", local, now: T0 + 2 * DAY });
	assert.strictEqual(p.fbclid, "FB1");
	assert.strictEqual(p.utm_source, "facebook");
	assert.strictEqual(p.gbraid, undefined);
});

ca("rút đồng ý: lần tải sau xóa bản 90 ngày, form không mang mã cũ", () => {
	const local = memStore({ "mvl-consent": YES });
	load({ url: "https://m.vn/lp?wbraid=WB4", local, now: T0 });
	local.setItem("mvl-consent", NO);
	const { p } = load({ url: "https://m.vn/lien-he", local, now: T0 + DAY });
	assert.strictEqual(p.wbraid, undefined);
	assert.strictEqual(local.getItem("omni_utm_90d"), null);
});

ca("phiên có mã riêng thì không lấy mã cũ", () => {
	const local = memStore({ "mvl-consent": YES });
	load({ url: "https://m.vn/lp?gbraid=OLD", local, now: T0 });
	const { p } = load({ url: "https://m.vn/lp?gclid=NEW", local, now: T0 + DAY });
	assert.strictEqual(p.gclid, "NEW");
	assert.strictEqual(p.gbraid, undefined);
});

ca("trang tự cung cấp consent() và days", () => {
	const local = memStore();
	const opt = { days: 30, consent: () => true };
	load({ url: "https://m.vn/lp?gbraid=GB5", local, now: T0, opt });
	assert.strictEqual(load({ url: "https://m.vn/x", local, now: T0 + 29 * DAY, opt }).p.gbraid, "GB5");
	assert.strictEqual(load({ url: "https://m.vn/x", local, now: T0 + 31 * DAY, opt }).p.gbraid, undefined);
});

ca("forget() xóa ngay; localStorage bị chặn không làm hỏng form", () => {
	const local = memStore({ "mvl-consent": YES });
	const { win } = load({ url: "https://m.vn/lp?gbraid=GB6", local, now: T0 });
	win.OmniUtm.forget();
	assert.strictEqual(local.getItem("omni_utm_90d"), null);
	const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("blocked"); }, removeItem() { throw new Error("blocked"); } };
	const { p } = load({ url: "https://m.vn/lp?gbraid=GB7", local: broken, now: T0 });
	assert.strictEqual(p.gbraid, "GB7");
	assert.strictEqual(p.submission_id, "uuid-1");
});

ca("giá trị dài bị cắt 200 ký tự", () => {
	const local = memStore({ "mvl-consent": YES });
	const { p } = load({ url: "https://m.vn/lp?gbraid=" + "g".repeat(300), local, now: T0 });
	assert.strictEqual(p.gbraid.length, 200);
});

console.log("OK " + n);
