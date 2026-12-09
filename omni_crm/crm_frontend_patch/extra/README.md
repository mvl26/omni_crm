# Bản vá giao diện bổ sung (áp tay, không qua apply.sh)

`bot-drafts-crm.patch` (V3-13): khung nháp bot trong tab Zalo của Lead/Deal (`BotDrafts.vue` + một chỗ gắn trong
`ZaloTab.vue`), để sale duyệt nháp ngay trong app CRM thay vì Hộp thư Desk.

- Tạo trên `ZaloTab.vue` đang chạy ở máy chủ miyano ngày 2026-11-16. Bản này gồm cả thay đổi chưa commit của người
  khác trong `0001-zalo-tab.patch`, nên KHÔNG đặt tên `NNNN-*.patch`. Nếu đặt vậy, `apply.sh` sẽ tự áp nó lên cây sạch và từ chối.
- Áp tay sau 0001/0002, tại `apps/crm`: `git apply <đường dẫn>/bot-drafts-crm.patch`, rồi chạy `../omni_crm/omni_crm/crm_frontend_patch/build.sh`.
- Gỡ: `git apply -R <đường dẫn>/bot-drafts-crm.patch`, rồi build lại.
- Khi người phụ trách 0001 commit bản mới, nên gộp bản vá này vào 0001.

## `demo-calendar.patch` (trang "Lịch demo")

Trang riêng `/crm/demo-calendar` (mục "Lịch demo" ở thanh bên, dưới "Call Logs"): lưới tháng giống trang "Lịch đăng
content", mỗi lịch demo là một dòng trong ô ngày, bấm vào mở Lead. Dữ liệu từ `omni_crm.api.script.demo_calendar`
(đọc `CRM Lead.omni_demo_at`); khung của Lead người xem không được đọc chỉ hiện "Đã kín".

- Thêm tệp mới `frontend/src/pages/DemoCalendar.vue`, một route trong `router.js` và một dòng trong `AppSidebar.vue`.
- Tạo trên `router.js` / `AppSidebar.vue` ĐANG CHẠY ở máy chủ miyano ngày 2026-11-18 (đã có 0001 + 0002 + thay đổi chưa
  commit của người khác), nên KHÔNG đặt tên `NNNN-*.patch` và không áp được lên crm sạch.
- Áp tay sau 0001/0002, tại `apps/crm`: `git apply <đường dẫn>/demo-calendar.patch`, rồi `build.sh`.
- Gỡ: `git apply -R <đường dẫn>/demo-calendar.patch`, rồi build lại.

## `export-campaign.patch` (nút "Xuất Excel" và "Xuất Word" ở trang chiến dịch)

Thêm nút **Xuất Excel** và **Xuất Word** vào trang `/crm/marketing/campaigns/<chiến dịch>`: tải tệp `.xlsx` / `.docx` gồm nội dung từng bài, lịch
đăng, link bài và ảnh nhúng (`omni_crm.marketing.api.export_campaign`, đọc nội dung và ảnh từ kho MinIO, ADR 0036).

- Sửa một tệp: `frontend/src/pages/marketing/MarketingCampaign.vue` (tệp do 0002 tạo). Tạo trên bản của 0002 ngày
  2026-12-02; để ở `extra/` để không phải gỡ và áp lại 0002 trên máy chủ.
- Áp tay sau 0002, tại `apps/crm`: `git apply <đường dẫn>/export-campaign.patch`, rồi `build.sh`.
- Gỡ: `git apply -R <đường dẫn>/export-campaign.patch`, rồi build lại.
- Chưa build thì vẫn tải được tệp bằng địa chỉ
  `/api/method/omni_crm.marketing.api.export_campaign?name=<tên chiến dịch>&fmt=xlsx` (hoặc `fmt=docx`) khi đã đăng nhập.

## `kb-delete.patch` (nút xóa tài liệu ở trang Kho tri thức)

Thêm nút thùng rác ở mỗi dòng tài liệu của `/crm/marketing/kb` và hộp hỏi lại trước khi xóa. Gọi
`frappe.client.delete` trên `Omni KB Document`: Frappe kiểm quyền `delete` (Marketing Manager, Omni Admin, System
Manager), `on_trash` xóa các `Omni KB Chunk` và tăng phiên bản kho, tệp nguồn đính kèm bị xóa theo. Nút chỉ hiện khi
`kb_overview` trả `can_delete`. Marketing User không thấy nút (muốn ngừng dùng thì tắt công tắc "Dùng").

- Sửa một tệp: `frontend/src/pages/marketing/MarketingKB.vue` (tệp do 0002 tạo), tạo trên bản của 0002 ngày 2026-12-02.
- Áp tay sau 0002, tại `apps/crm`: `git apply <đường dẫn>/kb-delete.patch`, rồi `build.sh`.
- Gỡ: `git apply -R <đường dẫn>/kb-delete.patch`, rồi build lại.


## `pipeline.patch` (view "Phễu" của trang Leads: phễu Lạnh/Ấm/Nóng, hộp thư hội thoại, lọc theo kênh; ADR 0037)

Thêm view **Phễu** vào trang Leads (`/crm/leads/view/pipeline`, mở mặc định khi bấm "Leads" ở menu trái; List, Kanban,
Group By giữ nguyên). Hai tab `?sub=pipeline|inbox`, nút "Tất cả kênh" lọc theo `Omni Channel`. Gọi
`omni_crm.api.pipeline.*`; khung chat dùng lại `ZaloTab.vue` / `MessengerTab.vue`.

- Tệp mới: `frontend/src/pages/LeadsPipeline.vue`, `frontend/src/components/Pipeline/*.vue` (5 tệp),
  `frontend/src/composables/pipeline.js`, `frontend/src/utils/pipeline.js`, `frontend/tests/unit/pipeline.test.js`.
  Sửa vài dòng: `frontend/src/pages/Leads.vue`, `frontend/src/components/ViewControls.vue`, `frontend/src/router.js`.
- Tạo ngày 2026-12-09 trên bản giao diện đang chạy ở máy chủ (0001 + 0002 + các patch `extra/` + tab Messenger).
- Cần trước: `bench migrate` (hai trường `omni_temperature`, `omni_estimated_value` và patch `v3.lead_temperature`).
- Áp tay tại `apps/crm`: `git apply <đường dẫn>/pipeline.patch`, rồi `build.sh`.
- Gỡ: `git apply -R <đường dẫn>/pipeline.patch`, rồi build lại.
