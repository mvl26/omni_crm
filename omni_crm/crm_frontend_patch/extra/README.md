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


## `pipeline.patch` (view "Phễu" của trang Leads: phễu Lạnh/Ấm/Nóng, hộp thư hội thoại, lọc theo kênh; ADR 0042)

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
`surface-*`/`ink-*`/`outline-*`, chạy được cả nền sáng lẫn tối). Không đổi DocType hay quyền. Bản vá này gọi thêm phần
máy chủ cùng nhánh (`omni_crm/api/pipeline.py`), nên phải triển khai mã máy chủ của nhánh này cùng lúc:

- `board` trả thêm `summary` (số khách, tổng dự toán, số khách có việc quá hạn, số khách chưa có việc, số khách từng
  cột). Các số này tính trên cả phễu theo ô tìm kiếm và bộ lọc kênh, không phụ thuộc số thẻ đã tải.
- `board` và `column` nhận thêm `task_filter` (`overdue` / `notask`): máy chủ lọc rồi mới chia trang. Mỗi cột trả thêm
  `value` (tổng dự toán của cả cột theo bộ lọc đang chọn).
- `discard` trả thêm `previous_status` và `reason_set`. Hàm mới `restore` (POST) đưa Lead đang Junk về trạng thái cũ
  và gỡ lý do mất khách mà chính `discard` đã đặt.

Giao diện:

- Thanh tab Phễu / Hộp thư dạng gạch chân (trên điện thoại rút gọn thành "Phễu" / "Hộp thư"). Tab Hộp thư hiện số hội
  thoại chưa đọc. Số này tự cập nhật khi có tin mới (sự kiện realtime `omni_inbox_update`) và 60 giây một lần khi tab
  trình duyệt đang hiện. "Tất cả kênh" vẫn nằm ở thanh tab cho cả hai tab.
- Dải tổng quan: số khách trong phễu, tổng dự toán, thanh phân bổ theo cột, và ba ô bấm để lọc là "Việc quá hạn",
  "Chưa có việc", "Tin chưa đọc" (ô cuối mở Hộp thư). Khi đang lọc, dải tổng quan vẫn hiện số của cả phễu. Số đếm và
  tổng dự toán ở đầu mỗi cột thì theo bộ lọc đang chọn.
- Cột có nền theo nhiệt độ (xanh / hổ phách / đỏ). Khi kéo thẻ qua, cột hiện viền và vạch chèn. Mỗi cột rộng tối thiểu
  18rem và cuộn ngang khi thiếu chỗ, giống Kanban sẵn có của CRM. Trên điện thoại có nút chọn cột Lạnh / Ấm / Nóng.
- Nút "+" ở đầu mỗi cột mở hộp tạo Lead của CRM, với `omni_temperature` đặt sẵn theo cột qua prop `defaults` có sẵn
  của `LeadModal`. Nút "Tạo" ở đầu trang và "Thêm cơ hội mới" giữ như cũ (Lead vào cột Lạnh).
- Thẻ: tên, dự toán rút gọn (di chuột xem số đủ), tổ chức, nguồn, trạng thái Lead (màu lấy từ `CRM Lead Status`), ô việc
  chăm sóc (đang mở / quá hạn / chưa có), các nút Nhắn tin, chuyển cột, loại khỏi phễu.
- Chuyển cột và loại khỏi phễu đều hiện thông báo kèm nút "Hoàn tác". Hoàn tác chuyển cột gọi lại `move` về cột cũ;
  hoàn tác loại khách gọi `restore`.
- Hộp thư: chọn nhiệt độ bằng nút chọn Lạnh / Ấm / Nóng thay cho `<select>`. Bấm lại nhiệt độ đang chọn thì không gọi
  `move`. Khung chat Zalo / Messenger giữ nguyên.
- Tệp sửa: `frontend/src/pages/LeadsPipeline.vue`, 5 tệp `frontend/src/components/Pipeline/*.vue`,
  `frontend/src/utils/pipeline.js` (chỉ thêm hàm thuần, không sửa hàm cũ). Tệp mới:
  `frontend/tests/unit/pipelineGiaoDien.test.js`.
- Vẽ trên nền giao diện mới 0004–0009 cộng `pipeline.patch`. Cũng áp sạch lên nền giao diện cũ (0001 + 0002 + `extra/*`
  + `pipeline.patch`), nhưng chưa kiểm bằng mắt trên nền đó.
- Áp tay tại `apps/crm`, sau `pipeline.patch`: `git apply <đường dẫn>/pipeline-giao-dien.patch`, rồi `build.sh`.
  Phía máy chủ: `bench restart` để nạp `api/pipeline.py` mới. Không cần `migrate` thêm ngoài phần của `pipeline.patch`.
- Gỡ: `git apply -R <đường dẫn>/pipeline-giao-dien.patch`, rồi build lại. Phải gỡ bản này trước khi gỡ `pipeline.patch`.
  Phần máy chủ thêm vào chỉ mở rộng API cũ, nên giao diện của `pipeline.patch` vẫn chạy khi gỡ bản này.
- Máy ít RAM có thể gặp "JavaScript heap out of memory" khi build. Lúc đó đặt biến môi trường
  `NODE_OPTIONS=--max-old-space-size=6144` trước khi chạy `build.sh`; không cần sửa `build.sh`.

## `khung-chat.patch` (khung chat kiểu ứng dụng nhắn tin theo màu Miyano; áp SAU `pipeline-giao-dien.patch`)

Vùng tin của tab Zalo, tab Messenger (trang Lead/Deal) và Hộp thư hội thoại của Phễu: nền xanh ngọc nhạt có chấm mờ,
tin của khách là bong bóng trắng bên trái, tin của Miyano (nhân viên, bot) là bong bóng cyan nhạt bên phải, nhãn ngày
dạng viên. Có bản tối. Màu theo bộ nhận diện: cyan `#0EB3D7`, navy `#003366`, nền `#E7F6FB`.

- Tệp mới `frontend/src/omni-chat.css` (nạp từ `omni-theme.css` của 0004). Ba tệp chỉ thay lớp nền cũ bằng lớp móc
  `omni-chat-area`, `omni-bubble-in` / `omni-bubble-out`, `omni-chat-day`. Viền bong bóng vẽ bằng `box-shadow`, nên viền
  đỏ của tin gửi lỗi vẫn hiện.
- Tạo trên crm v1.73.0 + 0001–0011 + `pipeline.patch` + `pipeline-giao-dien.patch`.
- Áp tay tại `apps/crm`: `git apply <đường dẫn>/khung-chat.patch`, rồi `build.sh`.
- Gỡ: `git apply -R <đường dẫn>/khung-chat.patch`, rồi build lại.
- Trên yhct (cách dựng crm_frontend của ADR giao diện) cùng thay đổi này là commit "khung chat kiểu ứng dụng nhắn tin
  theo màu Miyano" của nhánh deploy, tệp giống hệt.

## `pipeline-loc.patch` (lọc Phễu theo nguồn, người được giao, ngày tạo; áp SAU `khung-chat.patch`)

Hàng lọc dưới ô tìm kiếm của view Phễu: Nguồn (kể cả "Chưa ghi nguồn"), Người được giao ("Giao cho tôi", "Chưa giao
cho ai", từng người), Ngày tạo (hôm nay, 7 ngày, 30 ngày, tháng này), nút "Xóa lọc"; nhớ theo người dùng trên trình
duyệt. Phần máy chủ cùng nhánh: `pipeline.board`/`column` nhận `source`, `assigned`, `created`; `filter_options`.

- Tệp mới `frontend/src/components/Pipeline/PipelineLeadFilters.vue`; sửa `PipelineBoard.vue`, `composables/pipeline.js`
  (các tệp của `pipeline.patch`).
- Áp tay tại `apps/crm`: `git apply <đường dẫn>/pipeline-loc.patch`, rồi `build.sh`. Gỡ: `git apply -R`, rồi build lại.

## `khung-chat-rong.patch` (khung chat Zalo/Messenger rộng và cao hơn; áp SAU `pipeline-loc.patch`)

- Thẻ "Tóm tắt của bot AI" thành `BotSummaryCard.vue` (tệp mới): mặc định thu gọn một dòng, bấm "Xem" để mở, nhớ trên
  trình duyệt; khi mở cao tối đa 30vh.
- Lề vùng tin, dải hộp thư Meta và ô soạn của `ZaloTab.vue` / `MessengerTab.vue`: `sm:px-10` -> `sm:px-5`.
- `ActivityHeader.vue`: tab Zalo và Messenger dùng tiêu đề thấp (`sm:mt-3 sm:mb-1`).
- Áp tay tại `apps/crm`: `git apply <đường dẫn>/khung-chat-rong.patch`, rồi `build.sh`. Gỡ: `git apply -R`, rồi build lại.

## `pipeline-bo-gui-hang-loat.patch` (gỡ nút "Gửi ưu đãi hàng loạt"; áp SAU `khung-chat-rong.patch`)

Luật V2-02 không cho có API gửi hàng loạt (`tests/test_v2_02_checks.TestNoBulkSend`), và docs/12 V3-38-6 ghi rủi ro của
nút này (chưa có công tắc tắt, tin khuyến mãi hàng loạt có thể khiến Meta hạn chế nhắn tin của Trang). Người phụ trách
chọn gỡ (22/12/2026): nhánh này bỏ `bulk_offer_preview`, `bulk_offer_send`, `templates` ở máy chủ; bản vá này bỏ
`PipelineBulkOffer.vue` (do `pipeline.patch` tạo) và nút trên thanh công cụ của `PipelineBoard.vue`.

- Áp tay tại `apps/crm`: `git apply <đường dẫn>/pipeline-bo-gui-hang-loat.patch`, rồi `build.sh`.
- ERP đang chạy bản a0eed6f có nút này; khi đưa bản này lên ERP thì nút mất theo.
