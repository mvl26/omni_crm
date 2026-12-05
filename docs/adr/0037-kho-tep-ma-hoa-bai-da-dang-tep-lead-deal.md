# ADR 0037 · Kho tệp mã hóa MYE1 trên MinIO: lưu bài ĐÃ ĐĂNG (crm-luu-tru) và tệp CRM Lead/Deal (crm-files)

Ngày: 2026-11-26 · Trạng thái: Đề xuất (chờ Minh review; báo Việt) · Liên quan: ADR 0028 (Marketing Hub), ADR 0033 (kho ảnh
crm-media), ADR 0035, `spd/docs/29` (MYE1), `spd/docs/39` (ERP, cùng chính sách loại tệp), `spd/docs/40`

## Bối cảnh

Người phụ trách trả lời ngày 26/11/2026:
- Câu 5: lưu cả ảnh, video, PDF lẫn nội dung chữ và tệp dữ liệu khác, **đã mã hóa**; tệp có thể dùng để tấn công thì
  không cho vào.
- Câu 6: đưa tệp đính kèm Lead/Deal của CRM (và ERP, `spd/docs/39`) lên MinIO.
- Câu 8: chỉ bài **đã đăng** mới lưu lên server; không cho đăng lung tung, giới hạn việc đăng.

Ràng buộc: MinIO AIStor Free không mã hóa khi lưu, một ổ HDD ở văn phòng dùng chung; R2 hoãn. Frappe v15 có hook ghi
(`write_file`) và xóa (`delete_file_data_content`) tệp nhưng **không có hook đọc** (`File.get_content` mở đĩa).

## Quyết định

1. **MYE1** đúng nguyên mã `spd/docs/29` mục 6 (`kho_tep/mye1.py`). Khóa object `<năm>/<tháng>/<32 hex ngẫu nhiên>`,
   không URL ký sẵn, tệp ≤ 25 MB. Khóa chủ `crm-2026-11` ở `/etc/miyano-kho-tep/crm.kek` (root:mvl 640), cấu hình
   MinIO ở `/etc/miyano-kho-tep/crm.conf`: **không** trong site_config.json (đi theo bản sao lưu của Frappe).
2. **Hai bucket, hai tài khoản**: `crm-luu-tru` (chỉ ghi thêm, không xóa) và `crm-files`. Versioning, bản cũ 30 ngày.
3. **Lưu bài đã đăng** (`kho_tep/luu_bai.py`, DocType `Omni Content Archive`): có ít nhất một `Omni Content Target`
   `Đăng thành công` thật (không tính `dryrun-…` của Chế độ thử, không tính `wp_draft`). JSON (chữ, tiêu đề, chiến
   dịch, kênh, giờ đăng, mã và link bài, người soạn, người duyệt, danh sách tệp kèm khóa object) và từng tệp đều mã hóa.
   Dấu nội dung đổi thì thêm phiên bản; số liệu không tính. Kích hoạt bằng `on_update` của bài và job 10 phút.
   Xem lại: danh sách Omni Content Archive, nút "Mở bản lưu (giải mã)".
4. **Tệp CRM Lead/Deal** (`kho_tep/tep_lead_deal.py`, `kho_tep/tep_file.py`, DocType `Omni Kho Tep`):
   - Ghi đè lớp File (`override_doctype_class`), chỉ đổi hành vi với tệp `/kho-tep/<mã>`; File khác gọi `super()`.
   - Tệp đi kho: gắn CRM Lead/Deal, tải qua `upload_file` **có** `folder` (ô tải lên của Frappe/Frappe CRM). Tab
     Messenger/Zalo không gửi `folder` nên tệp tab ở lại đĩa: `media_out._lead_file` chỉ nhận `/private/files/`,
     `voice_to_mp3` đưa đường đĩa cho ffmpeg. Ảnh đại diện (`image`) và tệp do mã tạo cũng ở lại đĩa.
   - `file_url = /kho-tep/<mã>`, Frappe coi như tệp từ xa (`is_remote_file`). `get_content()` giải mã (thư kèm tệp).
   - Mở tệp: `page_renderer` `KhoTepRenderer`: đăng nhập, đọc được tài liệu mà một File có đường đó gắn vào, giải mã,
     phát theo chính sách (PDF và ảnh raster inline + `CSP: sandbox`, loại khác `attachment`, luôn `nosniff`,
     `no-store`). Tạo File trỏ vào tệp kho có sẵn đòi quyền đọc tệp đó (chặn tự tạo File để lấy tệp của Lead khác).
   - Bản thứ hai: bản mã ở `LOCAL_DIR` (mặc định `/var/lib/miyano-kho-tep/crm`, ngoài site). Đọc bản này trước;
     MinIO ngừng thì vẫn nhận và mở tệp, job đẩy bù. Xóa: object xóa (versioning giữ 30 ngày), bản trên máy vào
     thùng rác 30 ngày.
   - Chép bù `chep_bu` (chạy thử mặc định), quay lui `keo_ve`.
5. **Chính sách loại tệp chung ERP/CRM** (`kho_tep/chinh_sach.py`, giống `spd/docs/39`): danh sách cho phép, kiểm cả
   đuôi và chữ ký đầu tệp; CRM không nhận XML. Áp cho mọi tệp người dùng đính kèm Lead/Deal (công tắc `chan_loai_tep`,
   bật cả khi chưa bật kho) và cho tệp của bản lưu bài.
6. **Sửa ADR 0033** (câu 8): công tắc `chi_chuyen_bai_da_duyet` (mặc định bật): ảnh và tệp của bài chỉ lên crm-media
   khi bài đã được duyệt (Đã lên lịch trở đi). Bài nháp giữ tệp trên máy CRM. crm-media vẫn **không** mã hóa (tệp
   công khai để Facebook/Zalo tải).
7. **Giới hạn người đăng**: không thêm mã; dùng `require_approval = 1` của Việt và chỉ gán `Marketing Manager` (role
   có sẵn) cho người được đăng. Không tạo Role mới.

## Hệ quả

- Hook thêm bằng `them_hooks_kho_tep.py` (một khối cuối hooks.py): `override_doctype_class["File"]`,
  `Omni Content Item.on_update`, cron `3-59/10 * * * *` (quét bài, đẩy tệp chờ), cron `35 3 * * *` (thùng rác),
  `page_renderer`. Migrate tạo 4 DocType. Không build lại `/crm`, không đổi nginx, không đổi tường lửa.
- Lớp File bị ghi đè là điểm rủi ro chung: mọi tải lên đi qua `OmniKhoFile.save_file`. Test giữ nguyên hành vi Data
  Import, tab Messenger/Zalo, tệp marketing, tệp không gắn tài liệu.
- Tệp đã vào kho không còn đọc được bằng đường đĩa (`get_full_path`): mã đọc đĩa trực tiếp (ffmpeg, kb.py) không được
  dùng cho tệp `/kho-tep/`.
- Mất khóa chủ = mất mọi tệp và bản lưu đã mã hóa: khóa cất ở hai nơi (spd/docs/40 mục 10 bước 5).

## Quay lui

Tắt hai công tắc; `tep_lead_deal.keo_ve` kéo tệp về `/private/files/`; gỡ khối hook (`them_hooks_kho_tep.py --go`);
bản vá gỡ bằng `git revert`. Bản lưu bài trên crm-luu-tru giữ lại (chỉ đọc).
