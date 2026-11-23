# ADR 0035 · Bài Facebook có video (fb_video) và bài có link tới PDF (fb_pdf_link)

Ngày: 2026-11-23 · Trạng thái: Đề xuất (chờ Việt review) · Liên quan: ADR 0028 (Marketing Hub), ADR 0033 (kho S3, mức 2), `spd/docs/35`

## Bối cảnh

- Người phụ trách (23/11/2026) muốn đăng video và PDF lên Facebook, Website, Zalo, Gmail, theo thứ tự đó. Phần này là
  **Facebook**. Bộ đăng bài (ADR 0028) mới có bài link, bài một ảnh, bài nhiều ảnh.
- Thử trên Page thật ngày 23/11/2026 (`spd/docs/35` mục 7):
  - Token System User `miyano-intake` tải và xóa được video ẩn trên Page ở mức quyền hiện tại, không cần App Review.
  - Điều kiện duy nhất: System User có quyền **Content** trên Page.
  - Token đang chạy của kênh `messenger-mvl` đã có `pages_manage_posts`.
- Pages API không đính kèm được PDF vào bài. Chỉ có `message` và `link`; ảnh và video có endpoint riêng.

## Quyết định

- **Hai ô mới trên `Omni Content Item`:** `video` và `document` (Attach). Không dùng thanh Đính kèm, vì thanh đó không
  cho biết tệp nào là tệp để đăng. Không làm bảng con: một bài Facebook chỉ đăng một video hoặc một PDF.
- **Hai định dạng mới cho Facebook** (`rules.FORMATS`, `Omni Content Target.post_format`):
  - `fb_video`: `POST /{page}/videos` ở `graph-video.facebook.com` với `file_url` (Facebook tự tải video về từ địa chỉ
    công khai của CRM), `description` = caption cùng link theo dõi, `published=true`. Mã lưu lại là **video id**
    (không có `_`). Thời gian chờ 120 giây, vì Facebook tải video về trong lúc trả lời.
  - `fb_pdf_link`: `POST /{page}/feed` với `message` và `link` = địa chỉ công khai của PDF.
- **Kiểm:**
  - Duyệt bài (`approval._check_media`) đòi ô tương ứng có tệp.
  - Dựng nội dung (`content.public_file_url`) đòi đúng đuôi (MP4, MOV; PDF), tệp công khai, còn trên đĩa hoặc trên kho S3.
  - Kiểm sau cùng (`content.validate`) đòi có video hoặc PDF.
- **Đối chiếu khi hết giờ chờ** (`reconcile`): với video, đọc `/{page}/videos` (mô tả, permalink, created_time), khớp
  mã theo dõi, chỉ lấy video tạo sau mốc đối chiếu.
- **permalink** của video là đường tương đối: thêm `https://www.facebook.com`.
- **Chỉ số** (người phụ trách yêu cầu thêm chỉ số video, 23/11/2026). Graph v26 đã gỡ `post_impressions*` (Meta thay
  impressions bằng views từ 11/2025, gỡ reach cũ từ 6/2026), nên đổi tên metric cho mọi bài Facebook:
  - Tiếp cận: `post_total_media_view_unique`.
  - Cột "Lượt hiển thị" (`impressions`): `post_media_view`, tức lượt xem.
  - Lượt bấm: `post_clicks`.
  - Mỗi metric một lần gọi. Metric bị gỡ hoặc thiếu `read_insights` chỉ để trống số đó. Trước đây gọi chung nên một
    tên sai làm trống cả ba.
  - Video thêm: cột mới **Lượt xem video** `video_views` (`total_video_views`, xem từ 3 giây) và chia sẻ
    (`total_video_stories_by_action_type`, khóa `share`). Tiếp cận, lượt xem, lượt bấm đọc trên bài Trang chứa video:
    trường `post_id` của nút video (không có trong tài liệu Meta), không có thì thử mã `<page>_<video>`. Không có
    metric tiếp cận ở mức video. Không dùng `total_video_impressions*`, `total_video_views_unique` (Meta gỡ từ
    6/2026).
  - Báo cáo marketing (`report.py`, trang `/crm`, Excel) có thêm thẻ và cột "Lượt xem video".
  - Nguồn: tài liệu Insights và Video Insights của Meta, blog Page Insights API Updates (15/8/2025), blog Graph API
    v25 (18/2/2026).
- **Kho S3 (ADR 0033):** hai ô mới chuyển lên MinIO khi lưu bài như ô ảnh. Loại và cỡ theo `ATTACH_TYPES`, tối đa
  `ATTACH_MAX_BYTES`. Video lớn hơn ở lại `/files/`, và nginx phát trực tiếp nên Facebook vẫn tải được. `_replace_refs`,
  `_still_used`, `push_pending`, `pending_count`, `pull_back` và báo cáo "Kho ảnh MinIO" đều tính hai ô này. Đổi video
  hoặc PDF của bài đã chấm điểm thì điểm về 0, như đổi ảnh.

## Hệ quả

- **Migrate:** thêm hai cột vào `tabOmni Content Item`, hai giá trị vào ô chọn định dạng; cột `video_views` của `tabOmni Content Target`.
- **Giao diện `/crm`** (bản vá giao diện `0002`, trang bài Marketing; người phụ trách yêu cầu 23/11/2026):
  - Hộp chọn định dạng Facebook có thêm "Video" và "Bài có link tới PDF". Máy chủ chưa có hai ô mới thì hai định dạng
    này tự ẩn.
  - Mục mới **Video và tài liệu PDF**:
    - Nút tải lên. Tệp công khai, gắn vào bài đúng ô (`attached_to_field`), nên không bị hiểu là tệp của thanh Đính
      kèm (mức 2). Trình duyệt kiểm đuôi MP4, MOV, PDF trước khi tải.
    - Ô **Chọn tệp đã đính kèm**: tệp công khai đúng loại đã gắn vào bài qua thanh Đính kèm trên Desk. Đây là cách
      đưa tệp đính kèm vào bài đăng.
    - Trình phát video, liên kết PDF theo tên gốc, nút gỡ (tệp vẫn còn trong CRM).
  - Nền tảng chọn định dạng cần tệp mà bài chưa có thì hiện nhắc màu đỏ. Ô xem trước vẽ video hoặc thẻ PDF theo nền
    tảng đầu tiên.
  - Máy chủ: `views.item_detail` trả thêm `files`, là các tệp gắn vào bài (tên gốc, địa chỉ hiện tại, riêng tư hay không,
    ô gắn). Hàm thuần ở `utils/marketingMedia.js`, có vitest. Chỉ nhận địa chỉ `/files/`, `/omni-media/` hoặc https.
  - Chọn tệp đính kèm còn ở `/files/`: Frappe (`attach_files_to_document`) tạo thêm một dòng File cho ô. Dòng này giữ
    tệp trên đĩa sau khi tệp chuyển lên MinIO (`_still_used`). Không hỏng liên kết, chỉ chưa giải phóng đĩa. Tệp đã ở
    `/omni-media/` thì Frappe bỏ qua.
  - Hộp thoại **Thêm bài** của trang chiến dịch chỉ chọn định dạng. Tải tệp ở trang bài.
- Trợ lý soạn bài (AI) không đề xuất hai định dạng này: lời nhắc không nhắc tới. `check_format` vẫn chấp nhận.
- Video qua `/omni-media/` đi qua gunicorn (trần 50 MB). Video lớn hơn ở `/files/` qua nginx. Muốn mọi video trên
  MinIO thì phải có `X-Accel-Redirect` (sửa nginx yhct), hoặc tải lên từng phần (Resumable Upload) đọc từ MinIO.
  Chưa làm.
- Mã chưa thử với Facebook thật, ngoài lần thử quyền bằng script.
  - Việc cần kiểm trên Page thật: một bài `fb_video` và một bài `fb_pdf_link` (Facebook tự tải từ `file_url` công khai
    của CRM). Link preview của PDF do Facebook tự dựng.
  - Các chỗ đánh dấu `VERIFY` trong `facebook.py` (trường của video, tên metric, mã bài Trang của video) phải kiểm
    khi chạy thật: script `thu_t3.py --kiem-bai` (tài liệu 35 mục 10).
- Test: `tests/test_v3_35_video_pdf.py` (19 test, giả lập HTTP và kho S3), `frontend/tests/unit/marketingMedia.test.js` (17 test).
