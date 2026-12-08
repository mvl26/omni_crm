# 17 · Marketing Hub

Quyết định kiến trúc: ADR 0028. Khảo sát: `docs/marketing_hub_plan.md`.

## DocType

| DocType | Trường chính |
| --- | --- |
| `Omni Marketing Settings` (Single) | `hub_disabled`, `dry_run` (mặc định 1), `late_window_minutes` (30), `graph_api_version`, `insights_sync_hours` (6), `landing_base_url` (https://yhct.miyano.com.vn), `default_landing_page` (/spd/), `require_approval` (1), `quality_threshold` (80), `default_approver`, `ai_model`, `ai_fallback_model`, `monthly_ai_budget`, `brand_voice`, `channel_checks` (JSON, chỉ đọc) |
| `Omni Content Pillar` | `pillar_name` (khóa), `description`, `is_active` |
| `Omni Content Item` | `title`, `campaign`, `status` (Nháp / Chờ duyệt / Đã lên lịch / Đang xử lý / Đã đăng / Đăng một phần / Thất bại / Đã hủy), `pillar`, `funnel_stage`, `quality_score`, `quality_note`, `caption`, `media`, `media_items` (Omni Content Media), `landing_page`, `utm_content` (bai-01…), `approved_by`, `approved_at` |
| `Omni Content Target` | `content_item`, `campaign`, `platform` (Facebook / Zalo OA / TikTok / YouTube), `channel_account` (Link Omni Channel; YouTube và TikTok để trống, ADR 0039), `post_format`, `scheduled_at`, `status` (Chờ duyệt / Đã lên lịch / Đang xử lý / Đăng thành công / Thất bại / Đã hủy), `attempts`, `next_retry_at`, `idempotency_key` (unique), `tracking_url`, `external_post_id`, `permalink`, `published_at`, `error_type`, `last_error`, `reach`, `impressions`, `likes`, `comments`, `shares`, `clicks`, `insights_synced_at` |
| `Omni Publish Log` | `target`, `attempt_no`, `outcome` (success / error / dry_run), `http_status`, `started_at`, `finished_at`, `error_type`, `message` |
| `Omni Campaign` (thêm) | `objective`, `audience`, `key_message`, `landing_page`; trạng thái thêm `Đã hủy`, `Có lỗi`; `utm_campaign` unique, tự sinh `slug-mmyy` khi tạo bài đầu tiên |
| CRM Lead (thêm) | `omni_content_item` (Bài đăng nguồn), `omni_funnel_stage` |
| `Omni Media Storage` (Single, ADR 0033) | `enabled` (0), `endpoint_url`, `bucket` (crm-media), `prefix` (omni-content-item/), `region`, `access_key`, `secret_key` (Password), `verify_tls` (1), `ca_bundle`; `content_on_s3` (0, ADR 0036) |
| `Omni Content Item` (thêm, ADR 0036) | `content_key`, `content_hash`: con trỏ tới object nội dung của bài trên kho S3 |
| `Omni Content Target` (thêm, ADR 0039) | `yt_privacy` (public / unlisted / private), `yt_append_link` (1), `yt_notify_subscribers` (1), `yt_made_for_kids` (0), `yt_synthetic_media` (0), `yt_tags`; định dạng `yt_video`, `yt_short` |
| `Omni YouTube Settings` (Single, ADR 0039) | `client_id`, `client_secret` (Password), `redirect_uri` (chỉ đọc), `channel_title`, `channel_id`, `uploads_playlist_id`, `connected_by`, `connected_at`, `granted_scopes`, `refresh_token` (Password, ẩn), `category_id` (28), `default_language` (vi) |
| File (thêm, ADR 0033) | `omni_s3_key`: khóa object của ảnh bài đã chuyển sang kho S3 |

Trạng thái chiến dịch (03/12/2026): chiến dịch do AI lập tạo ở Nháp. Khi một bài của chiến dịch được duyệt
(`approval.approve`), chiến dịch đang Nháp tự sang Đang chạy; trạng thái khác (Tạm dừng, Kết thúc, Đã hủy, Có lỗi) giữ
nguyên. Chưa có bước tự chuyển sang Kết thúc: người dùng đổi tay.

## Vai trò

| Vai trò | Được làm |
| --- | --- |
| Omni Admin / System Manager | Sửa Thiết lập Marketing, Kiểm tra quyền kênh, mọi việc khác |
| Marketing Manager | Duyệt và lên lịch bài; tạo trụ cột, chiến dịch |
| Marketing User | Soạn bài, chọn nền tảng, gửi duyệt, hủy lịch. Duyệt được chỉ khi tắt "Bắt buộc duyệt" |

## API (`omni_crm.marketing.api`)

- `hub_state`
- `get_social_channels`
- `check_channel(name)` (POST, Omni Admin)
- `list_approvers`
- `submit_item(name)`, `approve_item(name)`, `cancel_item(name)` (POST)

## Link theo dõi

`landing_base_url + landing_page + ?utm_source={facebook|zalo|tiktok}&utm_medium={social|oa|social}&utm_campaign=<chiến dịch>&utm_content=<bai-NN>`

Trang đích luôn chuẩn hóa thành thư mục có `/` cuối, vì nginx bỏ query khi chuyển `/spd` sang `/spd/`.

## Công tắc

- `hub_disabled`: ẩn Marketing Hub.
- `dry_run`: không gọi API đăng bài. Chưa lưu cấu hình thì coi là bật. `Omni Settings.sandbox_mode` cũng tính.
- `monthly_ai_budget` (USD/tháng): 0 = tắt mọi lời gọi AI marketing.

## Nội dung bài trên kho S3 (ADR 0036)

- Bật `Omni Media Storage.content_on_s3`: lưu bài thì `caption`, `quality_note`, `landing_page`, `media_items[].alt_text`
  ghi thành object JSON `omni-content-item/<bài>/content/<giờ>-<hash>.json`; database chỉ giữ chỉ mục (tiêu đề, chiến
  dịch, trạng thái, điểm, lịch) và `content_key`. Mỗi lần sửa là một object mới; object cũ là lịch sử.
- MinIO lỗi: không lưu được bài (báo người soạn); không mở được bài; bài đến giờ đăng thử lại sau 1, 5, 15 phút.
- Mã đọc nội dung phải qua `frappe.get_doc`; đọc cột bằng `frappe.db.get_value` / `get_all` sẽ ra rỗng.
- Tắt công tắc: bài lưu lần tới ghi nội dung về database; bài chưa lưu lại vẫn đọc từ MinIO.
- Chuyển bài cũ: `bench --site <site> execute omni_crm.marketing.s3_content.push_all --kwargs "{'dry_run': 0}"`
  (bỏ `--kwargs` để chỉ đếm).
- Quay lui: tắt công tắc rồi `bench --site <site> execute omni_crm.marketing.s3_content.pull_back --kwargs "{'dry_run': 0}"`.
- Đếm: `bench --site <site> execute omni_crm.marketing.s3_content.pending_count`.

## Xuất chiến dịch ra Excel hoặc Word

- Nút **Xuất Excel** / **Xuất Word** ở trang chiến dịch trên `/crm` (bản vá `crm_frontend_patch/extra/export-campaign.patch`), hoặc địa
  chỉ `/api/method/omni_crm.marketing.api.export_campaign?name=<tên chiến dịch>&fmt=xlsx|docx`. Quyền: như các trang Marketing Hub.
- Tệp 2 trang: "Chien dich" (thông tin chung) và "Bai dang" (mỗi bài một dòng: tiêu đề, trạng thái, kênh và lịch đăng,
  caption, trang đích, link bài đã đăng, liên kết tệp; tối đa 4 ảnh nhúng dạng thu nhỏ). `marketing/export.py`.
- Tệp Word (`python-docx`, khai báo trong `pyproject.toml`): bảng thông tin chiến dịch, rồi mỗi bài một mục gồm trạng
  thái, lịch đăng, caption, liên kết và tối đa 10 ảnh rộng 12 cm.
- Nội dung và ảnh đọc từ MinIO: MinIO ngừng thì báo lỗi, không xuất tệp thiếu nội dung; riêng ảnh không đọc được thì
  ô ghi "(không tải được ảnh)". Video và PDF chỉ có liên kết.

## Kho ảnh S3 (ADR 0033)

- Bật `Omni Media Storage.enabled`: lưu bài thì ảnh `/files/` của bài (ảnh bìa, ảnh thêm) chuyển sang MinIO; job phút 47
  mỗi giờ chuyển ảnh còn lại (bỏ qua bài đang đăng hoặc sắp đăng trong 10 phút). Ô ảnh đổi sang
  `/omni-media/<File>-<chữ ký>.<đuôi>`; CRM phát ảnh ở đó cho khách không đăng nhập (Facebook/Zalo tải như `/files/`).
- Chỉ chuyển ảnh JPG, PNG, GIF, WebP; SVG và loại khác ở lại `/files/`. Ảnh riêng tư không chuyển. Tắt công tắc: ảnh mới ở lại đĩa, ảnh đã chuyển vẫn đọc từ MinIO.
- Quay lui: tắt công tắc rồi `bench --site <site> execute omni_crm.marketing.s3_media.pull_back --kwargs "{'dry_run': 0}"`.
- Đếm: `bench --site <site> execute omni_crm.marketing.s3_media.pending_count`.

## AI (Prompt 4, ADR 0029)

- Cổng: `bot/ai_client.call_tool_result`, loại Bot Run `Marketing`, chi phí `cost_usd` theo `bot/pricing.py`.
  Lớp `marketing/ai.py` chặn theo ngân sách USD/tháng và chuyển sang `ai_fallback_model` khi mô hình chính lỗi
  hoặc trả sai schema sau 2 lần sửa. Token Marketing không tính vào hạn mức token/ngày của bot chat.
- Q11: brief chiến dịch và tài liệu nội bộ không phải dữ liệu khách, gọi với `customer_data=False`.
  (Ghi ở đây và ADR 0029; sẽ chép sang docs/12 "Đã xác nhận" khi docs/12 trên máy chủ hết thay đổi dở.)
- Khung chat: `planner_send(text, files, session_id)` -> job nền -> hỏi lại tối đa 3 câu cả phiên (nút gợi ý) hoặc
  kế hoạch JSON -> chấm điểm từng bài -> `planner_create(session_id)` tạo chiến dịch + bài + nền tảng rồi đi qua
  `approval.submit` / `approve` (Manager: lên lịch; User: Chờ duyệt; dưới ngưỡng: dừng ở Chờ duyệt kèm lý do).
  Realtime `oc_plan_update`. Phiên lưu cache 24 giờ, chỉ chủ phiên đọc.
- AI chỉ lên bài Facebook / Zalo OA (TikTok chưa có quyền đăng). Giờ đăng phải sau hiện tại ≥ 30 phút và trong
  khoảng ngày chiến dịch. Kênh đăng mặc định: kênh bật tạo sớm nhất của nền tảng (`channels.default_channel`).
- Chấm điểm: 4 tiêu chí (thông tin 40, kêu gọi 20, giọng văn 20, độ dài 20), luật cứng chỉ hạ điểm (số tiền /
  phần trăm không có nguồn, tiêu đề Zalo > 150). `quality_score` chỉ bộ chấm ghi được; sửa tiêu đề/caption/ảnh
  thì điểm về 0. Duyệt bị chặn khi còn `[cần bổ sung]` hoặc thiếu ảnh cho fb_photo / fb_multi_photo / zalo_article.
- Kho tri thức: `Omni KB Category`, `Omni KB Document`, `Omni KB Chunk`. Lưu tài liệu -> job `long` lập chỉ mục
  (PDF qua pypdf, DOCX đọc XML, TXT/MD). Truy hồi BM25 không dấu, gộp `Omni Knowledge Item`. `kb_ask` trả lời kèm
  nguồn; `kb_feedback(run, Đúng|Cần sửa|Sai)` lưu vào Bot Run.
- API mới: `ai_budget`, `planner_send`, `planner_state`, `planner_create`, `score_item`, `kb_overview`, `kb_reindex`,
  `kb_ask`, `kb_feedback`.

## Lead và chiến dịch (Prompt 5)

- Landing page: `omni_utm.js` (đã có từ V2-05) lưu UTM lần truy cập đầu vào sessionStorage và gửi kèm form.
  `form_lead.resolve_campaign` tìm chiến dịch theo `utm_campaign`; `marketing/attribution.py` tìm bài theo
  (chiến dịch, `utm_content`) và điền `omni_content_item`, `omni_funnel_stage`. Mã không khớp: Lead vẫn tạo, giữ UTM gốc.
- Nguồn đầu tiên giữ nguyên (`omni_campaign` = "Chiến dịch nguồn"); lần sau cập nhật `omni_last_campaign` và ghi
  dòng nhật ký "Khách điền thêm form … - Chiến dịch … - bài …". Lead mới: "Lead tạo từ form landing page /spd/ - …".
- Lead Ads: chiến dịch lấy theo mã chiến dịch Meta hoặc `Omni Lead Form.campaign` (tương đương `leadads_form_ids`
  trong đề bài, không thêm trường mới).
- Bình luận / tin nhắn từ bài đăng: CHƯA làm. Cần webhook `feed` (bình luận) của Meta và quyền
  `pages_manage_engagement` / `pages_read_user_content` mà token Trang chưa có, đồng thời phải sửa luồng intake đang
  có thay đổi dở trên máy chủ. Sẽ làm khi có quyền Meta và intake ổn định.
- Giao diện: patch `v3.marketing_lead_ui` thêm khối "Marketing" (chiến dịch, bài đăng, UTM nguồn/kênh, giai đoạn phễu)
  ngay sau khối "Bot AI" ở cột phải trang Lead, và thêm "Chiến dịch nguồn" vào bộ lọc nhanh. Cột danh sách Lead do
  `CRMLead.default_list_data()` của app crm quyết định (không sửa app crm): người dùng thêm cột "Chiến dịch nguồn" bằng
  nút Cột của danh sách.

## Số liệu và Báo cáo (Prompt 6)

- Cron `23 * * * *` -> `insights.sync_due`: chạy khi hub bật và đủ `insights_sync_hours` giờ từ lần trước (0 = tắt).
  Target "Đăng thành công" trong 30 ngày, bỏ bài chế độ thử (`dryrun-…`). Lỗi một bài ghi Error Log, không dừng job.
- Facebook: cảm xúc / bình luận / chia sẻ (quyền pages_read_engagement, token Trang hiện có); tiếp cận / hiển thị /
  lượt bấm cần `read_insights` (token chưa có) nên để trống. Tên metric đánh dấu `# VERIFY`. Zalo OA: chưa có API số
  liệu bài viết được xác nhận, để trống.
- Cột chỉ số là Int (mặc định 0): `insights_fields` ghi chỉ số nào có thật; báo cáo chỉ cộng chỉ số có trong đó, còn
  lại trả None để giao diện hiện "—".
- `marketing_report(filters)` / `export_report(filters)` (Excel 4 trang). Lọc theo chiến dịch, nền tảng, từ/đến ngày
  (giờ đăng dự kiến); Lead đếm theo `omni_campaign` và ngày tạo Lead, khớp danh sách Lead lọc cùng điều kiện.

## API trang Marketing (Prompt 3)

`list_campaigns(status)`, `campaign_detail(name)`, `item_detail(name)`, `approve_campaign(name)` (POST, từng bài qua
quy tắc duyệt, trả kết quả từng bài), `get_calendar(month, year, campaign, platform)`.
