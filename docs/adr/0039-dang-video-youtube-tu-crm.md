# ADR 0039 · Đăng video và Shorts lên YouTube từ Marketing Hub

Ngày: 2026-12-08 · Trạng thái: Đề xuất, Việt đồng ý sửa tệp Marketing Hub (08/12/2026), chờ review PR · Liên quan: ADR 0028 (Marketing
Hub), ADR 0035 (ô video của bài), ADR 0036 (nội dung bài trên kho S3, hiện có trên máy chủ, chưa lên GitHub), `spd/docs/44` (kênh YouTube cho chiến dịch)

## Bối cảnh

- Người phụ trách (08/12/2026) muốn đăng video và Shorts lên kênh YouTube của công ty ngay từ CRM, trước các việc
  quảng cáo khác trong `spd/docs/44`. Đăng video lên kênh là việc miễn phí, đi qua **YouTube Data API v3**. Quảng cáo
  trả tiền thì vẫn chạy ở Google Ads, không thuộc ADR này.
- Điều đã kiểm trên tài liệu của Google (08/12/2026):
  - Từ 02/11/2026, video tải lên từ dự án API **chưa qua kiểm duyệt (audit)** không còn bị khóa ở chế độ riêng tư.
    Hạn mức mặc định đủ dùng: `videos.insert` tốn 1 đơn vị, tối đa 100 video mỗi ngày.
  - API không có cờ "Shorts". YouTube tự xếp video vào Shorts khi video **dọc hoặc vuông và dài tối đa 3 phút**.
  - Tải lên theo giao thức **resumable**:
    - `POST` để mở phiên, Google trả địa chỉ phiên ở header `Location`.
    - `PUT` từng khúc, mỗi khúc là bội số của 256 KiB. Còn thiếu thì Google trả `308` kèm `Range`; xong thì trả
      `200`/`201` kèm thông tin video.
    - Hỏi phiên còn thiếu bao nhiêu bằng `PUT` với `Content-Range: bytes */tổng`. Nhận `404`/`410` nghĩa là phiên hết hạn.
  - Chính sách cho nhà phát triển (Required Minimum Functionality, III.C.3):
    - Người dùng tự đặt tiêu đề, mô tả và chế độ hiển thị.
    - Ứng dụng không được tự thêm chữ vào nội dung nếu người dùng không đồng ý rõ ràng.
    - Phải hiện liên kết tới Điều khoản dịch vụ YouTube.
    - Chính sách bảo mật phải dẫn tới Chính sách quyền riêng tư của Google và chỉ cách thu hồi quyền.
    - Thu hồi quyền ngay trong ứng dụng: thu hồi token ngay và xóa dữ liệu lấy từ API trong 7 ngày. Thu hồi ở trang
      Google: xóa trong 30 ngày (III.D.2.c).
    - Số liệu như lượt xem lấy bằng quyền của người dùng được giữ lâu, nhưng cứ 30 ngày phải kiểm lại quyền còn hiệu
      lực (III.E.4.b).
  - OAuth:
    - Ứng dụng kiểu External ở trạng thái **Testing** có refresh token **hết hạn sau 7 ngày**. Ở trạng thái
      **In production** mà chưa xác minh thì vẫn dùng được: Google hiện màn cảnh báo, tối đa 100 người dùng.
    - Refresh token không dùng trong 6 tháng sẽ mất hiệu lực.
- Marketing Hub hiện có:
  - Hàng chờ đăng (`dispatch` → `run.publish_target`) và giao diện Adapter (publish / reconcile / fetch_permalink /
    fetch_insights / check).
  - Ba loại lỗi: dữ liệu (không thử lại), nhà cung cấp (thử lại sau 1, 5, 15 phút), cấp quyền (đánh dấu kết nối lại).
  - Ô `video` của bài (ADR 0035).
  - TikTok là nền tảng không gắn `Omni Channel`.

## Các lựa chọn

1. **Thư viện `google-api-python-client`.**
   - Ưu: có sẵn phần tải lên resumable.
   - Nhược:
     - Thêm nhiều gói phụ thuộc, phải cài lại môi trường trên yhct.
     - Khó tự giữ phiên tải lên qua nhiều lần thử của hàng chờ.
     - Khó giả lập trong test.
2. **Gọi REST bằng `requests`, tự làm resumable và OAuth** (giống Facebook và Zalo trong Hub).
   - Ưu: không thêm gói; tự kiểm soát việc thử lại, giữ phiên và phân loại lỗi theo ba loại của Hub.
   - Nhược: phải tự viết và tự test phần tải theo khúc.
3. **Kênh YouTube là một dòng `Omni Channel`.**
   - Nhược: Omni Channel gắn với hộp thư và webhook. YouTube ở đây chỉ dùng để đăng bài, không nhận tin.
   - Nhược: mã Facebook và Zalo dùng chung Omni Channel sẽ phải tránh dòng YouTube ở nhiều chỗ.
4. **Một DocType Single `Omni YouTube Settings` cho một kênh** (giống TikTok: nền tảng không có `channel_account`).

## Quyết định

Chọn **2 + 4**.

### Mô hình

- **DocType mới `Omni YouTube Settings`** (Single; quyền Omni Admin, System Manager), gồm các ô:
  - `client_id`, `client_secret` (Password): OAuth client kiểu Web application.
  - `redirect_uri`: chỉ đọc, CRM tự điền.
  - Thông tin kênh: `channel_title`, `channel_id`, `uploads_playlist_id`.
  - Người và lúc kết nối, các quyền đã cấp.
  - `refresh_token` (Password, ẩn).
  - `category_id`: mặc định 28 (Khoa học và công nghệ).
  - `default_language`: mặc định `vi`.
- **`Omni Content Target`:**
  - Thêm nền tảng `YouTube` và hai định dạng: `yt_video`, `yt_short`.
  - Thêm mục "YouTube" gồm:
    - `yt_privacy`: public / unlisted / private, mặc định public.
    - `yt_append_link`: thêm link theo dõi vào cuối mô tả, mặc định có.
    - `yt_notify_subscribers`: báo người đăng ký kênh, mặc định có.
    - `yt_made_for_kids`: video cho trẻ em, mặc định không.
    - `yt_synthetic_media`: có cảnh tạo hoặc sửa bằng AI trông như thật, mặc định không.
    - `yt_tags`: thẻ, cách nhau bằng dấu phẩy.
  - Nền tảng YouTube không gắn `Omni Channel`: `rules.NO_CHANNEL_PLATFORMS`.

### Kết nối (`marketing/youtube/connect.py`, `api/youtube_connect.py`)

- Chỉ Omni Admin bấm "Kết nối kênh YouTube" trên form `Omni YouTube Settings`.
- OAuth chạy với PKCE S256, `access_type=offline`, `prompt=consent`, hai quyền `youtube.upload` và `youtube.readonly`.
- `state` và mã PKCE giữ trong cache 10 phút, gắn với người bấm.
- Khi Google gọi lại, CRM lần lượt:
  1. Đổi mã lấy token.
  2. Kiểm đã có quyền tải lên và có refresh token.
  3. Đọc kênh của tài khoản.
  4. Lưu refresh token và thông tin kênh.
- Tài khoản không có kênh, hoặc thiếu quyền, thì CRM thu hồi token ngay và báo lỗi.
- "Ngắt kết nối" thu hồi token ở Google, xóa token và thông tin kênh trong CRM, xóa luôn số liệu video (lượt xem,
  thích, bình luận) đã lưu.
- Job hằng ngày `verify_authorization` (3:41, `hooks.py`) xin mã truy cập mới để kiểm quyền còn hiệu lực:
  - Google trả `invalid_grant` (thu hồi ở trang Google, đổi mật khẩu, 6 tháng không dùng, ứng dụng ở Testing) thì xóa
    token, thông tin kênh và số liệu, ghi lý do ở dòng YouTube của Thiết lập > Mạng xã hội.
  - Lỗi khác (mạng, Client secret sai) thì giữ nguyên, hôm sau kiểm lại.
- Giữ mã video và link bài sau khi thu hồi: đó là kết quả thao tác đăng của chính CRM, cần để đối chiếu Lead với bài.
- "Kiểm tra kết nối" đọc kênh và so `channel_id`. Nút này nằm trên form và ở /crm > Thiết lập > Mạng xã hội.
- Access token chỉ giữ trong cache (khoảng 1 giờ), không ghi vào DB.

### Đăng (`marketing/publisher/youtube.py`, `marketing/youtube/client.py`)

- Tiêu đề video lấy từ tiêu đề bài; mô tả lấy từ caption. Link theo dõi chỉ được thêm vào cuối mô tả khi người soạn
  tick ô đó.
- CRM **không cắt** chữ của người dùng. Gặp các trường hợp sau thì báo lỗi dữ liệu:
  - Tiêu đề trên 100 ký tự.
  - Mô tả trên 5000 byte.
  - Thẻ trên 500 ký tự.
  - Có dấu `<` hoặc `>`.

  Các kiểm này chạy ngay lúc duyệt bài (`approval.approve`), và chạy lại lúc đăng.
- Video đọc từ ô `video` của bài, trên đĩa hoặc trên kho S3 (`s3_media.file_content`):
  - Tệp riêng tư cũng đọc được.
  - Chỉ nhận MP4, M4V, MOV, WebM, tối đa 512 MB.
- Với `yt_short`, CRM đọc phần đầu tệp MP4/MOV (`moov`/`mvhd`/`tkhd`, có tính góc xoay) để kiểm video dọc hoặc vuông
  và dài tối đa 3 phút. Không đạt thì báo lỗi dữ liệu trước khi tải lên.
- Tải theo khúc 8 MiB:
  - Lỗi mạng giữa chừng: hỏi phiên còn thiếu bao nhiêu rồi gửi tiếp.
  - Địa chỉ phiên giữ trong cache 5 ngày, theo dòng đăng và dấu vân tay của tệp. Lần thử sau của hàng chờ dùng lại
    phiên này, nên không tải trùng.
  - Phiên đã xong thì lấy luôn video.
  - Phiên hết hạn (`404`/`410`) thì mở phiên mới.
- Phân loại lỗi của Google:
  - Lỗi dữ liệu: `400`, hoặc các lý do như `invalidTitle`, `invalidDescription`, `invalidTags`.
  - Lỗi cấp quyền (đánh dấu kết nối lại): `401`; `403` không phải hạn mức; `invalid_grant` (refresh token hết hạn hoặc bị
    thu hồi).
  - Lỗi nhà cung cấp (thử lại): `quotaExceeded`, `uploadLimitExceeded`, `rateLimitExceeded`, `5xx`, mất mạng.
  - Hết giờ chờ là lỗi mơ hồ: lần sau CRM đối chiếu trước khi đăng lại.
- Đối chiếu (`reconcile`):
  1. Phiên đã xong thì lấy video của phiên.
  2. Nếu không, và mô tả có link theo dõi, tìm mã theo dõi trong 10 video mới nhất của kênh (`playlistItems`).
- Số liệu lấy qua `videos.list` (1 đơn vị hạn mức mỗi video), ghi vào các ô sẵn có:
  - `viewCount` → `video_views`.
  - `likeCount` → `likes`.
  - `commentCount` → `comments`.
- Link bài:
  - Shorts: `https://www.youtube.com/shorts/<id>`.
  - Video thường: `https://www.youtube.com/watch?v=<id>`.
- Chế độ thử (`dry_run`) và sandbox giữ như các nền tảng khác: không gọi Google.

### Giao diện /crm

- Trang bài: hộp "Thêm nền tảng" có YouTube và hai định dạng, không có ô chọn kênh. Các ô YouTube:
  - Chế độ hiển thị.
  - Thẻ.
  - Bốn ô tick (link theo dõi, báo người đăng ký, trẻ em, AI).
  - Số ký tự của tiêu đề.
  - Liên kết tới Điều khoản dịch vụ YouTube.
- Trang chiến dịch: hộp "Thêm bài" có YouTube; đổi nền tảng thì đổi về định dạng đầu tiên.
- Lịch: nhãn ngắn "YT".
- Thiết lập > Mạng xã hội: dòng YouTube có các nút:
  - "Kiểm tra quyền".
  - "Kết nối" hoặc "Định Cấu Hình": mở form `Omni YouTube Settings` trên Desk.

## Hệ quả

- **Sửa tệp của Việt (Marketing Hub)**, mỗi tệp vài dòng. Việt đã đồng ý (08/12/2026):
  - `rules.py`, `publisher/base.py`, `channels.py`, `api.py` (`check_channel`), `approval.py`, `insights.py`, `hooks.py`,
    `views.py`.
  - `omni_content_target` (`.py`, `.json`).
  - Một dòng trong `tests/test_v2_02_checks.py`: thêm `api/youtube_connect.py` vào danh sách API đã duyệt.
  - Năm tệp giao diện: `marketing.js`, `marketingMedia.js`, `MarketingPost.vue`, `MarketingCampaign.vue`,
    `MarketingCalendar.vue`; và `SocialChannelsSettings.vue`, `MarketingAISettings.vue`. Nằm trong
    `crm_frontend_patch/0010-youtube.patch`, áp sau giao diện mới 0004–0009 (nhánh `feat/crm-ui-ux-gop`).
- **Phải migrate**: thêm DocType mới và các ô mới. `hooks.py` thêm một job (mục dưới): sau khi cài phải restart để bộ lập lịch đọc lại.
- **IT phải làm trên Google Cloud** (hướng dẫn ở `spd/docs/44`):
  1. Bật YouTube Data API v3.
  2. Màn đồng ý OAuth kiểu External, chuyển sang **In production**. Để ở Testing thì token hết hạn sau 7 ngày.
  3. Tạo OAuth client kiểu Web application, redirect URI là
     `https://<site>/api/method/omni_crm.api.youtube_connect.callback`.
  4. Dán Client ID và Client Secret vào form. Không gửi qua chat hay email.
- **Chính sách quyền riêng tư của website phải bổ sung** trước khi dùng thật (III.A.1, III.A.2):
  - Có dùng YouTube API Services; dùng tính năng là đồng ý Điều khoản dịch vụ YouTube (https://www.youtube.com/t/terms).
  - Liên kết tới Chính sách quyền riêng tư của Google (http://www.google.com/policies/privacy).
  - CRM truy cập, lưu, dùng, chia sẻ dữ liệu gì.
  - Cách thu hồi quyền tại https://security.google.com/settings/security/permissions, và CRM xóa gì khi bị thu hồi.
  - Địa chỉ liên hệ.
- `hooks.py` thêm một job cron (3:41 hằng ngày), nối ở cuối tệp như khối ADR 0033.
- Một CRM chỉ một kênh YouTube. Muốn nhiều kênh thì phải đổi sang bảng con hoặc Omni Channel (ADR mới).
- Video lớn đọc hết vào bộ nhớ worker, nên giới hạn ở 512 MB. Tệp lớn hơn thì đăng tay trên YouTube Studio.
- Mỗi lần tải lên dùng chung hạn mức 100 video mỗi ngày của dự án Google Cloud.
- Test: `omni_crm/tests/test_v3_39_youtube.py` (TD39). Giả lập Google; có tải theo khúc, nối tiếp phiên, đối chiếu,
  lỗi, OAuth, xóa số liệu khi ngắt kết nối hoặc khi Google báo đã thu hồi.
