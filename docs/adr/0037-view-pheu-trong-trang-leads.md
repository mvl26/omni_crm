# ADR 0037: View "Phễu" trong trang Leads (phễu Lạnh/Ấm/Nóng, hộp thư hội thoại, lọc theo kênh)

Ngày: 2026-12-09. Trạng thái: đã làm, đã thử trên máy dev; chưa đưa lên site thật.

## Bối cảnh

Người phụ trách muốn sale làm việc trên một màn hình kiểu "Sales CRM pipeline": ba cột Khách lạnh / Khách ấm / Khách nóng,
hộp thư hội thoại gộp các kênh và bộ lọc theo tài khoản kênh. Nguyên tắc đã chốt: gắn vào giao diện gốc của Frappe CRM
(menu trái, trang Leads), không làm giao diện riêng, dùng lại cơ chế bản vá giao diện đã dùng cho tab Zalo (ADR 0016)
và Marketing Hub.

## Quyết định

1. **Không thêm DocType.** Hai Custom Field trên `CRM Lead` (fixtures): `omni_temperature` (Select Lạnh/Ấm/Nóng, mặc định
   Lạnh) quyết định cột; `omni_estimated_value` (Currency) là "Dự toán đơn". Patch `v3.lead_temperature` khởi tạo một
   lần: New, Contacted là Lạnh; Nurture là Ấm; Qualified là Nóng.
2. **Trạng thái Lead không đổi nghĩa.** Chip "Tiến độ" là `status` của Lead. Lead `Converted`, `Unqualified`, `Junk` hoặc
   đã gộp (`omni_merged_into`) không hiện trên phễu. Nút thùng rác đặt `status = Junk` (kèm `lost_reason = Other` vì
   CRM bắt buộc lý do với trạng thái loại "Lost"), không xóa bản ghi. "Hoàn tác" ngay sau khi loại gọi `restore`: chỉ
   nhận Lead đang Junk, đưa về trạng thái cũ (không thuộc nhóm ẩn), gỡ lý do mất khách khi chính `discard` đã đặt.
3. **API riêng `omni_crm.api.pipeline`**, mọi truy vấn Lead qua `frappe.get_list` (quyền của người đăng nhập), ghi Lead
   qua `doc.save()`. `channels` là ngoại lệ có chủ đích: trả tên, tên hiển thị, loại của kênh đang bật cho mọi người
   dùng CRM, không trả token hay secret. `board` trả kèm `summary` (số khách, tổng dự toán, số khách có việc quá hạn,
   số khách chưa có việc, số khách từng cột) tính trên cả phễu theo tìm kiếm và kênh; `board`/`column` nhận
   `task_filter` (`overdue`/`notask`) để lọc trước khi chia trang.
4. **Hộp thư dùng lại tab Zalo và tab Messenger** đang có (cùng API gửi tin, cùng các chặn). Kênh không nhắn được từ
   CRM (email, form, Lead Ads, tổng đài) hiện luồng chỉ đọc và dẫn về trang Lead.
5. **"Chưa đọc" lưu theo người dùng** trong User Settings của Frappe (khóa `omni_inbox_read`), không thêm bảng: một
   hội thoại chưa đọc khi tin cuối là của khách và đến sau lần người đó mở hội thoại gần nhất.
6. **Gửi ưu đãi hàng loạt** đi qua `inbox.send_zalo` / `inbox.send_messenger` (tạo `Omni Outbound Message`), tối đa 200
   khách mỗi lần, không bao giờ tự xác nhận tin Zalo trả phí; khách ngoài khung miễn phí, bị chặn hoặc không có kênh
   chat được đếm và báo lại.
7. **Giao diện** là bản vá `crm_frontend_patch/extra/pipeline.patch` (trang `LeadsPipeline.vue`, thư mục
   `components/Pipeline/`, vài dòng trong `Leads.vue`, `ViewControls.vue`, `router.js`). Route
   `/crm/leads/view/pipeline`, tab lưu ở `?sub=pipeline|inbox`; bấm "Leads" ở menu trái mở view này trừ khi người
   dùng đã tự chọn view mặc định khác. Giao diện theo hệ thiết kế /crm mới là bản vá thứ hai
   `extra/pipeline-giao-dien.patch`, áp sau `pipeline.patch`.

## Chưa làm

- Tab "AI phản hồi bình luận": omni_crm chưa có chức năng trả lời bình luận nên tab được ẩn.
- Tin mới đẩy realtime tới người phụ trách và người được giao của Lead (sự kiện `omni_inbox_update` có sẵn); người
  khác thấy tin mới sau tối đa 30 giây (tự tải lại).

## Tắt

Gỡ bản vá giao diện rồi build lại (xem `crm_frontend_patch/extra/README.md`). Hai trường và API ở lại không gây ảnh
hưởng khi không có giao diện gọi.
