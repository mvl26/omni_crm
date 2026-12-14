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

## `pipeline-giao-dien.patch` (giao diện view "Phễu" theo hệ thiết kế /crm; áp SAU `pipeline.patch`)

Vẽ lại giao diện view Phễu của `pipeline.patch` cho khớp giao diện /crm mới (frappe-ui + Tailwind, màu lấy từ token
`surface-*`/`ink-*`/`outline-*`, chạy được cả nền sáng lẫn tối). Không đổi API, DocType, quyền hay nghiệp vụ: vẫn gọi đúng
các hàm `omni_crm.api.pipeline.*` mà `pipeline.patch` đang gọi, với cùng tham số.

- Thanh tab Phễu / Hộp thư dạng gạch chân (trên điện thoại rút gọn thành "Phễu" / "Hộp thư"). Tab Hộp thư hiện số hội
  thoại chưa đọc. "Tất cả kênh" vẫn nằm ở thanh tab cho cả hai tab.
- Thêm dải tổng quan: số khách trong phễu, tổng dự toán, thanh phân bổ theo cột, và ba ô bấm để lọc là "Việc quá hạn",
  "Chưa có việc", "Tin chưa đọc" (ô cuối mở Hộp thư). Số khách và phân bổ lấy từ `total` của máy chủ. Tổng dự toán, quá
  hạn và chưa có việc chỉ tính trên các thẻ đã tải (mỗi cột tải 30 thẻ một lần), nên khi còn thẻ chưa tải sẽ ghi
  "Trong N/M thẻ đã tải". Tổng dự toán của một cột chỉ hiện khi cột đó đã tải hết.
- Cột có nền theo nhiệt độ (xanh / hổ phách / đỏ). Khi kéo thẻ qua, cột hiện viền và vạch chèn. Mỗi cột rộng tối thiểu
  18rem và cuộn ngang khi thiếu chỗ, giống Kanban sẵn có của CRM. Trên điện thoại có nút chọn cột Lạnh / Ấm / Nóng.
- Thẻ: tên, dự toán rút gọn (di chuột xem số đủ), tổ chức, nguồn, trạng thái Lead (màu lấy từ `CRM Lead Status`), ô việc
  chăm sóc (đang mở / quá hạn / chưa có), các nút Nhắn tin, chuyển cột, loại khỏi phễu.
- Chuyển cột hiện thông báo kèm nút "Hoàn tác" (gọi lại `move` về cột cũ). Loại khỏi phễu KHÔNG có hoàn tác, vì không
  có API gỡ trạng thái Junk.
- Hộp thư: chọn nhiệt độ bằng nút chọn Lạnh / Ấm / Nóng thay cho `<select>`. Bấm lại nhiệt độ đang chọn thì không gọi
  `move`. Khung chat Zalo / Messenger giữ nguyên.
- Tệp sửa: `frontend/src/pages/LeadsPipeline.vue`, 5 tệp `frontend/src/components/Pipeline/*.vue`,
  `frontend/src/utils/pipeline.js` (chỉ thêm hàm thuần, không sửa hàm cũ). Tệp mới:
  `frontend/tests/unit/pipelineGiaoDien.test.js`.
- Vẽ trên nền giao diện mới 0004–0009 cộng `pipeline.patch`. Cũng áp sạch lên nền giao diện cũ (0001 + 0002 + `extra/*`
  + `pipeline.patch`), nhưng chưa kiểm bằng mắt trên nền đó.
- Áp tay tại `apps/crm`, sau `pipeline.patch`: `git apply <đường dẫn>/pipeline-giao-dien.patch`, rồi `build.sh`.
- Gỡ: `git apply -R <đường dẫn>/pipeline-giao-dien.patch`, rồi build lại. Phải gỡ bản này trước khi gỡ `pipeline.patch`.
- Máy ít RAM có thể gặp "JavaScript heap out of memory" khi build. Lúc đó đặt biến môi trường
  `NODE_OPTIONS=--max-old-space-size=6144` trước khi chạy `build.sh`; không cần sửa `build.sh`.
