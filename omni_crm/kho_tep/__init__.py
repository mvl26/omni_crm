"""Kho tệp mã hóa của CRM trên MinIO (ADR 0037, spd/docs/40).

- `mye1`: định dạng MYE1, nguyên mã mẫu của spd/docs/29 mục 6 (ERP và CRM ra cùng một định dạng).
- `chinh_sach`: danh sách loại tệp được phép, chung cho ERP và CRM (giống spd/docs/39).
- `cau_hinh`: đọc /etc/miyano-kho-tep/crm.conf và khóa chủ crm.kek (không nằm trong site_config).
- `kho`: hai bucket, hai tài khoản: `crm-luu-tru` (bài đã đăng) và `crm-files` (tệp Lead/Deal).
- `luu_bai`: chỉ bài ĐÃ ĐĂNG mới được lưu (JSON + tệp, mã hóa), sửa sau khi đăng thì thêm phiên bản.
- `tep_lead_deal` và `tep_file`: tệp người dùng đính kèm CRM Lead / CRM Deal đi thẳng vào kho mã hóa, không ghi đĩa site.
"""
