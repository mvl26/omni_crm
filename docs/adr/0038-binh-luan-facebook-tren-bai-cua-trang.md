# 0038 · Bình luận Facebook trên bài của Trang: kênh "Facebook Comment" trong luồng sẵn có, nhân viên và bot trả lời từ CRM

- Ngày: 2026-12-03
- Trạng thái: Đã chấp nhận (người phụ trách duyệt 03/12/2026, xem mục cuối).
- Prompt: không có prompt kit. Yêu cầu trực tiếp của người phụ trách ngày 03/12/2026: chuẩn bị đợt 2 App Review
  (`pages_read_engagement`, `pages_read_user_content`, `pages_manage_engagement`). Phạm vi: "trả lời bình luận trong CRM,
  AI tự trả lời làm dựa vào luồng bot trả trong zalo/messenger". Người làm: Minh.
- Liên quan:
  - `docs/comment_reply_plan.md`, khảo sát C0 ngày 13/11/2026. ADR này thay mục 2 "Thiết kế dữ liệu đề xuất" của tài liệu đó.
  - ADR 0022 (kênh Meta Messenger qua file của intake), ADR 0027 (cảm xúc, ẩn tin), ADR 0028 (Connect Facebook Page).
  - ADR 0030 (bot trả lời dùng Kho tri thức; ghi việc bình luận bị hoãn vì thiếu quyền), ADR 0032 (bot kịch bản).
  - miyano-intake nhánh `feat/facebook-comment` (c848764): webhook `feed` thành file `kind = "comment"`.

## Bối cảnh

Đã kiểm ngày 03/12/2026 trên bản chụp mã yhct 02/12 (`deploy/miyano` 8080154 cộng phần chưa commit; nền tích hợp
`tich-hop/yhct-1202`):

- CRM chưa có gì cho bình luận Facebook.
  - miyano-intake (`deploy/yhct`) không đăng ký `feed` và chỉ giữ `changes[].field = "leadgen"`.
  - `meta_leads.parse` cũng chỉ đọc `leadgen`.
  - Không có DocType, trang hay mã gọi `/comments`.
- Token Trang dùng để gửi/nhận (`Omni Channel.meta_page_access_token`, token System User) có `pages_read_engagement`,
  `pages_manage_posts`, `read_insights`. **Chưa có `pages_read_user_content`, `pages_manage_engagement`** (ADR 0035).
- App Meta đang có hồ sơ đợt 1 (`pages_messaging`, `pages_manage_metadata`, `pages_show_list`) "Review in progress" từ
  02/12. Mỗi app chỉ có một hồ sơ đang xét, nên đợt 2 nộp sau khi đợt 1 có kết quả. Trong lúc chờ không sửa cài đặt app,
  Webhooks hay cấu hình Facebook Login `2999496290388175`.
- Đợt 2 xin Advanced Access cho ba quyền, mỗi quyền phải có cảnh dùng thật trong video:

  | Quyền | Dùng ở đâu trong CRM | Endpoint |
  |---|---|---|
  | `pages_read_engagement` | Đọc nội dung, ảnh, link của bài để hiện bình luận theo bài | `GET /{post-id}?fields=message,permalink_url,created_time,full_picture,status_type` |
  | `pages_read_user_content` | Đọc bình luận của khách: nạp lại bình luận của một bài (bù khi webhook sót) | `GET /{post-id}/comments` |
  | `pages_manage_engagement` | Trả lời bình luận bằng tên Trang; ẩn, hiện lại bình luận | `POST /{comment-id}/comments`, `POST /{comment-id}` với `is_hidden` |

  Nhắn riêng cho người bình luận (private reply, `POST /{page-id}/messages` với `recipient.comment_id`) dùng
  `pages_messaging` của đợt 1. Meta giới hạn: một tin, trong 7 ngày kể từ lúc bình luận; khách trả lời thì mở cửa sổ
  24 giờ như chat thường.
- Định dạng file intake (nhánh `feat/facebook-comment`):
  - `channel = "facebook_comment"`, `kind = "comment"`, `thread_ref = "facebook_comment:<post_id>"`.
  - `event_key`: `facebook_comment:<comment_id>` cho bình luận mới. Sửa, ẩn, hiện lại, gỡ là file riêng, khóa thêm
    `:<verb>:<giờ>` (`edited`, `hide`, `unhide`, `remove`).
  - `sender = {type: "fb_user", value: from.id, display_name: from.name}`. Bình luận của chính Trang có
    `direction = "out"`, `sender.type = "page"`. Nguyên văn ở `raw.change.value` (`parent_id`, `post_id`, `created_time`).
- Luồng tiếp nhận hiện có (ADR 0022) đã lo chống trùng, định danh, tạo/gắn Lead, timeline, hộp thư, nhật ký chăm sóc,
  bot trả lời và chiều gửi ra qua adapter.
  - Bot trả lời cũ (`bot/reply.py` → `Omni Bot Draft` → `bot/auto_send.py`) chỉ tự gửi cho Zalo OA (`_common_checks`).
  - Bot kịch bản (ADR 0032, `script/`) gửi qua `script.send._queue`, không chặn theo loại kênh, nhưng là luồng nhiều lượt:
    hỏi số điện thoại, đặt lịch demo, báo giá.
- Chưa kiểm (đánh dấu `# VERIFY` trong mã):
  - `from.id` trong webhook `feed` là ID theo Trang hay theo app; Meta có bỏ `from` khi app chưa có quyền đọc nội dung
    người dùng không.
  - Kết quả `POST /{page-id}/messages` với `recipient.comment_id` có `recipient_id` (PSID) để nối sang hội thoại Messenger không.
  - Quyền đòi hỏi khi ẩn bình luận (tài liệu Meta không ghi; dự đoán `pages_manage_engagement`).

## Các lựa chọn

### A. Đường nhận
1. **File của miyano-intake (`intake_files`)**, như Messenger (ADR 0022): một đường duy nhất, intake đã kiểm chữ ký, chống
   trùng, tải ảnh đính kèm về đĩa.
2. Nhánh `feed` trong `meta_leads.parse` (đề xuất của C0): body do intake chuyển tiếp nguyên văn. Phải tự tải ảnh, tự chống
   trùng; hai đường cùng chạy thì phải chọn một.

### B. Mô hình dữ liệu
1. **Loại kênh mới "Facebook Comment" trong luồng sẵn có.**
   - Bình luận của khách là `Omni Inbound Message`; câu trả lời là `Omni Outbound Message`. Adapter mới gửi bằng
     `POST /{comment-id}/comments`.
   - Một DocType mới `Omni Facebook Post` lưu bài: nội dung, ảnh, link, số bình luận, bài Marketing Hub nếu có.
   - Dùng lại: chống trùng, định danh, Lead, timeline, hộp thư, bot trả lời, công tắc gửi ra, chế độ thử (sandbox),
     cảnh báo.
2. Hai DocType riêng `Omni Comment Reply Settings` và `Omni Comment Reply Log` (đề xuất của C0). Phải tự làm lại phần gắn
   khách, hiện trên Lead, bot, gửi ra.

### C. Lead cho người bình luận (chờ duyệt)
1. Như Messenger: mỗi người bình luận là một `Omni Identity` (`Facebook Comment:<from.id>`). Bình luận đầu tiên tạo hoặc
   gắn Lead, nguồn "Facebook bình luận". Khen chê, thả mặt cười cũng ra Lead, sale đánh dấu Junk.
2. Chỉ tạo Lead khi cần. Bình luận được lưu theo bài và theo người; Lead tạo khi nhân viên bấm "Tạo Lead", hoặc khi khách
   trả lời tin nhắn riêng (khi đó luồng Messenger tạo Lead và CRM nối bình luận vào Lead đó).

### D. Bot trả lời bình luận
1. **Dùng bot trả lời cũ cho câu trả lời công khai**, không dùng bot kịch bản. Bình luận là nơi công khai, một lượt:
   câu trả lời ngắn, lấy từ Kho tri thức, không hỏi số điện thoại hay thông tin cá nhân, mời khách nhắn tin.
   - Loại kênh mới được thêm vào `auto_send` sau công tắc riêng.
   - Giới hạn ký tự riêng (`CHANNEL_MAX_CHARS`).
   - Thêm một đoạn chỉ dẫn "trả lời công khai" vào prompt `Reply`.
2. Chế độ câu trả lời công khai khi bật (chờ duyệt):
   - Nháp: bot soạn, nhân viên bấm gửi.
   - Tự đăng: bot đăng ngay, qua đủ chốt chặn của `auto_send`.
3. Tin nhắn riêng mở hội thoại (chờ duyệt):
   - Chỉ nhân viên bấm.
   - Bot tự gửi một câu mở đầu cố định cho bình luận hỏi giá hoặc sản phẩm; khách trả lời thì bot kịch bản Messenger tiếp tục.

### E. Giao diện
1. **Tab "Bình luận" trên trang Lead/Deal và trang "/crm/binh-luan" xem theo bài.** Bản vá giao diện mới
   `crm_frontend_patch/0003-binh-luan-facebook.patch`; trên yhct áp thẳng vào `apps/crm` như các gói trước.
   - Mỗi bình luận có nút: Trả lời, Ẩn/Hiện lại, Nhắn riêng.
   - Mỗi bài có nút "Tải lại bình luận".
2. Chỉ hiện trong Hộp thư Desk: không đủ để quay video App Review và sale không dùng Desk.

## Quyết định

A1, B1, C1, D1, E1; D2 đủ ba chế độ, D3 bot tự gửi (mục "Người phụ trách đã duyệt").

1. **Loại kênh** "Facebook Comment":
   - Thêm vào Select `channel_type` của `Omni Channel` và `Omni Identity`.
   - Một bản ghi `Omni Channel` riêng (ví dụ `facebook-comment-mvl`), dùng lại các ô Meta có sẵn (`meta_page_id`,
     `meta_app_id`, `meta_app_secret`, `meta_page_access_token`) và cùng token System User với kênh Messenger.
   - Kênh Messenger vẫn giữ nút Connect Facebook Page.
2. **Nạp:**
   - `intake_files` thêm loại `facebook_comment` (`KIND_DIRS`, `omni_intake_kinds`, `omni_intake_channels`).
   - Bình luận mới → `event_type = "message"`.
   - Bình luận của Trang → `oa_echo`. Bản CRM tự đăng bị bỏ theo `external_message_id` (= `comment_id` Meta trả khi đăng).
   - Sửa, ẩn, hiện, gỡ → cập nhật bản ghi đã có (không tạo tin mới).
   - `external_message_id = comment_id`, `external_sender_id = from.id`.
   - Bình luận thiếu `from` vẫn lưu theo bài, `event_type = "ignored"` (không tạo Lead).
3. **Trường mới trên `Omni Inbound Message`:**
   - `fb_post` (Link `Omni Facebook Post`);
   - `fb_comment_state` (Select: Hiện / Đã ẩn / Khách đã gỡ) và `fb_comment_state_at`;
   - `fb_comment_edited_at` (khách sửa bình luận);
   - `fb_private_reply` (Link tin nhắn riêng đã xếp, người gửi là `sent_by` của tin đó) và `fb_private_reply_at`.

   `reply_to_mid` dùng lại cho `parent_id` khi bình luận trả lời một bình luận khác.
4. **Trường mới trên `Omni Outbound Message`:** `message_kind` thêm "Trả lời bình luận" và "Nhắn riêng";
   `reply_to_mid` là `comment_id` được trả lời.
5. **DocType mới `Omni Facebook Post`** (tên = `post_id`):
   - Trường: `page_id`, `message` (rút gọn), `permalink_url`, `full_picture`, `created_time`, `status_type`;
     `comment_count`, `last_comment_at`;
   - Link `content_target` (bài do Marketing Hub đăng, khớp `Omni Content Target.external_post_id`);
   - `fetched_at`, `fetch_error`.

   Nội dung bài đọc khi có bình luận đầu tiên và khi bấm "Tải lại" (`pages_read_engagement`).
6. **Gửi** (adapter `channels/facebook_comment`):
   - Trả lời công khai: `POST /{comment-id}/comments`.
   - Ẩn/hiện: `POST /{comment-id}` `is_hidden`.
   - Nhắn riêng: `POST /{page-id}/messages` `recipient.comment_id`, `messaging_type = RESPONSE`, chặn khi quá 7 ngày hoặc đã gửi.
   - Tất cả qua `queue_outbound` / `send_outbound`; ẩn/hiện là thao tác tức thời có ghi nhật ký.
   - Lỗi Graph theo `classify` của client Messenger. Chế độ thử: không gọi Graph.
7. **Công tắc** (Omni Settings, mặc định tắt, ghi docs/09):
   - `fb_comment_enabled` (nạp bình luận);
   - `fb_comment_bot_mode` (Off / Draft / Auto);
   - `fb_comment_private_reply_mode` (Off / Manual / Auto);
   - `fb_comment_private_reply_text` (câu mở đầu).

   `omni_auto_send_allowed` vẫn là khóa hạ tầng chung cho mọi lần tự gửi.
8. **Webhook `feed` cho Page:**
   - Nút Connect Facebook Page chỉ thêm `feed` vào danh sách đăng ký khi lượt đăng nhập có `pages_read_user_content`
     (giống cách `leadgen` cần `leads_retrieval`), nên cấu hình đợt 1 chạy y như cũ.
   - Cấu hình Facebook Login thứ hai (6 quyền) chỉ dùng để quay video đợt 2.

## Người phụ trách đã duyệt (03/12/2026)

- **A1, B1, E1:** kênh "Facebook Comment" trong luồng sẵn có, nạp từ file intake, DocType mới `Omni Facebook Post`,
  tab Bình luận và trang xem theo bài.
- **C1:** tạo Lead cho người bình luận như Messenger, nguồn "Facebook bình luận".
- **D1, D2:** bot trả lời cũ soạn câu trả lời công khai. Làm đủ ba chế độ Off / Draft / Auto. Đích là Auto ("AI tự trả
  lời"); khi phát hành vẫn để Off theo mặc định an toàn của CLAUDE.md, người phụ trách tự bật.
- **D3:** bot tự gửi câu mở đầu nhắn riêng cho bình luận hỏi giá hoặc sản phẩm, có công tắc Off / Manual / Auto. Khách trả
  lời thì luồng Messenger (bot kịch bản) chạy tiếp.

## Hệ quả

- Sau khi đợt 1 có kết quả:
  - tick `feed` ở bảng Webhooks của app;
  - triển khai intake `feat/facebook-comment` qua `deploy/yhct`;
  - chạy `meta-subscribe`.
- Sau khi đợt 2 được duyệt: cấp lại token System User có `pages_read_user_content`, `pages_manage_engagement`, dán vào
  `meta_page_access_token` của hai kênh Meta.
- Trước khi được duyệt: Meta chỉ gửi bình luận của người có vai trò trên app (tester) và có thể không gửi `from`. Video
  đợt 2 quay bằng tài khoản tester, như đợt 1.
- Khi dùng AI soạn trả lời bình luận, hồ sơ đợt 2 khai Anthropic như đợt 1 (Data Handling, chính sách quyền riêng tư).
- Danh sách loại kênh viết cứng đã thêm "Facebook Comment": `DEFAULT_SOURCE_MAP`, `_DEFAULT_NAME_RE`,
  `communication_type_for` ("Chat", không hiện ở Hoạt động), `CHANNEL_MAX_CHARS` (600 ký tự), `auto_send.AUTO_CHANNELS`.
  `care_log.CHANNELS`, `monitoring/alerts.py`, `api/customer.py` chỉ có nhánh riêng cho Zalo nên không cần sửa (bình luận
  vào nhãn "Khác" của phiên chăm sóc).
- Mọi `frappe.enqueue` mới được đăng ký ở `tests/test_job_users.py` và có test chạy bằng Guest (ADR 0006).

## Triển khai (03/12/2026, nhánh `feat/binh-luan-facebook`)

- Nhận: `intake_files/mapper.py` (`_comment`, `comment_action_of`), `intake_files/runner.py` (`ingest_comment`),
  `channels/facebook_comment/comments.py` (lưu, sửa/ẩn/hiện/gỡ, bình luận đích, nhắn riêng).
- Gửi: `channels/facebook_comment/adapter.py`, `client.py` (lỗi thiếu quyền nói rõ quyền nào). `queue_outbound` điền
  bình luận đích và loại tin (`_comment_target`), `extra_fields` / `_extras_of` mang `message_kind`.
- Bài: `channels/facebook_comment/posts.py` (job `fetch_post`, nút **Tải lại** nạp bình luận webhook chưa đưa về, gắn
  `nap_lai` để bot không tự trả lời).
- Bot: `reply.is_comment_batch` (bỏ bot kịch bản, công tắc riêng, khối `<kenh_binh_luan_cong_khai>` trong lời nhắn cho
  AI), `auto_send._common_checks` (Auto của bình luận), D3 ở `channels/facebook_comment/private_reply.py` (gọi sau phân
  tích, hoặc sau lượt khi bot phân tích tắt).
- API: `api/facebook_comment.py`. Giao diện: `crm_frontend_patch/0003-binh-luan-facebook.patch` (tab **Bình luận**,
  trang `/crm/binh-luan`); `apply.sh` kiểm các patch theo chuỗi vì 0003 sửa cùng tệp với 0001 và 0002.
- Connect Page: `FIELD_SCOPES` (`leadgen` cần `leads_retrieval`, `feed` cần `pages_read_user_content`).
- Kiểm: `tests/test_facebook_comment.py` (32 test), vitest `facebookComment.test.js` (10 test).
- Thứ tự đưa lên yhct (video đợt 2 phải quay trên yhct nên tính năng chạy ở mức thử TRƯỚC khi nộp đợt 2):
  1. Hồ sơ App Review đợt 1 có kết quả. Trong lúc đợt 1 đang xét không triển khai, không sửa Webhooks, cấu hình
     Login đang dùng hay trang chính sách.
  2. Triển khai omni_crm và miyano-intake (`deploy/yhct`) lên yhct; gói lấy từ bản chụp máy chủ mới; mọi công tắc tắt.
  3. Tạo lại token System User có thêm `pages_read_engagement`, `pages_read_user_content`, `pages_manage_engagement`
     (Standard Access đủ cho Page của Miyano và tài khoản có vai trò trong app, cần thử); Webhooks của app tích `feed`;
     chính sách quyền riêng tư thêm mục bình luận.
  4. Kênh messenger-mvl dùng cấu hình Login 7 quyền (3 quyền đợt 1, 3 quyền đợt 2, `business_management`), Connect
     Page để đăng ký `feed`; thêm `facebook_comment` vào `omni_intake_kinds`; tạo kênh "Facebook Comment"; bật
     `fb_comment_enabled` với bot Draft, nhắn riêng Manual.
  5. Quay video, nộp đợt 2.
  6. Meta duyệt đợt 2 thì bình luận của người không có vai trò trong app mới vào CRM; khi đó mới bật bot Auto và nhắn
     riêng tự động, từng bước.
