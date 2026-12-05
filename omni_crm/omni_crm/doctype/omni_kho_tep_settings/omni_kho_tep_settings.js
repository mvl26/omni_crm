// Kho tệp mã hóa của CRM (ADR 0037, spd/docs/40)
frappe.ui.form.on("Omni Kho Tep Settings", {
	refresh(frm) {
		frm.add_custom_button(__("Kiểm kho"), () => {
			frappe.call({ method: "omni_crm.kho_tep.api.kiem_kho", freeze: true }).then((r) => {
				const rows = (r.message.ket_qua || [])
					.map((x) => `<li>${frappe.utils.escape_html(x.bucket)}: ${x.ok ? __("ghi, đọc, giải mã, xóa được") : frappe.utils.escape_html(x.loi)}</li>`)
					.join("");
				frappe.msgprint({
					title: r.message.ok ? __("Kho tệp dùng được") : __("Kho tệp có lỗi"),
					indicator: r.message.ok ? "green" : "red",
					message: `<ul>${rows}</ul>`,
				});
			});
		});
		frm.add_custom_button(__("Trạng thái"), () => {
			frappe.call({ method: "omni_crm.kho_tep.api.trang_thai" }).then((r) => {
				const m = r.message || {};
				frappe.msgprint({
					title: __("Trạng thái kho tệp"),
					message: `<pre>${frappe.utils.escape_html(JSON.stringify(m, null, 1))}</pre>`,
				});
			});
		});
		frm.add_custom_button(__("Bài đã lưu"), () => frappe.set_route("List", "Omni Content Archive"));
	},
});
