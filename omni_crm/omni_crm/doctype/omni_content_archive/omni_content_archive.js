// Bản lưu bài đã đăng (ADR 0037): giải mã bản trên MinIO và hiện ra. Console MinIO chỉ thấy bản mã.
frappe.ui.form.on("Omni Content Archive", {
	refresh(frm) {
		frm.disable_save();
		if (frm.doc.trang_thai !== "Đã lưu") {
			frm.dashboard.set_headline(__("Chưa lên kho: hệ thống sẽ thử lại trong vòng 10 phút."), "orange");
			return;
		}
		frm.add_custom_button(__("Mở bản lưu (giải mã)"), () => omni_mo_ban_luu(frm));
	},
});

function omni_mo_ban_luu(frm) {
	frappe.call({ method: "omni_crm.kho_tep.api.xem_ban_luu", args: { name: frm.doc.name }, freeze: true }).then((r) => {
		const m = r.message || {};
		const b = (m.noi_dung || {}).bai || {};
		const esc = frappe.utils.escape_html;
		const nen_tang = ((m.noi_dung || {}).dang_tren || [])
			.map((t) => {
				const link = /^https:\/\//.test(t.link || "") ? `<a href="${esc(t.link)}" target="_blank" rel="noopener noreferrer">${__("Xem bài")}</a>` : "";
				return `<li>${esc(t.nen_tang)} (${esc(t.dinh_dang)}), ${esc(t.dang_luc || "")}: ${esc(t.ma_bai_tren_nen_tang || "")} ${link}</li>`;
			})
			.join("");
		const tep = ((m.noi_dung || {}).tep || [])
			.map((t, i) => {
				const mo = t.trang_thai === "Đã lưu"
					? `<a href="/api/method/omni_crm.kho_tep.api.tai_tep_ban_luu?name=${encodeURIComponent(frm.doc.name)}&stt=${i}" target="_blank" rel="noopener">${__("Mở")}</a>`
					: esc(t.ly_do || "");
				const canh_bao = t.nhan_canh_bao
					? ` <span style="color:#b42318;font-weight:600">${__("Cảnh báo")}: ${esc(t.nhan_canh_bao)} ${__("Quét virus trước khi mở.")}</span>`
					: "";
				return `<li>${esc(t.vai_tro)}: ${esc(t.ten_tep || "")} (${esc(String(t.co || 0))} byte) ${mo}${canh_bao}</li>`;
			})
			.join("");
		const khop = m.khop_csdl ? __("khớp bản chụp trong CRM") : __("KHÁC bản chụp trong CRM: báo IT");
		frappe.msgprint({
			title: __("Bản lưu phiên bản {0} (đã giải mã, {1})", [frm.doc.phien_ban, khop]),
			wide: true,
			indicator: m.khop_csdl ? "green" : "red",
			message: `<p><b>${esc(b.tieu_de || "")}</b></p>
				<pre style="white-space:pre-wrap">${esc(b.noi_dung || "")}</pre>
				<p>${__("Người soạn")}: ${esc(b.nguoi_soan || "")}. ${__("Người duyệt")}: ${esc(b.nguoi_duyet || "")} ${esc(b.duyet_luc || "")}</p>
				<p>${__("Đã đăng trên")}:</p><ul>${nen_tang}</ul>
				<p>${__("Tệp")}:</p><ul>${tep}</ul>`,
		});
	});
}
