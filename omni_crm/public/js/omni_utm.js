/*
 * omni_utm.js - giữ UTM / mã click (gclid, gbraid, wbraid, fbclid) rồi gắn vào form gửi về Omni CRM (docs/15 mục 4,
 * docs 44 giai đoạn 3). Không cookie, không gửi dữ liệu đi đâu cho tới khi khách bấm gửi form.
 * - Trong phiên: lưu LẦN TRUY CẬP ĐẦU vào sessionStorage (như trước), không cần khách đồng ý.
 * - 90 ngày (SP2): CHỈ khi khách đã đồng ý cookie phân tích hoặc quảng cáo, lưu lượt bấm quảng cáo GẦN NHẤT vào
 *   localStorage, hết hạn sau 90 ngày. Khách quay lại sau đó mà URL không có mã thì form vẫn mang mã của lượt bấm đó.
 *   Đồng ý đọc từ window.OMNI_UTM.consent() nếu trang tự cung cấp; không có thì đọc localStorage "mvl-consent"
 *   (định dạng banner cookie của website Miyano: {"analytics": bool, "ads": bool}). Chưa đồng ý hoặc đã rút đồng ý:
 *   không lưu, và bản 90 ngày đang có bị xóa ở lần tải trang kế tiếp (trang cũng có thể gọi OmniUtm.forget() ngay).
 * Nhúng: <script src="https://<crm>/assets/omni_crm/js/omni_utm.js" defer></script>
 * Tùy chọn (đặt TRƯỚC script): <script>window.OMNI_UTM = { days: 90, consent: function () { return true; } };</script>
 * Dùng:  OmniUtm.attach(formElement)   // thêm ô ẩn utm_*, gclid, gbraid, wbraid, fbclid, landing_page, referrer, submission_id
 *        OmniUtm.payload()             // hoặc lấy object để tự gửi JSON
 *        OmniUtm.forget()              // khách rút đồng ý: xóa bản 90 ngày
 * Đã chạy thử bằng Node với bộ nhớ giả lập (omni_crm/tests/js/omni_utm_test.js); CHƯA THỬ TRÊN TRANG THẬT.
 */
(function (global) {
	"use strict";
	var KEY = "omni_utm_v1";
	var LONG_KEY = "omni_utm_90d";
	var CONSENT_KEY = "mvl-consent";
	var OPT = global.OMNI_UTM || {};
	var DAYS = Number(OPT.days) > 0 ? Number(OPT.days) : 90;
	var DAY_MS = 86400000;
	var PARAMS = ["utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "gclid", "gbraid", "wbraid", "fbclid"];

	function store(name) {
		try {
			return global[name] || null; // chỉ truy cập thôi cũng có thể ném lỗi khi trình duyệt chặn bộ nhớ
		} catch (e) {
			return null;
		}
	}

	function getJson(name, key) {
		try {
			return JSON.parse(store(name).getItem(key) || "null");
		} catch (e) {
			return null;
		}
	}

	function setJson(name, key, value) {
		try {
			store(name).setItem(key, JSON.stringify(value));
		} catch (e) {
			/* trình duyệt chặn bộ nhớ: bỏ qua, form vẫn gửi được (mất UTM) */
		}
	}

	function consented() {
		try {
			if (typeof OPT.consent === "function") return !!OPT.consent();
		} catch (e) {
			return false;
		}
		var c = getJson("localStorage", CONSENT_KEY);
		return !!(c && (c.analytics === true || c.ads === true));
	}

	function forget() {
		try {
			store("localStorage").removeItem(LONG_KEY);
		} catch (e) {
			/* không có bộ nhớ: không có gì để xóa */
		}
	}

	function readLong() {
		var v = getJson("localStorage", LONG_KEY);
		if (!v || typeof v.ts !== "number" || !v.data) return null;
		if (Date.now() - v.ts > DAYS * DAY_MS || v.ts > Date.now() + DAY_MS) {
			forget(); // quá 90 ngày (hoặc mốc giờ vô lý)
			return null;
		}
		return v.data;
	}

	function fromUrl() {
		var q = new global.URLSearchParams(global.location.search);
		var out = {};
		PARAMS.forEach(function (k) {
			var v = q.get(k);
			if (v) out[k] = v.slice(0, 200);
		});
		return out;
	}

	function hasParam(data) {
		return PARAMS.some(function (k) { return !!data[k]; });
	}

	function uuid() {
		if (global.crypto && global.crypto.randomUUID) return global.crypto.randomUUID();
		return "s-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
	}

	function capture() {
		var touch = fromUrl();
		if (!getJson("sessionStorage", KEY)) {
			// lần truy cập ĐẦU trong phiên
			var data = { landing_page: global.location.href.split("#")[0].slice(0, 500), referrer: (global.document.referrer || "").slice(0, 500) };
			Object.keys(touch).forEach(function (k) { data[k] = touch[k]; });
			setJson("sessionStorage", KEY, data);
		}
		if (!consented()) {
			forget();
			return;
		}
		if (hasParam(touch)) setJson("localStorage", LONG_KEY, { ts: Date.now(), data: touch }); // lượt bấm gần nhất
		else readLong(); // dọn bản đã quá hạn
	}

	function payload() {
		var data = getJson("sessionStorage", KEY) || {};
		var out = {};
		Object.keys(data).forEach(function (k) { out[k] = data[k]; });
		if (!hasParam(out) && consented()) {
			// phiên này vào không qua quảng cáo: dùng lượt bấm đã giữ (trong 90 ngày, khách đã đồng ý)
			var old = readLong();
			if (old) PARAMS.forEach(function (k) { if (old[k]) out[k] = String(old[k]).slice(0, 200); });
		}
		out.submission_id = uuid(); // mỗi lần gửi một mã: gửi lại cùng form không tạo trùng khi dùng lại mã
		return out;
	}

	function attach(form) {
		var data = payload();
		Object.keys(data).forEach(function (k) {
			var input = form.querySelector('input[name="' + k + '"]');
			if (!input) {
				input = global.document.createElement("input");
				input.type = "hidden";
				input.name = k;
				form.appendChild(input);
			}
			input.value = data[k];
		});
	}

	capture();
	global.OmniUtm = { capture: capture, payload: payload, attach: attach, forget: forget };
})(window);
