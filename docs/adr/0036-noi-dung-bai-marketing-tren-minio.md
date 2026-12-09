# ADR 0036 · Nội dung bài marketing lưu trên MinIO, database chỉ giữ chỉ mục

Ngày: 2026-12-02 · Trạng thái: Người phụ trách duyệt 02/12/2026 (theo các đề xuất dưới); đã có code và test trên nhánh `v3/36-noi-dung-bai-tren-minio`, chưa triển khai; chờ Việt review · Liên quan: ADR 0028
(Marketing Hub), ADR 0033 (kho S3 cho ảnh và tệp), ADR 0035 (video, PDF)

## Bối cảnh

- Người phụ trách (02/12/2026): mọi bài đăng tạo từ chiến dịch marketing phải lưu trọn trên MinIO, không để nội dung
  trong database của máy chủ CRM. Mục tiêu nêu ra: giảm tải máy chủ, an toàn dữ liệu, gom dữ liệu về một kho, bảo mật.
  Đã chọn mức "nội dung lên MinIO, database giữ chỉ mục" (không bỏ hẳn bản ghi khỏi database).
- Kiểm trên site `miyano` ngày 02/12/2026: 4 chiến dịch, 20 bài. Ảnh, video, PDF của bài đã ở MinIO theo ADR 0033
  (12 object, 3,3 MB, bucket `crm-media`, thư mục `omni-content-item/<bài>/`), không còn tệp nào trên đĩa.
- Phần còn trong database là chữ: `title`, `caption`, `quality_note`, `landing_page`, `media_items[].alt_text` của
  `Omni Content Item`. Tổng cỡ vài chục KB cho 20 bài.
- Database còn giữ bản sao nội dung ở chỗ khác: `tabVersion` (DocType bật `track_changes`), `tabDeleted Document`
  (bài đã xóa), và các bản sao lưu site (restic lên MinIO, `sao-luu-yhct.timer`).
- Mã đọc `caption`: bộ đăng (`publisher/content.py`, `zalo.py`, `facebook.py`), chấm điểm (`scoring.py`), duyệt
  (`approval.py`), AI lập chiến dịch (`planner.py`, `prompts.py`), giao diện `/crm` (`views.py`, `api.py`, patch 0002).
- Bộ đăng bài (cron mỗi phút), danh sách, bộ lọc, báo cáo, insights truy vấn database theo trạng thái, giờ đăng, chiến
  dịch. MinIO không truy vấn theo trường được.

## Các lựa chọn

1. **Nội dung lên MinIO, database giữ chỉ mục** (người phụ trách chọn). Database không còn chữ của bài; vẫn truy vấn
   được theo trạng thái và lịch. Đổi lại: MinIO ngừng thì không xem, sửa, đăng được bài.
2. Giữ nguyên database, ghi thêm bản đầy đủ lên MinIO mỗi lần lưu. Ít rủi ro nhất nhưng nội dung vẫn ở database:
   không đạt yêu cầu.
3. Bỏ hẳn bản ghi khỏi database (Virtual DocType đọc MinIO). Phải viết lại bộ đăng, danh sách, duyệt, báo cáo; mỗi
   lượt cron phải liệt kê cả kho; không có transaction. Loại.

## Quyết định

Chọn 1.

### Chia dữ liệu

| Ở MinIO (nội dung) | Ở database (chỉ mục) |
| --- | --- |
| `caption`, `quality_note`, `landing_page`, `media_items[].alt_text` | `name`, `title`, `campaign`, `status`, `pillar`, `funnel_stage`, `quality_score`, `utm_content`, `approved_by`, `approved_at` |
| Ảnh, video, PDF (đã có, ADR 0033) | Địa chỉ `/omni-media/...` của tệp; `content_key`, `content_hash` (mới) |
| Bản chụp chỉ mục lúc ghi (để object tự đủ nghĩa khi đọc từ hệ thống khác) | Toàn bộ `Omni Content Target` (lịch, trạng thái đăng, chỉ số) và `Omni Campaign` |

`title` ở lại database vì danh sách, lịch và báo cáo hiển thị theo tiêu đề (xem "Cần người phụ trách quyết" mục 1).

### Object

- Khóa: `omni-content-item/<bài>/content/<giờ UTC>-<8 ký tự hash>.json`. Mỗi lần lưu ghi một object mới, không ghi
  đè: lịch sử sửa bài nằm ở MinIO thay cho `tabVersion`. `content_key` trong database trỏ bản hiện hành.
- Nội dung: `schema` (số phiên bản), `item`, các trường nội dung, bản chụp chỉ mục (`title`, `campaign`, `pillar`,
  `funnel_stage`, `utm_content`), `saved_by`, `saved_at`. Không chép địa chỉ tệp: tệp được `s3_media` đổi địa chỉ sau
  khi lưu bài nên bản chép sẽ sai; tệp nằm cùng thư mục với nội dung.
- Một thư mục `omni-content-item/<bài>/` chứa trọn một bài: nội dung (`content/`) và tệp.
- Xóa bài: object nội dung giữ lại trên MinIO (thay thùng rác `tabDeleted Document`, nơi chỉ còn chỉ mục).

### Ghi và đọc

- Ghi (`before_save`): ghi object lên MinIO trước, rồi mới ghi `content_key`, `content_hash` vào database. Database
  quay lui thì còn object mồ côi (vô hại, báo cáo "Kho ảnh MinIO" đã có trạng thái Mồ côi).
- **MinIO lỗi lúc lưu: từ chối lưu và báo người soạn.** Khác ADR 0033 (ảnh ở lại đĩa chờ đẩy): nội dung không còn chỗ
  nào khác để ở tạm.
- Đọc: `load_from_db` của `Omni Content Item` nạp nội dung từ MinIO theo `content_key` (`s3_content.hydrate`), nhớ
  trong phạm vi một request / một job (không dùng Redis, để nội dung không nằm thêm ở máy chủ CRM). Mã dùng `get_doc`
  và `frappe.client.get` / `set_value` (giao diện `/crm`) không phải sửa. Đã rà: không chỗ nào đọc các cột nội dung
  bằng `get_all` hay SQL. Mã mới **không được** đọc các cột này bằng `frappe.db.get_value` / `get_all` (sẽ ra rỗng).
- Bộ đăng: đến giờ mà MinIO lỗi thì coi là lỗi tạm, thử lại theo lịch 1/5/15 phút có sẵn.
- Cơ chế trong Frappe (đã chốt, thử trên v15.107): các cột nội dung **vẫn là cột thật** (không dùng `is_virtual`, để
  công tắc bật tắt được mà không đổi schema). Controller bỏ trống các trường này quanh lệnh ghi (`db_insert`,
  `db_update` của bài và của dòng `Omni Content Media`) rồi trả lại giá trị cho document.
- `track_changes` vẫn bật: lịch sử ghi tiêu đề, trạng thái và việc `content_key` đổi; `save_version` che phần nội dung
  nên chữ không vào `tabVersion`. `after_delete` bỏ phần nội dung trước khi Frappe chép vào `tabDeleted Document`.
- Bộ đăng (`publisher/content.build`): không đọc được nội dung thì ném `ProviderError` (lỗi tạm).

### Công tắc và quay lui

- Công tắc `content_on_s3` trên `Omni Media Storage` (mặc định tắt, độc lập với công tắc ảnh `enabled`, cần endpoint
  và bucket). Tắt: bài lưu lần tới ghi nội dung về database và bỏ `content_key`; bài chưa lưu lại vẫn đọc từ MinIO.
- `s3_content.push_all` (mặc định chỉ đếm): chuyển bài cũ, mỗi bài ghi object, đọc lại so hash, rồi mới bỏ trống cột.
- `s3_content.pull_back` (mặc định chỉ đếm, từ chối khi công tắc còn bật): ghi nội dung về database, giữ object.
- `s3_content.pending_count`: số bài còn nội dung trong database và số bài đã ở kho.
- Báo cáo "Kho ảnh MinIO": object nội dung hiện là Khớp (bản hiện hành), Thiếu trên MinIO, hoặc "Bản nội dung cũ";
  thêm ô "Bài còn nội dung trong database".

### Chuyển dữ liệu cũ

1. Sao lưu site.
2. Ghi object cho 20 bài, đọc lại và so hash.
3. Xóa nội dung khỏi cột của `tabOmni Content Item`.
4. Xóa nội dung cũ khỏi `tabVersion` và `tabDeleted Document` của DocType này. **Không quay lui được**: chạy riêng,
   sau khi người phụ trách xác nhận.

### Thứ tự làm

1. `s3_content.py` (ghi, đọc, nhớ đệm) và test với kho S3 giả; chốt cơ chế Frappe.
2. Controller `Omni Content Item`, công tắc, hai trường chỉ mục mới.
3. Sửa các chỗ đọc: bộ đăng, chấm điểm, duyệt, AI lập chiến dịch, `views.py`, `api.py`.
4. Lệnh chuyển và quay lui; báo cáo "Kho ảnh MinIO" hiện thêm object nội dung.
5. Chạy trên site test, rồi `miyano`.

## Hệ quả

- **Tải máy chủ gần như không đổi.** Phần nặng (tệp) đã rời đĩa từ ADR 0033; chữ của 20 bài chỉ vài chục KB. Mỗi lần
  mở bài thêm một lượt gọi MinIO.
- **MinIO thành bản duy nhất của nội dung.** Đây không phải bản dự phòng: mất bucket là mất bài. Cần bật versioning
  hoặc sao lưu cho bucket `crm-media` (chưa kiểm). Giấy phép AIStor Free hết hạn quá 30 ngày thì kho chỉ đọc: không
  lưu được bài mới; quá 90 ngày: Marketing Hub ngừng.
- **Gom về một kho: đạt.** Hệ thống khác đọc được bài bằng JSON có `schema`.
- **Bảo mật: đạt một phần.** Bản sao lưu và dump database không còn nội dung bài. Người có quyền Marketing trên CRM
  vẫn đọc được qua CRM. Mã hóa lưu trữ phía MinIO chưa kiểm.
- Nội dung vẫn đi qua database ở: tiêu đề bài, `Omni Content Target.last_error`, nhật ký gọi AI (nếu ghi prompt). Cần
  rà ở bước 3.
- Phiên AI lập chiến dịch giữ kế hoạch (có caption) trong Redis 24 giờ, và `Omni Bot Run.output_json` giữ đầu ra AI
  trong database: ngoài phạm vi ADR này, ghi ở `docs/12` mục D.
- Không đổi hành vi với khách: bài đăng ra Facebook, Zalo như cũ.
- `hooks.py` trên máy chủ có thay đổi chưa commit của người khác: không thêm hook mới, dùng controller sẵn có.

## Cần người phụ trách quyết

Đã quyết 02/12/2026 ("làm theo đề xuất"): `title` ở lại database; `Omni Campaign` chưa chuyển.

Còn mở:

1. Có xóa lịch sử cũ trong `tabVersion`, `tabDeleted Document` không (không quay lui được)? Chưa có lệnh; chưa làm.
2. Ai bật versioning hoặc sao lưu cho bucket `crm-media` trước khi chuyển dữ liệu thật?
3. Ngày triển khai lên `miyano` và chạy `push_all` cho 20 bài hiện có.
