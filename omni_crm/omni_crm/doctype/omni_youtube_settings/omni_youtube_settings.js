// Kênh YouTube của Marketing Hub (ADR 0039): kết nối OAuth, kiểm tra, ngắt kết nối
frappe.ui.form.on("Omni YouTube Settings", {
	onload(frm) {
		const q = frappe.utils.get_query_params();
		if (q.yt_connect === "ok") {
			frappe.show_alert({ message: __("Đã kết nối kênh YouTube"), indicator: "green" });
		} else if (q.yt_connect_error) {
			frappe.msgprint({
				title: __("Chưa kết nối được YouTube"),
				indicator: "red",
				message: __("Google trả về: {0}", [frappe.utils.escape_html(q.yt_connect_error)]),
			});
		}
	},
	refresh(frm) {
		frm.add_custom_button(__("Kết nối kênh YouTube"), () => {
			if (frm.is_dirty() || !frm.doc.client_id) {
				frappe.msgprint(__("Điền Client ID, Client secret rồi Lưu trước khi kết nối"));
				return;
			}
			// Chính sách YouTube III.A: người dùng đồng ý điều khoản trước khi dùng tính năng
			frappe.confirm(
				__(
					"CRM sẽ dùng YouTube API Services để tải video lên kênh và đọc lượt xem, thích, bình luận của video đã đăng. " +
						"Tiếp tục nghĩa là bạn đồng ý {0} và biết Google xử lý dữ liệu theo {1}. " +
						"Thu hồi quyền bất cứ lúc nào bằng nút Ngắt kết nối hoặc tại {2}.",
					[
						'<a href="https://www.youtube.com/t/terms" target="_blank" rel="noopener">Điều khoản dịch vụ YouTube</a>',
						'<a href="http://www.google.com/policies/privacy" target="_blank" rel="noopener">Chính sách quyền riêng tư của Google</a>',
						'<a href="https://security.google.com/settings/security/permissions" target="_blank" rel="noopener">trang quyền của tài khoản Google</a>',
					],
				),
				() => {
					window.location.href = "/api/method/omni_crm.api.youtube_connect.start";
				},
			);
		});
		if (!frm.doc.channel_id) return;
		frm.add_custom_button(__("Kiểm tra kết nối"), () => {
			frappe
				.call({ method: "omni_crm.api.youtube_connect.check", freeze: true })
				.then((r) => {
					const ok = r.message.status === "Đã kết nối";
					frappe.msgprint({
						title: r.message.status,
						indicator: ok ? "green" : "orange",
						message: frappe.utils.escape_html(r.message.message || ""),
					});
				});
		});
		frm.add_custom_button(__("Ngắt kết nối"), () => {
			frappe.confirm(
				__("Thu hồi quyền của CRM trên kênh {0}? CRM xóa mã và số liệu video đã lấy từ YouTube; bài YouTube đã lên lịch sẽ đăng lỗi cho tới khi kết nối lại.", [
					frappe.utils.escape_html(frm.doc.channel_title || frm.doc.channel_id),
				]),
				() =>
					frappe
						.call({ method: "omni_crm.api.youtube_connect.disconnect", freeze: true })
						.then(() => frm.reload_doc()),
			);
		});
	},
});
