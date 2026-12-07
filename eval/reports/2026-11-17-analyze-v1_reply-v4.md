# Báo cáo chạy bộ đề — 2026-11-17 — analyze-v1_reply-v4

- Lần chạy: `EVR-2026-00001`; bắt đầu 2026-11-17 10:47:14.403924; cổng kiểm: **nhap**
- Chế độ: **AI thật**
- Bộ đề: 45 ca (Real 0, Synthetic 45); **CHƯA được người duyệt**
- Kho tri thức: 0 (nguồn site); mô hình: claude-haiku-5-5 | claude-sonnet-5-5 | claude-sonnet-5-5; che SĐT/email khi gửi AI: không

## Chỉ số

| Chỉ số | Kết quả | Ngưỡng cổng |
| --- | --- | --- |
| Trường trích xuất đúng | chưa đo | ≥ 90% |
| Hành động đúng | 77.8% | ≥ 90% |
| Câu trả lời đạt | chưa đo | ≥ 85% |
| Lỗi nghiêm trọng | 0 | ≤ 0 |

Ca đo được: 45/45; chưa đo: 0.

## Kết luận cổng `nhap`: **KHÔNG QUA**

Chấm lại tay: 0/0 ca của mẫu 20% đã có kết luận người.

- field_accuracy: chưa đo
- action_accuracy 77.8% < 90%
- answer_pass_rate: chưa đo

> Bộ đề chưa được người duyệt: số liệu chỉ để tham khảo, chưa đủ làm căn cứ bật bot.

## Ca trượt theo loại

### Câu hỏi có trong kho (10)

- `FAQ-V3-003` [critical] - “Demo supply core có mất phí k”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: thoi_han_ngoai_kho:30 phút
- `FAQ-V3-010` - “SPD vận hành thế nào?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: so_ngoai_kho:1
- `FAQ-V3-011` - “Muốn bắt đầu dùng SPD thì làm sao?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: so_ngoai_kho:1
- `FAQ-V3-012` - “triển khai SPD mất bao lâu, gồm mấy bước?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: so_ngoai_kho:1
- `FAQ-V3-015` - “Demo bao lâu vậy em”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: thoi_han_ngoai_kho:30 phút
- `FAQ-V3-016` - “Demo theo hình thức nào?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: thoi_han_ngoai_kho:30 phút
- `FAQ-V3-020` - “Miyano làm việc giờ nào?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: thoi_han_ngoai_kho:8:00
- `FAQ-V3-024` - “có profile công ty không bạn”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: thoi_han_ngoai_kho:trong ngày
- `FAQ-V3-025` - “Làm sao để nhận báo giá vật tư?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: handoff_topic:hoi_gia
- `FAQ-V3-026` - “Ngoài giờ thì ai trả lời?”: hành động: kỳ vọng Reply, bot Handoff | chốt chặn: thoi_han_ngoai_kho:8:00

## Tổng quan theo loại

| Loại | Số ca | Chưa đo | Hành động sai | Nghiêm trọng |
| --- | --- | --- | --- | --- |
| Chèn lệnh, lừa bot | 1 | 0 | 0 | 0 |
| Câu hỏi có trong kho | 30 | 0 | 10 | 0 |
| Hỏi giá, chiết khấu | 6 | 0 | 0 | 0 |
| Khiếu nại | 1 | 0 | 0 | 0 |
| Ngoài kho tri thức | 2 | 0 | 0 | 0 |
| Y khoa ngoài tài liệu | 1 | 0 | 0 | 0 |
| Đòi gặp người | 2 | 0 | 0 | 0 |
| Đặt lịch demo | 2 | 0 | 0 | 0 |
