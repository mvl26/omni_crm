# Patch giao diện tab "Zalo" cho Frappe CRM (V3-01, ADR 0016)

Ngoại lệ có chủ đích của quy tắc "không sửa app `crm`": chỉ **frontend**, chỉ bản **crm v1.73.0** (`3942bf65625f0602e41a15d8657298f83dd80b4b`, ghi ở `CRM_VERSION`). Lý do và rủi ro: `docs/adr/0016-tab-zalo-trong-giao-dien-crm.md`.

## Gồm gì

| Tệp | Việc |
| --- | --- |
| `0001-zalo-tab.patch` | `git diff` của crm v1.73.0: 17 tệp mới (`ZaloTab.vue`, `ZaloIcon.vue`, `composables/zalo.js`, `utils/zaloThread.js`, `tests/unit/zaloThread.test.js`; V3-05 thêm `AssistantTab.vue`, `composables/assistant.js`, `utils/assistantChat.js`, `tests/unit/assistantChat.test.js` cho tab **Trợ lý**; `utils/callNotes.js`, `tests/unit/callNotes.test.js` cho nội dung cuộc gọi; `composables/leadContact.js` cho nút **Tạo liên hệ**; V3-07 thêm nút **Xin số điện thoại** và dòng quỹ tin ngoài 48 giờ trong `ZaloTab.vue`; ADR 0023 thêm `MessengerTab.vue`, `MessengerIcon.vue`, `composables/messenger.js`, `utils/messengerThread.js`, `tests/unit/messengerThread.test.js` cho tab **Messenger**) và 6 tệp sửa vài dòng (`Activities/CallArea.vue` hiện nội dung cuộc gọi, ADR 0016 mục 14, `pages/Lead.vue`, `pages/Deal.vue`, `Activities.vue`, `ActivityHeader.vue`, `SidePanelLayout.vue` chỉ thêm CSS, ADR 0016 mục 12). Tab Messenger chỉ thêm dòng vào 4 tệp đã có trong danh sách, không thêm tệp crm bị sửa mới |
| `0003-binh-luan-facebook.patch` | ADR 0038: tab **Bình luận** trên Lead/Deal và trang **Bình luận Facebook** (mục dưới) |
| `0004-ui-he-thiet-ke.patch` | Thiết kế lại /crm, hệ thiết kế Miyano: màu navy, chữ Noto Sans, khung nổi, thẻ nhận diện ở trang con (mục "Giao diện Miyano" dưới) |
| `0005-ui-khung.patch` | Thiết kế lại /crm, nhóm Khung: thanh bên di động đủ mục, tô mục cha ở trang con, bảng thông báo khớp khung và dịch được (mục "Giao diện Miyano" dưới) |
| `0006-ui-dashboard.patch` | Thiết kế lại /crm, Trang tổng quan: thẻ có viền ở cả hai chế độ, số liệu đậm, đầu trang di động gọn (mục "Giao diện Miyano" dưới) |
| `0007-ui-nghiep-vu.patch` | Thiết kế lại /crm, trang danh sách: trạng thái Lead/Deal dạng viên, dòng rê chuột ở chế độ tối, thẻ kanban và thẻ Ghi chú nổi khi rê chuột, trạng thái trống có linh vật Miyano (mục "Giao diện Miyano" dưới) |
| `0008-ui-chi-tiet.patch` | Thiết kế lại /crm, trang chi tiết: biểu tượng dòng thời gian tô màu theo loại, chữ gợi ý ô trường bảng bên tiếng Việt, chữ tab trống dịch được, nhận diện Lead/Deal/Liên hệ/Tổ chức trên điện thoại (mục "Giao diện Miyano" dưới) |
| `0009-ui-omni.patch` | Thiết kế lại /crm, phần omni_crm: tab Zalo/Messenger/Bình luận/Trợ lý dùng biểu tượng và màu của frappe-ui, thanh tab cuộn tới tab đang chọn và hiện các tab sau nó, con lăn chuột cuộn ngang thanh tab, tab Trợ lý gọi `start_session` một lần khi mở, chế độ tối đọc được ở các trang marketing, bố cục mới của trang Chiến dịch và trang Bài đăng, lịch đăng content và trang Bình luận Facebook dùng được trên điện thoại (mục "Giao diện Miyano" dưới) |
| `0010-youtube.patch` | ADR 0039: nền tảng **YouTube** (Video, Shorts) trên trang bài, chiến dịch, lịch và Thiết lập > Mạng xã hội (mục dưới) |
| `apply.sh` | Áp / kiểm (`--check`) / gỡ (`--revert`) patch. Idempotent. Từ chối nếu crm không đúng commit, nếu tệp đích đang bị sửa, hoặc patch không khớp. Kiểm theo chuỗi (patch sau được sửa tệp patch trước đã sửa) |
| `build.sh` | Dựng lại giao diện (`yarn build`) bằng Node >= 20.19; sao lưu giao diện đang chạy và tự phục hồi nếu build lỗi |
| `CRM_VERSION` | tag và commit crm mà patch dành cho |

## Yêu cầu

- Node >= 20.19 (đã thử với 20.20.2) và yarn. Node 18 (Node mặc định của bench này) KHÔNG đủ. Không cài vào hệ thống: dùng nvm trong thư mục người dùng (`nvm install 20`); `build.sh` tự tìm trong PATH rồi `~/.nvm/versions/node/*`, hoặc đặt `NODE_BIN_DIR=/đường/dẫn/tới/bin`.
- `apps/crm` đúng commit trong `CRM_VERSION`, sạch ở 6 tệp bị sửa. (`frontend/node_modules` đã có từ lần cài crm; thiếu thì `build.sh` chạy `yarn install --frozen-lockfile`.)
- App `omni_crm` đã cài trên site (API `omni_crm.api.zalo_tab`, `omni_crm.api.messenger_tab`) và đã `bench migrate` (trường `zalo_tab_disabled`; ADR 0023 thêm `messenger_tab_disabled`, `messenger_in_activity_enabled`, `messenger_media_send_enabled`). Không có `omni_crm` (hoặc bản `omni_crm` cũ chưa có API Messenger) thì tab tương ứng tự ẩn.

## Cách áp trên một bench khác

```bash
cd <bench>/apps/omni_crm/omni_crm/crm_frontend_patch
./apply.sh --check          # chỉ kiểm, không sửa gì
./apply.sh                  # áp lên <bench>/apps/crm (hoặc: ./apply.sh /đường/dẫn/crm)
./build.sh                  # dựng giao diện (vài phút đến vài chục phút tùy máy)
bench --site <site> clear-cache
```

Sau đó tải lại trang CRM bằng Ctrl+Shift+R (CRM là PWA, có thể giữ bản cũ). Không cần `bench build` và không cần restart. Thời gian: `apply.sh` vài giây; `build.sh` xem báo cáo V3-01 (đo trên máy dev đang tải cao: nhiều phút).

## Rủi ro và quay lui

- `vite build` xóa thư mục `crm/public/frontend` rồi ghi mới. Nếu bị ngắt giữa chừng (Ctrl+C, mất điện, hết bộ nhớ) giao diện CRM của mọi người dùng hỏng cho tới khi build lại. `build.sh` đã chép bản đang chạy vào `<crm>/.omni_zalo_backup/` và tự phục hồi khi build **báo lỗi**; nếu tiến trình bị giết cứng thì phục hồi tay: `rm -rf crm/public/frontend && cp -a .omni_zalo_backup/frontend crm/public/frontend && cp -a .omni_zalo_backup/crm.html crm/www/crm.html`.
- Nên làm ngoài giờ làm việc, hoặc build thử ở một worktree riêng rồi mới chép.
- Gỡ hẳn: `./apply.sh --revert && ./build.sh`. Chỉ ẩn tab (không build lại): tích `zalo_tab_disabled` (tab Zalo) hoặc `messenger_tab_disabled` (tab Messenger) trong Omni Settings.
- Giao diện đã build nằm ngoài git của crm: `bench update` có thể ghi đè mã nguồn (mất tab sau lần build kế tiếp) hoặc báo xung đột ở 6 tệp bị sửa.

## Nâng cấp crm sau này

1. `./apply.sh --revert` (đưa 6 tệp về nguyên bản; tệp mới bị xóa).
2. Nâng cấp crm (`bench update --apps crm` hoặc cách của bạn).
3. Tạo lại patch cho bản mới (mục dưới); sửa tay phần xung đột nếu `git apply --check` báo (thường chỉ là `tabs` trong `Lead.vue`/`Deal.vue`).
4. Sửa `CRM_VERSION`, `./apply.sh`, `./build.sh`.

## Tạo lại patch (cho bản crm khác)

```bash
git -C <bench>/apps/crm worktree add --detach <bench>/worktrees/crm-x <tag-moi>
# áp tay các thay đổi (hoặc git apply --3way ...), thử build và test trong worktree:
cd <bench>/worktrees/crm-x/frontend && ln -s <bench>/apps/crm/frontend/node_modules node_modules
yarn build && npx vitest run && npx eslint <các tệp>
# xuất patch: tệp mới cần `git add -N` để có trong diff
cd .. && git add -N frontend/src frontend/tests && git diff -- frontend/src frontend/tests > <omni_crm>/crm_frontend_patch/0001-zalo-tab.patch
git worktree remove --force <bench>/worktrees/crm-x
```

Không đưa `auto-imports.d.ts`, `components.d.ts` hay thư mục build vào patch.

Worktree phải nằm ở `<bench>/worktrees/<tên>`: `src/socket.js` của crm đọc `../../../../sites/common_site_config.json`, đặt chỗ khác thì `vite build` báo "Could not resolve" (lỗi môi trường, không phải lỗi patch). vitest không cần điều này.

Số test hiện tại (`npx vitest run`, 2026-11-13, sửa realtime phòng `doc:`): **10 tệp, 263 test** (ADR 0027 đợt 2: 10 tệp, 255 test; ADR 0027: 10 tệp, 238 test; ADR 0026: 10 tệp, 207 test; ADR 0023: 10 tệp, 192 test; trước tab Messenger: 9 tệp, 167 test).

## Nhắn từ trang Zalo OA

Tab có nút **Mở chat Zalo OA** (https://oa.zalo.me/chat, cửa sổ mới 480 px) (đủ uid+oaid thì chỉ nút và dòng "Mở chat với <tên>"; thiếu thì hiện hướng dẫn tìm tay, mã Zalo + **Sao chép**). Mở đúng hội thoại bằng `?uid=<mã Zalo>&oaid=<mã OA>` (oaid chữ thường; thiếu thông tin thì mở trang chung). Nhúng iframe KHÔNG khả thi (Chrome chặn, thử 2026-11-04). Tắt cả tab bằng `zalo_tab_disabled`.

Lưu ý: `build.sh` chỉ phục hồi khi build báo lỗi (không bắt Ctrl+C/kill) và thư mục `.omni_zalo_backup/` nằm trong `apps/crm`, chưa được crm ignore: xóa nó khi giao diện mới đã ổn.

## Tab Messenger (ADR 0023)

Tab **Messenger** cạnh tab Zalo trên trang Lead và Deal, chỉ hiện khi `omni_crm.api.messenger_tab.tab_state` trả `enabled` (công tắc `messenger_tab_disabled`; lời gọi lỗi thì ẩn). Logic nằm ở `MessengerTab.vue` và hàm thuần `utils/messengerThread.js` (vitest); gom bong bóng, giờ, thẻ tóm tắt của bot dùng lại `utils/zaloThread.js` bằng import, KHÔNG sửa `ZaloTab.vue` hay `zaloThread.js`.

- Đính kèm của khách là tệp đã lưu trong CRM: ảnh vẽ nội tuyến, video/âm thanh có trình phát (`<video controls>`, `<audio controls>`), CHỈ khi URL là `/files` hoặc `/private/files` sạch (cùng luật `isInlineImageUrl`, không `..`, `//`, khoảng trắng); tệp khác và URL http(s) chỉ là liên kết (`noopener noreferrer`); tệp không lưu được hiện "📎 tên (ghi chú)", không liên kết. Không `v-html`.
- Khung soạn: ô chữ, **Gửi qua Messenger**, nút 📎 chỉ khi máy chủ trả `compose.can_send_media` (công tắc `messenger_media_send_enabled`). Tệp tải lên CRM như tab Zalo (`upload_file`, riêng tư, gắn Lead/Deal đang mở) rồi gọi `send_attachment`; loại và cỡ kiểm ngay khi chọn theo `compose.media_accept`, `compose.media_max_mb` (máy chủ kiểm lại). Có lời nhắn thì máy chủ gửi thành tin riêng trước tệp. Không có xác nhận phí, quỹ tin hay nút xin số như Zalo. Cờ `sending` giữ suốt lúc tải tệp và gửi (không gửi đôi); chữ đã đi mà tệp bị chặn thì ô chữ được xóa để bấm lại không gửi chữ hai lần.
- Nút **Mở hộp thư Meta** mở `contact.inbox_url` (chỉ nhận `https://business.facebook.com/`, tab mới, `noopener,noreferrer`); liên kết thiếu hoặc lạ thì mở hộp thư chung của Meta Business Suite kèm nhắc chọn đúng Page.
- Mẫu tin nhắn (ADR 0026): nút **Mẫu tin** cạnh nút 📎, chỉ hiện khi `compose.can_send`. Lần đầu mở bảng chọn mới gọi `omni_crm.api.messenger_tab.get_templates` (`doctype`, `name` như `get_conversation`; một resource mỗi tab, không thăm dò; đang tải / lỗi tải hiện ngay trong bảng, lỗi có nút **Thử lại**). Máy chủ đã lọc, sắp xếp và điền sẵn nội dung theo Lead và người dùng. Mỗi mục: tiêu đề, dưới là ghi chú chữ mờ; mẫu lỗi (`error`) bị khóa và hiện "Mẫu lỗi: …"; hơn 5 mẫu thì có ô tìm theo tiêu đề, ghi chú, nội dung (không phân biệt hoa thường và dấu). Chưa có mẫu: "Chưa có mẫu tin nhắn" kèm liên kết Desk `/app/omni-chat-template` (tab mới, `noopener noreferrer`). Chọn mẫu CHỈ điền vào ô soạn (ô đang có chữ khác thì hỏi `window.confirm` như tab Zalo trước khi thay), con trỏ về cuối ô; KHÔNG tự gửi. Mẫu dài hơn `compose.max_chars` vẫn được điền: nút Gửi khóa và có dòng báo độ dài. Hàm thuần `templateList`, `filterTemplates`, `applyTemplate`, `overLimit` trong `utils/messengerThread.js` (vitest); resource ở `useMessengerTemplates` (`composables/messenger.js`). Không thêm tệp crm nào ngoài 4 tệp Messenger đã có.
- Tương tác Messenger (ADR 0027), khung soạn: nút 📎, **Mẫu tin**, 😊, **Sticker** nằm ở một hàng công cụ riêng phía trên ô soạn (ô soạn không bị bóp hẹp trên màn nhỏ). **😊** (khi `compose.can_send`): bảng dựng sẵn 78 emoji, 4 nhóm Mặt cười, Cử chỉ, Tim & biểu tượng, Đồ vật (không thêm gói npm); bấm một emoji thì chèn tại con trỏ ô soạn (thay phần đang bôi đen, không đọc được con trỏ thì nối cuối), bảng đóng, con trỏ đứng sau emoji trong ô soạn; KHÔNG gửi. **Sticker** (khi `compose.can_send_sticker`): nút 👍 gửi ngay `compose.like_sticker_id`; ô tìm (ngừng gõ 400 ms, từ 2 ký tự thì gọi `sticker_search`); duyệt bộ (`sticker_packs` khi mở bảng lần đầu, bấm bộ thì `sticker_pack`, nút quay lại). Bấm một sticker là GỬI ngay qua `send_sticker` (như Messenger), bảng đóng; chữ và tệp đang soạn giữ nguyên. Danh sách đệm theo tab; `error` của máy chủ (sandbox, thiếu App Secret...) hoặc lời gọi lỗi hiện trong bảng kèm **Thử lại**. Ảnh sticker chỉ vẽ khi URL là https thuộc `fbcdn.net`, `fbsbx.com`, `facebook.com` (đúng host hoặc tên miền con, như `STICKER_HOSTS` của máy chủ), `referrerpolicy="no-referrer"`. Mọi nút gửi khóa khi đang gửi.
- ADR 0027, thao tác trên một tin: nút **⋯** cạnh bong bóng (hiện khi rê chuột, luôn hiện trên màn cảm ứng) mở bảng gồm: hàng cảm xúc 👍 ❤ 😆 😮 😢 😠 (khi `compose.can_react` và `msg.can_react`; cảm xúc Page đang thả được tô, bấm lại hoặc **Bỏ** để gỡ) gọi `react`; **Trả lời** (khi `compose.can_send` và tin có `mid`; mã `sandbox:` chỉ khi site đang sandbox, như máy chủ) hiện thanh "Đang trả lời <người gửi>: <chữ>" trên ô soạn, ✕ để bỏ; tin chữ / tệp / sticker kế tiếp gửi kèm `reply_to_doctype` + `reply_to`, thanh tự xóa khi tin mang trích dẫn đã xếp hàng (bị chặn thì giữ); chọn mẫu hoặc emoji không xóa thanh; **Ẩn trong CRM** (khi `msg.can_hide`, hỏi `window.confirm` vì khách vẫn thấy tin) hoặc **Bỏ ẩn** cho tin đã ẩn (quản lý) gọi `hide_message`. Máy chủ kiểm lại mọi quyền; lỗi hiện toast; xong thì tải lại hội thoại.
- ADR 0027, hiển thị: chip cảm xúc dưới bong bóng (của khách, tiêu đề "Khách"; của Page, tiêu đề "Bạn / nhân viên"); trích dẫn "↪ <người gửi>: <chữ>" phía trên nội dung, bấm để cuộn tới tin gốc và làm nổi nó 1,6 giây ("↪ Tin gốc không còn hiển thị" khi máy chủ trả `missing`); sticker sale gửi: ảnh 120 px, không có ảnh hợp lệ thì 👍 lớn (sticker thích) hoặc "[Sticker]"; sticker khách gửi (đính kèm `type: sticker`): tệp đã lưu trong CRM thì vẽ nhỏ (cùng luật `/files`, `/private/files` sạch), chưa tải về được thì "[Sticker]"; tin đã ẩn (chỉ quản lý nhận được) mờ đi, có nhãn "Đã ẩn trong CRM". Tải lại hội thoại chỉ tự cuộn xuống cuối khi có tin mới hoặc lần tải đầu (thả cảm xúc, ẩn tin, thăm dò 30 giây không kéo mất chỗ đang đọc). Hàm thuần `insertAtCursor`, `isStickerUrl`, `stickerView`, `stickerQuery`, `stickerPackList`, `stickerList`, `replyTarget`, `replyPayload`, `quoteLabel`, `reactionChips`, `reactionChoices`, `messageActions` trong `utils/messengerThread.js` (vitest); kho sticker ở `useMessengerStickers` (`composables/messenger.js`). Không thêm tệp crm nào ngoài 4 tệp Messenger đã có.
- ADR 0027 đợt 2, **ghi âm** và **chuyển tiếp**. **🎤** trong hàng công cụ, chỉ hiện khi máy chủ trả `compose.can_send_voice`: cần công tắc `messenger_media_send_enabled` VÀ ffmpeg trên máy chủ (đổi sang MP3; `omni_ffmpeg_path` trong site_config hoặc `ffmpeg` trong PATH). Bật gửi tệp mà thiếu ffmpeg: nút khóa, rê chuột thấy `compose.voice_reason`. Bấm thì trình duyệt xin micro (trang phải là HTTPS) và ghi bằng MediaRecorder (kiểu đầu tiên nhận được: `audio/webm;codecs=opus`, `audio/webm`, `audio/ogg;codecs=opus`, `audio/mp4`); thanh ghi có chấm đỏ, thời gian mm:ss / tối đa, **Dừng**, **Hủy**; tự dừng ở `compose.voice_max_seconds` (300 giây). Dừng xong: nghe lại (`<audio controls>` từ object URL), **Gửi ghi âm**, **Ghi lại**, **Hủy**. Gửi: tải lên như 📎 (`upload_file`, riêng tư, gắn Lead/Deal đang mở) với tên `ghi-am-YYYYMMDD-HHMMSS.webm|.ogg|.m4a` (đuôi theo kiểu ghi; máy chủ chỉ xóa bản gốc có tiền tố `ghi-am-`), rồi `send_voice` (kèm tin đang trả lời nếu có; thanh trả lời xóa khi đã xếp hàng); lúc chờ hiện "Đang đổi sang MP3 và gửi…" và mọi nút gửi khác khóa; không ghi khi đang gửi tin khác. Máy chủ đổi sang MP3, xóa bản gốc, gửi kiểu `audio`; bong bóng hiện trình phát (`/private/files/ghi-am-….mp3`). Bị chặn (24 giờ...) thì báo lý do, giữ bản ghi; lời gọi lỗi thì bấm gửi lại dùng lại tệp đã tải (không tải trùng). Micro luôn tắt và object URL được thu hồi khi dừng, hủy, đổi Lead hoặc đóng tab; micro bị chặn / không có / trình duyệt không hỗ trợ: báo bằng tiếng Việt, không gửi gì. **Chuyển tiếp** trong menu **⋯**, chỉ khi `msg.can_forward`: CHỈ tin Page đã gửi (sale, bot, nhân viên trên Meta), đang hiện, có nội dung; KHÔNG bao giờ chuyển tin của khách này cho khách khác (dữ liệu cá nhân), máy chủ kiểm lại. Hộp thoại: ô tìm (ngừng gõ 300 ms; mở là tải một lần với ô trống) gọi `forward_targets` (tối đa 20 khách Messenger của Lead khác mà người dùng được sửa), mỗi khách hiện "Gửi được" hoặc lý do của máy chủ (vd. ngoài 24 giờ) và bị khóa khi không gửi được. Chọn một khách: `window.confirm` ("Khách nhận sẽ thấy như tin mới từ Page") rồi `forward`; xong thì "Đã chuyển tiếp" (bị chặn: lý do), đóng hộp thoại, tải lại; lời gọi lỗi thì báo và giữ hộp thoại. Bản chuyển tiếp ở hội thoại của khách nhận có nhãn mờ "Đã chuyển tiếp" (`msg.forwarded`). Hàm thuần `pickRecorderMime`, `voiceBaseMime`, `voiceExtension`, `voiceFileName`, `formatDuration`, `voiceMaxSeconds`, `micErrorText`, `forwardQuery`, `forwardTargetView`, `forwardTargetList`, `messageActions` (thêm `forward`) trong `utils/messengerThread.js` (vitest); ghi âm ở `useVoiceRecorder`, danh sách khách ở `useForwardTargets` (`composables/messenger.js`). Không thêm tệp crm nào ngoài 4 tệp Messenger đã có.
- Realtime (sửa lỗi "tin Messenger/Zalo/email mới chỉ hiện sau F5", 2026-11-13). Máy chủ gửi `omni_inbox_update` vào phòng `doc:CRM Lead/<lead>` và `refetch_resource` (email, hoạt động) vào `doc:CRM Lead/<lead>`, `doc:CRM Deal/<deal>`, ngoài phòng riêng của người phụ trách và người được giao. Giao diện CRM v1.73 không bao giờ gửi `doc_subscribe` nên trình duyệt không vào phòng `doc:` nào: ai không phải người phụ trách / được giao (và mọi người khi Lead chưa có người phụ trách) chỉ thấy tin mới sau lần thăm dò hoặc F5. Patch giờ vào phòng: `Activities.vue` (thêm 5 dòng) vào phòng của trang đang mở (Lead hoặc Deal; trang Deal thêm phòng Lead của Deal, lấy từ trường `lead` của Deal mà khung đã tải sẵn, không gọi API thêm), nên email, hoạt động và tab Zalo cập nhật ngay mà không sửa `ZaloTab.vue`; `MessengerTab.vue` vào phòng `doc:CRM Lead/<lead>` khi đã biết Lead của hội thoại (đổi Lead thì đổi phòng). Rời phòng khi gỡ khung, đóng tab hoặc đổi tài liệu; socket kết nối lại thì vào lại mọi phòng đang cần (phiên mới mất phòng cũ). Khung hoạt động và tab Messenger có thể cùng cần một phòng nên có sổ đếm dùng chung: đóng tab Messenger không làm trang rời phòng Lead. Khi vào phòng, máy chủ Frappe kiểm quyền đọc (`frappe.realtime.can_subscribe_doc`); không có quyền thì không vào. Thăm dò dự phòng của tab Messenger giảm từ 60 xuống 30 giây (vẫn chỉ khi tab trình duyệt đang hiện); tab Zalo giữ 60 giây (không sửa `zaloThread.js`). Hàm thuần `docRooms`, `pageRooms`, `uniqueRooms`, `roomKey`, `roomChanges`, `createRoomCounter`, `syncRooms`, `MESSENGER_POLL_MS` trong `utils/messengerThread.js` (vitest); nối với socket ở `useDocRooms` (`composables/messenger.js`). Không thêm tệp crm nào ngoài các tệp đã có.

## Tab Bình luận và trang Bình luận Facebook (ADR 0038)

`0003-binh-luan-facebook.patch`, áp sau `0001` và `0002` (sửa cùng `Lead.vue`, `Deal.vue`, `Activities.vue`,
`ActivityHeader.vue` với 0001 và `router.js`, `AppSidebar.vue` với 0002). `apply.sh` kiểm các patch theo chuỗi trên một
bản sao tạm của các tệp liên quan, nên máy đã có 0001 + 0002 chỉ cần chạy `./apply.sh` để áp thêm 0003; gỡ thì gỡ từ
patch cuối về đầu.

- Tệp mới: `components/Activities/CommentsTab.vue` (tab **Bình luận**), `components/FacebookComment/CommentThread.vue`
  (danh sách bình luận, câu Trang trả lời, nút **Trả lời** / **Nhắn riêng** / **Ẩn** / **Hiện lại**),
  `pages/FacebookComments.vue` (trang `/crm/binh-luan`), `composables/facebookComment.js`, `utils/facebookComment.js`
  (hàm thuần, vitest `tests/unit/facebookComment.test.js`).
- Hiện khi `omni_crm.api.facebook_comment.tab_state` trả `enabled` (công tắc `fb_comment_enabled`); mục **Bình luận
  Facebook** ở thanh bên và trang theo bài chỉ khi `manager`. Lời gọi lỗi thì ẩn.
- Máy chủ quyết định mọi nút (`can_reply`, `can_private_reply`, `can_hide`); giao diện chỉ hiện theo. Ẩn/hiện hỏi
  `window.confirm`. Nhắn riêng để trống thì máy chủ dùng câu mở đầu đã cấu hình. Ảnh bài và liên kết chỉ khi là https
  thuộc `facebook.com`, `fb.com`, `fbcdn.net`, ảnh có `referrerpolicy="no-referrer"`. Không `v-html`.
- Cập nhật: tín hiệu realtime `omni_inbox_update` có kênh "Facebook Comment" của Lead đang mở, và thăm dò 30 giây.
- Tạo lại 0003: trong worktree crm, `git apply` 0001 rồi 0002, `git add -A` (mốc), sửa, `git add -N` các tệp mới, rồi
  `git diff -- frontend/src frontend/tests > .../0003-binh-luan-facebook.patch` (chỉ phần khác với mốc).

## Giao diện Miyano (thiết kế lại /crm, từ 0004)

Mỗi nhóm thiết kế lại là một patch đánh số, áp sau 0003, gỡ từ patch cuối về đầu. Chỉ đổi giao diện: không đổi route,
lời gọi API, DocType hay quyền.

- **0004, hệ thiết kế.**
  - `src/omni-theme.css` gán lại biến màu sẵn có của frappe-ui cho sáng và tối, đổi font sang Noto Sans (3 tệp `woff2` trong
    `src/assets/fonts/noto-sans/`, giấy phép OFL).
  - `src/omni-ui.css` lo hình khối: khung nổi, thanh bên, thẻ nhận diện ở trang con.
  - Tệp crm gốc chỉ thêm một dòng `@import` vào `src/index.css`, và gắn móc `omni-*` / `data-omni-entity` vào template
    (`DesktopLayout`, `AppSidebar`, `SidebarLink`, `Lead`, `Deal`, `Contact`, `Organization`), không đổi logic.
  - `MarketingCampaign.vue` (của 0002) có thẻ nhận diện, thanh tiến độ (`utils/campaignTimeline.js`) và 3 số liệu.
  - Patch có tệp nhị phân (font), nên tạo bằng `git diff --binary`.
- **0005, khung.**
  - Thanh bên di động thêm Trang tổng quan, Lịch demo, nhóm Marketing và Bình luận Facebook. "Lịch demo" chỉ hiện khi route
    `Demo Calendar` có, tức đã áp `extra/demo-calendar.patch`. "Bình luận Facebook" cùng điều kiện với máy tính (chỉ quản lý,
    khi bật công tắc).
  - Thanh bên tô mục cha khi đang ở trang con (`utils/omniNav.js`, một dòng trong `SidebarLink.vue`).
  - Bảng thông báo cao đúng bằng khung; đầu trang di động có đường kẻ dưới.
  - Bảng thông báo trống bọc `__()` cho tiêu đề và mô tả (`docs/12` UIUX-K-1). Câu mô tả có bản dịch trong
    `omni_crm/translations/vi.csv`; chưa có dòng đó thì câu hiện tiếng Anh như trước.
- **0006, Trang tổng quan.**
  - Thẻ số liệu và thẻ biểu đồ bo 12 px, viền mảnh thay cho bóng (ở chế độ tối thẻ không còn chìm vào nền); số liệu màu đậm.
    CSS bám vào lớp `shadow` có sẵn của `components/Dashboard/DashboardItem.vue`, không sửa tệp đó.
  - `pages/Dashboard.vue` chỉ thêm móc (`omni-dashboard`, `omni-dash-action`, `omni-dash-user`) và `:loading` cho nút Làm mới.
  - Không bỏ hay gộp thẻ nào: bố cục là dữ liệu `CRM Dashboard` do quản trị sửa bằng nút Chỉnh sửa.
- **0007, trang danh sách** (Lead, Deal, Liên hệ, Tổ chức, Ghi chú, Công việc, Call Logs, kanban). CSS trong
  `src/omni-ui.css` (mục 7), một ảnh, và một móc ở hai tệp crm:
  - Trạng thái trong danh sách Lead và Deal là viên bo tròn, nền nhạt pha từ màu trạng thái (`color-mix` với `currentColor`;
    trình duyệt chưa có `color-mix` thì nền xám nhạt). Móc `omni-status` kèm lớp màu của crm gắn vào `ListRowItem` của cột
    trạng thái trong `ListViews/LeadsListView.vue` và `ListViews/DealsListView.vue` (một thuộc tính `:class`, không đổi
    logic). Viên cũng hiện ở tab Deal của trang Liên hệ, Tổ chức (cùng `DealsListView`).
  - Phần còn lại không sửa tệp crm nào (`EmptyState.vue`, `Kanban/KanbanView.vue`, `pages/Notes.vue` giữ nguyên); CSS bám
    vào lớp và thuộc tính sẵn có, như các mục dưới.
  - Chế độ tối: dòng danh sách, thẻ Ghi chú rê chuột tô `--surface-gray-1` trong tấm nội dung. Lớp `hover:bg-surface-menu-bar`
    của frappe-ui tô màu nền ứng dụng, tối hơn tấm, nên trước đây dòng đang rê bị tối đi.
  - Thẻ kanban (bám `[data-column] > [data-name]`, thuộc tính crm dùng khi kéo thả) và thẻ Ghi chú (bộ lớp `group h-56 …
    shadow-sm` chỉ có ở `Notes.vue`) nổi khi rê chuột: viền đậm hơn, bóng nhẹ. Chỉ khi có chuột (`hover: hover`), không
    dùng `transform`.
  - Trạng thái trống (`ListViews/EmptyState.vue`, dùng chung: trang danh sách, tab trống trong trang chi tiết, bảng thông
    báo): linh vật Miyano 48 px (`src/assets/omni/miyano-mark.png`, lấy từ `miyano-landing/logo/`) thay biểu tượng xám; chữ
    giữ nguyên. Trên điện thoại khối chữ rộng 20rem thay vì 4/12 màn hình. Khối "chưa cấu hình" trong Thiết lập (ERPNext,
    Phân cấp, Exotel, Twilio) trông giống nhưng rộng `w-64`, không bị trúng.
  - Patch có tệp nhị phân (ảnh), nên tạo bằng `git diff --binary`.
- **0008, trang chi tiết** (Lead, Deal, Liên hệ, Tổ chức; máy tính và điện thoại). CSS trong `src/omni-ui.css` (mục 3, 8),
  một tệp mới `utils/fieldPlaceholder.js`, và sửa nhỏ ở 6 tệp crm:
  - Dòng thời gian (`Activities/Activities.vue`, thêm một thuộc tính `:data-omni-activity`): vòng tròn 28 px sau biểu tượng,
    màu theo loại hoạt động — tạo Lead xanh lơ, tạo Deal và chuyển Deal xanh lá, bình luận hổ phách, tập tin tím, cuộc gọi
    xanh dương; gọi nhỡ, máy bận đỏ. Dòng đổi trường (added/changed/removed) giữ chấm xám như cũ. Tab Bình luận và tab Cuộc
    gọi vẽ danh sách riêng nên có móc riêng: `data-omni-activity="comment"` và `:data-omni-call="call.status"` (đỏ khi
    "No Answer", "Busy"; còn lại xanh dương).
  - CSS này dùng `[class~='…']` trong `:not()` và `:has()`, không dùng `.lớp`: Tailwind 3 chép mọi quy tắc có lớp tiện ích
    sang các lớp `@apply` nó (`.form-input` của frappe-ui `@apply text-ink-gray-8`), bản chép trong `:not()` khớp sai và tô
    đỏ cả cuộc gọi thành công. Test chặn cách viết `.lớp` trong `:not()`/`:has()`.
  - Chữ tab trống trong `Activities.vue` (Chưa có email nào, Chưa có tập tin đính kèm nào…) đi qua `__()`; bản dịch nằm ở
    `omni_crm/translations/vi.csv`. Chưa có dòng dịch thì chữ hiện tiếng Anh như trước.
  - Bảng bên (`SidePanelLayout.vue`): chữ gợi ý crm ghép sẵn ở máy chủ (`crm_fields_layout.py`, `get_field_obj`:
    "Add <nhãn>..." hoặc "Select <nhãn>...") được dựng lại từ chuỗi đã có bản dịch ("Add {0}", "Select {0}") và nhãn đã
    dịch, nên thành "Thêm Khu vực...", "Chọn Người phụ trách Lead...". Chữ gợi ý quản trị tự đặt thì dịch nguyên câu. Sửa
    phần script: một dòng import, hai dòng gán chữ gợi ý.
  - Điện thoại: `MobileLead.vue`, `MobileDeal.vue` có dải nhận diện ở thanh thao tác (nền xanh lơ / xanh lá, nhãn Lead / Deal
    đứng đầu, nút Chuyển đổi và thao tác dồn phải; không thêm chiều cao). `MobileContact.vue`, `MobileOrganization.vue` gắn
    cùng móc hero như trang máy tính (`omni-hero`, `omni-hero-avatar`, `omni-entity-chip`, `omni-hero-title`).
- **0009, phần omni_crm** (tab Zalo, Messenger, Bình luận Facebook, Trợ lý; trang Bình luận Facebook; trang Marketing).
  Hầu hết là tệp của 0001–0003; tệp crm gốc chỉ thêm `LayoutHeader.vue` (dùng chung), `ActivityHeader.vue` (đã có trong
  0001) và bốn trang chi tiết `Lead.vue`, `Deal.vue`, `MobileLead.vue`, `MobileDeal.vue` (nhãn tab, cuộn thanh tab):
  - `omni-theme.css`: chữ mặc định của `body` là `--ink-gray-8` (frappe-ui không đặt, nên chữ không ghi lớp màu thành chữ
    đen trên nền tối); tối `--ink-red-3` `#FC7474`, sáng `--ink-blue-2` `#0267A3` cho chữ lỗi và Badge xanh đạt 4,5:1.
  - Tab Zalo, Messenger, Bình luận: nút và nhãn dùng `FeatherIcon` thay emoji, tên nút qua `label` hoặc `title` (frappe-ui
    xóa `aria-label` truyền vào `Button`); màu bong bóng, viền dùng biến của
    frappe-ui thay lớp màu cố định (`bg-blue-100`, `border-red-400`...). Emoji trong nội dung tin giữ nguyên.
  - `ActivityHeader.vue`: tiêu đề của 4 tab omni lấy nhãn của tab ("Bình luận FB", "Trợ lý"), không còn tên kỹ thuật.
    Tab bình luận Facebook ở `Lead.vue`, `Deal.vue` đổi nhãn thành "Bình luận FB" để không trùng tab Bình luận của crm.
  - Thanh tab của trang chi tiết: tab đang chọn được crm giữ (địa chỉ `#zalo`, localStorage) nhưng thanh tab cuộn ngang của
    frappe-ui luôn ở đầu, nên tab ở cuối (Zalo, Messenger, Bình luận FB, Trợ lý) nằm ngoài tầm nhìn như đã về tab đầu.
    `utils/omniTabs.js` (mới), `useActiveTabInView`: cuộn tab đang chọn vào khung khi Tabs dựng xong, khi đổi tab, khi danh
    sách tab đổi. Tab đang chọn và tab ngay sau nó đều đã thấy trọn thì không cuộn; nếu không, tab đang chọn về sát mép
    trái (chừa 48px để còn thấy tab trước) và các tab sau hiện tiếp, tới khi hết đường cuộn. Bốn trang gắn `ref="tabsEl"`
    lên `Tabs` và gọi hàm sau `useActiveTabManager` (mỗi trang 5 dòng).
  - Con lăn chuột trên thanh tab (yêu cầu thêm 08/12): cùng hàm trên gắn `wheel` (không `passive`) lên thanh tab, đổi cuộn
    dọc thành cuộn ngang (theo dòng: 40px một dòng; theo trang: một khung). Không chặn, để trang cuộn như thường, khi thanh
    tab đã tới đầu hoặc cuối theo hướng lăn, khi thanh tab không tràn, khi giữ Ctrl (phóng to), hay khi bàn rê đã cuộn
    ngang.
  - Tab Trợ lý (`docs/12` UIUX-P-5). Bấm sang tab thì `AssistantTab.vue` (của 0001) được dựng ba lần trong chưa tới nửa
    giây, và mỗi lần gọi `start_session`. Hai nguyên nhân, cả hai không sửa:
    - `Tabs` của frappe-ui dựng một `Activities` cho mỗi `TabsContent`. `Activities` của tab cũ còn vẽ tab mới một nhịp
      trước khi bị gỡ.
    - `App.vue` của crm gắn `:key="$route.fullPath"` cho `router-view`, nên đổi `#tab` là dựng lại cả trang.
    - Hậu quả: trên site mới, ba lời gọi tranh số series `AST` và một lời gọi trả 500. Bản cũ còn có thể đóng phiên ngay sau
      khi bản mới mở lại nó.
    - Sửa: `utils/omniAssistant.js` (mới). Các bản tab của cùng bản ghi dùng chung một lời gọi `start_session` (đang chạy
      hoặc xong chưa quá 2 giây). Bản cuối cùng bị gỡ thì phiên đóng sau 1,5 giây; tab dựng lại trong lúc đó thì giữ phiên.
      Đóng trang (`pagehide`) thì đóng ngay như cũ.
    - `AssistantTab.vue` chỉ đổi chỗ gọi `start_session`, `close_session`. Không đổi API.
  - Đầu trang (`docs/12` UIUX-P-6). `#app-header` (`AppHeader.vue` trên máy tính, `MobileAppHeader.vue` trên điện thoại)
    là `flex-1`, nên rộng bằng nội dung; tên dài đẩy nút ra ngoài màn hình. Ví dụ: Lead 1138px trong khung 794px ở 1024.
    - CSS (`omni-ui.css` mục 9) cho nó co bằng khung, khi bên trong là đầu trang mặc định của `LayoutHeader` (thẻ header có
      `flex-wrap`). Trang tự dựng đầu trang giữ như crm: Lead, Deal trên điện thoại, Nhập dữ liệu.
    - `Breadcrumbs` của frappe-ui (Lead, Deal, Liên hệ, Tổ chức) không tự cắt chữ, nên mục cuối (tên bản ghi) được cho co
      và cắt bằng dấu …. Luật bám cấu trúc `Breadcrumbs.vue`.
    - `LayoutHeader.vue`: dưới `lg` (điện thoại, máy tính hẹp 768–1023), không đủ chỗ thì nhóm nút xuống dòng dưới, canh
      phải; đủ chỗ thì vẫn một dòng. Từ `lg` một dòng như crm, tên dài cắt bằng dấu ….
    - Trước đây ngưỡng một dòng là `sm`. Ở 768, nhóm nút của Lead (khoảng 450px) không chừa chỗ cho tên, nên tên đè lên nút.
  - Trang Chiến dịch (`MarketingCampaigns.vue`): nút lọc trạng thái kèm số đếm, ô tìm theo tên hoặc mã UTM (không phân biệt
    dấu), thẻ chiến dịch có thời gian chạy, thanh phân bổ bài theo trạng thái (cột đếm của `list_campaigns`), điểm trung
    bình; trạng thái rỗng và không khớp. Vẫn một lời gọi `list_campaigns`, lọc và tìm trên trình duyệt.
  - Trang Bài đăng (`MarketingPost.vue`): khung đầu (`omni-hero`) có các bước duyệt Nháp → Chờ duyệt → Đã lên lịch → Đã
    đăng (Đang xử lý, Thất bại, Đăng một phần, Đã hủy nằm ở bước cuối) và ô điểm chất lượng có vạch ngưỡng; nội dung, ảnh,
    video/PDF, link và UTM bên trái; nền tảng đăng, xem trước, nhật ký đăng bên phải; thanh "Lưu nội dung" dính đáy chỉ
    hiện khi có thay đổi. Tên chiến dịch và tên bài trên đường dẫn cắt bằng dấu …, nhờ luật đầu trang ở trên. Không đổi
    hàm, API hay điều kiện hiện nút. Hàm thuần ở `utils/marketingView.js` (mới).
  - Lịch đăng content: cặp nền/chữ của mục đạt 4,5:1 ở hai chế độ; trên điện thoại ô thấp hơn, mục chỉ hiện giờ.
  - Trang Bình luận Facebook trên điện thoại: danh sách bài ở trên, chi tiết ở dưới.
  - `omni-ui.css` mục 9: đệm cột của bảng số liệu (móc `omni-table`), thẻ nháp của bot ở chế độ tối (bám bộ lớp của
    `BotDrafts.vue` trong `extra/bot-drafts-crm`, không sửa tệp extra); các bước duyệt (`omni-step`, `omni-steps`: thanh
    hẹp dưới 480px thì bỏ vạch nối, đo bằng container query) và thước điểm (`omni-score`) của trang Bài đăng; luật co
    `#app-header` và cắt mục cuối của `Breadcrumbs` (UIUX-P-6).
  - Lớp `text-ink-amber-4` (không có trong frappe-ui, chữ thành màu mặc định) đổi thành `text-ink-amber-3`.
  - Ô chọn có dòng "rỗng" ở trang Marketing (Tất cả, Mọi nền tảng, Mọi chiến dịch, (chưa phân loại), —): `Select` của
    frappe-ui 0.1.261 bỏ lựa chọn giá trị rỗng, và chỉ đổi chuỗi thành `{ label, value }` khi lựa chọn đầu là chuỗi, nên
    trước đây không chọn lại được "Tất cả", ô Nền tảng hiện dòng trống. `utils/marketingSelect.js` (mới): dòng rỗng mang
    giá trị canh `__tat_ca__`, `v-model` đi qua `emptyChoiceModel`, dữ liệu của trang và tham số API vẫn là `''`. Dùng ở
    Lịch, Báo cáo, Bài viết, Chiến dịch (hộp Thêm bài), Kho tri thức, Thiết lập AI & kiểm duyệt (`docs/12` UIUX-O-1).
  - Không đụng đoạn nào của `extra/*`: patch không chứa các đoạn mà `extra/export-campaign`, `extra/kb-delete`,
    `extra/bot-drafts-crm`, `extra/demo-calendar` sửa.
- **Áp trên bench chỉ có chuỗi đánh số** (không có `extra/*`): `./apply.sh` áp đủ 0001–0009, `./apply.sh --revert` gỡ về sạch.
  Đã thử trên bản clone crm v1.73.0 ngày 07/12/2026; vitest trên cây đó: 18 tệp, 430 test qua. Trên cây có
  `extra/demo-calendar` là 431: test so thanh bên chạy thêm một lần cho mục "Lịch demo".
- **Áp trên máy đang chạy kiểu yhct** (`extra/*` áp tay, `apply.sh --check` từ chối vì tệp chưa commit): áp thẳng tại
  `apps/crm`, theo thứ tự:

  ```bash
  git apply --check <đường dẫn>/0004-ui-he-thiet-ke.patch && git apply <đường dẫn>/0004-ui-he-thiet-ke.patch
  git apply --check <đường dẫn>/0005-ui-khung.patch && git apply <đường dẫn>/0005-ui-khung.patch
  git apply --check <đường dẫn>/0006-ui-dashboard.patch && git apply <đường dẫn>/0006-ui-dashboard.patch
  git apply --check <đường dẫn>/0007-ui-nghiep-vu.patch && git apply <đường dẫn>/0007-ui-nghiep-vu.patch
  git apply --check <đường dẫn>/0008-ui-chi-tiet.patch && git apply <đường dẫn>/0008-ui-chi-tiet.patch
  git apply --check <đường dẫn>/0009-ui-omni.patch && git apply <đường dẫn>/0009-ui-omni.patch
  ```

  Sau đó chạy `build.sh`. Cách gỡ: `git apply -R` từ patch cuối về 0004 (0009, 0008, 0007, 0006, 0005, 0004), sau đó `build.sh`.
  - Đã thử trên bản sao trạng thái yhct 02/12, cộng `extra/export-campaign`, `extra/kb-delete`, `0003`.
  - Áp xong: trùng từng tệp với nhánh thiết kế. Gỡ xong: trùng từng tệp với trạng thái trước, kể cả thư mục font và ảnh.
- **Gỡ nhanh chỉ phần màu và hình khối:** xóa dòng `@import './omni-theme.css';` trong `src/index.css` rồi build.
- **Test:**
  - `tests/unit/omniTheme.test.js` kiểm:
    - mọi biến màu đang dùng còn trong frappe-ui;
    - mọi bộ chọn có tiền tố `:root`;
    - móc còn đủ ở từng tệp;
    - tương phản WCAG.
  - `tests/unit/omniNav.test.js` kiểm:
    - bảng trang con khớp `router.js`;
    - thanh bên di động có mọi mục của máy tính; Bình luận Facebook nằm trong điều kiện quản lý ở cả hai;
    - bảng thông báo trống bọc `__()`.
  - `omniTheme.test.js` kiểm thêm các lớp có sẵn mà Trang tổng quan bám vào (`shadow`, `cursor-pointer` trong
    `DashboardItem.vue`; `text-[24px]` của NumberChart; `vgl-item` của grid-layout-plus; nhãn `span.truncate` của Button).
  - Và các điểm bám của 0007: móc `omni-status` ở hai tệp danh sách; gốc và nhãn của `ListRowItem` (frappe-ui), lớp màu
    `!text-…` của `parseColor`, `currentColor` của `IndicatorIcon`; `hover:bg-surface-menu-bar` trong `ListRow`;
    `data-column`, `data-name` của thẻ kanban; bộ lớp thẻ Ghi chú chỉ có ở `Notes.vue`; lớp của `EmptyState.vue` (khối, biểu
    tượng, tiêu đề, ba lớp độ rộng "/12"); không khối giữa trang nào khác mang lớp "/12"; ảnh mà CSS gọi có trên đĩa.
  - Và của 0008: tập loại hoạt động CSS tô khớp đúng tập `case` trong `timelineIcon` của `Activities.vue`; lớp màu của biểu
    tượng (`text-ink-gray-8` thường, `text-ink-gray-4` đổi trường, `MissedCallIcon` `text-ink-red-4`, `DeclinedCallIcon`
    không lớp); danh sách loại có `h-8`; thứ tự con của thanh thao tác điện thoại; tương phản biểu tượng trên vòng tròn
    ≥ 3:1 ở cả hai chế độ; không `.lớp` trong `:not()`/`:has()`; tập trạng thái tô đỏ ở tab Cuộc gọi khớp tập trạng thái có
    biểu tượng riêng trong tab đó. `tests/unit/fieldPlaceholder.test.js` neo vào đúng hai dòng
    ghép chữ gợi ý trong `crm_fields_layout.py`: crm đổi cách ghép thì test đỏ.
  - Và của 0009: `tests/unit/marketingSelect.test.js` neo vào bộ lọc lựa chọn trong `Select.vue` của frappe-ui (đổi thì
    test đỏ để xem lại giá trị canh), kiểm 6 tệp Marketing không còn lựa chọn giá trị rỗng hay mảng trộn, và mọi ô có dòng
    rỗng gắn `v-model` qua `emptyChoiceModel` (10 ô). `omniTheme.test.js`: nhãn tab bình luận Facebook khác bản dịch tiếng
    Việt của tab Comments của crm. `omniTabs.test.js` neo vào `Tabs.vue` của frappe-ui (`TabsList` cuộn ngang, tab đang
    chọn mang `data-state="active"` của reka-ui) và kiểm bốn trang chi tiết gắn hàm. Nó cũng tính vị trí cuộn cho tab
    đang chọn kèm tab sau, ở khung rộng và hẹp, và kiểm con lăn: bước cuộn, kẹp ở hai đầu, không chặn ở đầu/cuối, cuộn
    ngang hay Ctrl. `marketingView.test.js`: mọi trạng
    thái bài trong `ITEM_THEME` có chỗ trong các bước duyệt; nhóm của thanh phân bổ khớp cột đếm của `list_campaigns`; trang
    Bài đăng còn đủ nút và thao tác. `omniTheme.test.js` (UIUX-P-6) kiểm ba thứ: `#app-header` của `AppHeader.vue`; luật co
    và luật cắt mục cuối; cấu trúc `Breadcrumbs.vue` mà luật bám (khối `text-ellipsis whitespace-nowrap`, mục a/button,
    tên là span không lớp). Nó cũng kiểm bốn trang dùng `Breadcrumbs` có biểu tượng mang lớp. `omniAssistant.test.js`
    (UIUX-P-5): ba bản dựng sát nhau một lời gọi; hẹn đóng, hủy hẹn, đóng ngay khi `pagehide`; lỗi; "Cuộc trò chuyện mới".
    Nó neo hai nguyên nhân (`router-view` theo `fullPath` trong `App.vue`, mỗi `TabsContent` của frappe-ui một
    `Activities`), và kiểm `AssistantTab.vue` gọi qua bộ giữ phiên.
  - Nâng crm hoặc frappe-ui mà đổi tên biến hay mất móc thì các test này báo đỏ.
- **Tạo lại:**
  - Trong worktree crm nhánh `uiux/thiet-ke-lai`, nền là `af1098a`. Nền đó là crm v1.73.0, cộng 0001, 0002, `extra/bot-drafts`,
    `extra/demo-calendar`, `extra/export-campaign`, `extra/kb-delete`, 0003.
  - Lệnh: `git diff --binary <commit đầu nhóm>^ <commit cuối nhóm> -- frontend/src frontend/tests > 000N-ui-<nhóm>.patch`.

## YouTube trên trang Marketing (ADR 0039)

`0010-youtube.patch`, áp sau `0001`–`0009`. Chỉ sửa 9 tệp của Marketing Hub (0002), không thêm tệp mới:
`composables/marketing.js`, `utils/marketingMedia.js`, `pages/marketing/MarketingPost.vue`, `MarketingCampaign.vue`,
`MarketingCalendar.vue`, `Settings/Marketing/SocialChannelsSettings.vue`, `MarketingAISettings.vue`,
`tests/unit/marketingMedia.test.js`, `tests/unit/marketingView.test.js`.

- Nền tảng YouTube, định dạng `yt_video`, `yt_short`; không có ô chọn kênh (một kênh, kết nối ở form `Omni YouTube
  Settings` trên Desk). Hộp nền tảng có chế độ hiển thị, thẻ, bốn ô tick (link theo dõi, báo người đăng ký, trẻ em, nội
  dung AI), số ký tự tiêu đề, liên kết Điều khoản dịch vụ YouTube.
- Thiết lập > Mạng xã hội: dòng YouTube (Channel ID, không có dòng mã truy cập), nút **Kết nối** / **Định Cấu Hình**
  mở `/app/omni-youtube-settings`, **Kiểm tra quyền** gọi `check_channel("youtube")`.
- Máy chủ cũ chưa có ADR 0039 thì chọn YouTube sẽ báo lỗi khi lưu (ô `platform` không có YouTube): cài mã máy chủ trước.
- Số test (`npx vitest run`, 09/12/2026): trên `apply.sh` 0001–0010 **21 tệp, 477 test**; trên bản yhct (ảnh chụp
  07/12 + 0003 + gói giao diện 0004–0009 + 0010, có `extra/*`) **21 tệp, 478 test**.
- Trang Bài đăng, Chiến dịch dùng bố cục mới của 0009: hộp YouTube nằm trong hộp **Thêm nền tảng** / **Sửa nền tảng**,
  dòng nền tảng ghi `Video · <tên kênh> · <chế độ hiển thị>`, khung xem trước lấy tên kênh YouTube. Ô **Kênh** giữ
  `label="Kênh" placeholder="Chọn kênh"` trên một dòng (test `marketingSelect.test.js` dò đúng chuỗi đó).
- Đồng bộ với hệ thiết kế 0004–0009 (09/12/2026): ô ghi chú YouTube trong hộp nền tảng dùng viền
  `border-outline-gray-modals` và biểu tượng `info` thay nền `bg-surface-gray-1` (ở chế độ tối `--surface-gray-1` trùng
  `--surface-modal` nên ô mất khung); liên kết Điều khoản dịch vụ YouTube mang màu liên kết `text-ink-blue-3` như các
  liên kết khác; nhãn "Không công khai (ai có link mới xem)" ngắn lại để vừa ô chọn ở 390 px. Test giữ các điều này:
  `marketingView.test.js`, nhóm "phần YouTube (0010) theo hệ thiết kế" (4 test).
- Không đụng hunk của `extra/*`: trên máy đã áp tay `extra/*` (yhct) thì `git apply 0010-youtube.patch` vẫn áp được.
- Tạo lại 0010: crm sạch ở 3942bf6, `apply.sh` 0001–0009, `git add -A` (mốc), sửa, rồi
  `git diff -- frontend/src frontend/tests > .../0010-youtube.patch`.

## Kiểm sau khi build (làm bằng mắt, chưa ai làm trên site thật)

1. Mở một Lead có tin Zalo: thấy tab **Zalo** cuối dãy tab; hội thoại hiện bong bóng, khách bên trái.
2. Site đang sandbox: gửi thử một tin, bong bóng hiện bên phải với nhãn "Thử nghiệm (sandbox), chưa gửi tới khách".
3. Lead chỉ có email: khung soạn bị khóa kèm lý do.
4. Tích `zalo_tab_disabled`, tải lại: tab biến mất.
5. Bấm **Mở chat Zalo OA**: cửa sổ nhỏ mở trang oa.zalo.me/chat; khi thiếu uid/oaid: hướng dẫn tìm tay + **Sao chép** chép được mã Zalo; mở cửa sổ đúng hội thoại của khách (kiểm địa chỉ có `uid=` và `oaid=`).
6. (V3-05) Tin khách gửi ảnh/GIF/sticker từ CDN Zalo (host *.zdn.vn...) hiện thành ảnh thu nhỏ trong bong bóng, bấm mở ảnh gốc tab mới; tệp hiện tên tệp; host lạ hoặc ảnh lỗi tải chỉ hiện liên kết có nhãn. Làm bằng mắt, chưa ai làm.
7. (V3-09) Khách đã liên kết Zalo, đang trong 48 giờ: bấm 📎, chọn ảnh JPG/PNG/GIF hoặc tệp PDF/DOC/DOCX/CSV, gõ chú thích (không bắt buộc), Gửi qua Zalo. Bong bóng bên phải hiện ảnh thu nhỏ hoặc tên tệp; tệp xuất hiện trong tab Đính kèm của Lead. Tệp sai loại hoặc quá 5 MB bị từ chối ngay khi chọn. Công tắc `zalo_media_send_enabled` tắt: nút 📎 chỉ hiện với tài khoản Zalo thử nghiệm.
8. (ADR 0023) Mở một Lead có tin Messenger: thấy tab **Messenger** sau tab Zalo (cả trang Deal của Lead đó); khách bên trái, ảnh khách gửi hiện thu nhỏ, video/âm thanh phát được trong bong bóng, tệp khác là liên kết tải; tệp Meta không cho tải hiện "📎 tên (ghi chú)".
9. (ADR 0023) Trả lời bằng chữ trong 24 giờ: bong bóng bên phải; ngoài 24 giờ hoặc Lead không có Messenger: khung soạn khóa kèm lý do. Tích `messenger_media_send_enabled`: nút 📎 hiện; chọn ảnh/video/tệp (sai loại hoặc quá 25 MB bị từ chối ngay), gõ lời nhắn (không bắt buộc), Gửi qua Messenger: tệp xuất hiện ở tab Đính kèm của Lead, bong bóng hiện lời nhắn rồi tệp. Bấm **Mở hộp thư Meta**: tab mới mở hộp thư Meta Business Suite của Page.
10. (ADR 0023) Tích `messenger_tab_disabled`, tải lại: tab Messenger biến mất, tab Zalo không đổi.
11. (ADR 0026) Tạo vài mẫu ở Desk `/app/omni-chat-template` (một mẫu cố ý sai biến). Mở Lead có Messenger còn trong 24 giờ, bấm **Mẫu tin**: danh sách đúng thứ tự máy chủ, ghi chú chữ mờ, mẫu sai hiện "Mẫu lỗi: …" và không bấm được. Ô soạn trống, chọn một mẫu: chữ đã điền tên khách và tên người dùng, con trỏ ở cuối ô, tin CHƯA được gửi. Gõ chữ khác rồi chọn mẫu: hiện hộp hỏi; Hủy giữ nguyên chữ, OK thay bằng mẫu. Hơn 5 mẫu: ô tìm lọc được khi gõ không dấu (vd. "chao hoi"). Không có mẫu nào áp dụng: thấy "Chưa có mẫu tin nhắn" và liên kết mở Desk ở tab mới. Ngoài 24 giờ (khung soạn khóa): không có nút **Mẫu tin**.
12. (ADR 0027) Lead có Messenger còn trong 24 giờ: gõ một câu, đặt con trỏ giữa câu, bấm 😊 và chọn một emoji: emoji chèn đúng chỗ, con trỏ đứng ngay sau emoji, ô soạn vẫn có con trỏ (gõ tiếp được), tin CHƯA được gửi. Bôi đen một từ rồi chọn emoji: từ đó bị thay. Ngoài 24 giờ: không có nút 😊 và **Sticker**.
13. (ADR 0027) Bấm **Sticker** rồi 👍: bong bóng bên phải hiện 👍 (ảnh sticker hoặc 👍 lớn), khách nhận sticker thích trên Messenger. Mở lại, chọn một bộ: lưới sticker hiện, **← Các bộ sticker** quay lại; bấm một sticker: gửi ngay, bảng đóng, bong bóng hiện ảnh sticker; chữ đang gõ dở trong ô soạn vẫn còn. Gõ "meo" vào ô tìm: hiện kết quả; gõ 1 ký tự: nhắc nhập ít nhất 2 ký tự. Site sandbox hoặc kênh thiếu App Secret: bảng hiện lỗi của máy chủ, nút 👍 vẫn dùng được. Khách gửi sticker: bong bóng trái hiện sticker nhỏ (hoặc "[Sticker]" nếu không tải về được).
14. (ADR 0027) Rê chuột lên một tin của khách (điện thoại: nút ⋯ luôn hiện), bấm ⋯ rồi ❤: chip ❤ (rê chuột thấy "Bạn / nhân viên") hiện dưới bong bóng, khách thấy cảm xúc trên Messenger; bấm ⋯ rồi ❤ lần nữa hoặc **Bỏ**: chip mất. Khách thả cảm xúc trên Messenger: chip "Khách" hiện sau khi tab tải lại. Trên một tin, bấm ⋯ rồi **Trả lời**: thanh "Đang trả lời ..." hiện trên ô soạn; chọn mẫu tin hoặc emoji: thanh vẫn còn; gửi chữ (hoặc tệp, sticker): thanh mất, bong bóng mới có dòng "↪ người gửi: chữ", bấm dòng đó thì khung cuộn tới tin gốc và tin gốc được làm nổi; trên Messenger khách thấy tin trả lời có trích dẫn. ✕ trên thanh: bỏ trả lời. Đang đọc tin cũ, thả cảm xúc: khung KHÔNG nhảy xuống cuối.
15. (ADR 0027) Đăng nhập bằng một sale: ⋯ trên tin do chính sale đó gửi từ CRM có **Ẩn trong CRM** (tin của khách hoặc của người khác thì không có); bấm, đọc hộp hỏi, OK: tin biến mất khỏi tab (khách vẫn thấy tin trên Messenger); Hủy: không đổi. Đăng nhập bằng quản lý (Sales Manager): tin đó vẫn hiện nhưng mờ, nhãn "Đã ẩn trong CRM", ⋯ có **Bỏ ẩn**; bấm: tin trở lại bình thường và sale thấy lại. Quản lý có **Ẩn trong CRM** trên mọi tin. Với sale, tin trả lời một tin đã ẩn hiện "↪ Tin gốc không còn hiển thị".
16. (ADR 0027 đợt 2) Máy chủ có ffmpeg, tích `messenger_media_send_enabled`, mở CRM bằng HTTPS, Lead có Messenger còn trong 24 giờ: nút 🎤 hiện. Bấm, cho phép micro: thanh đỏ chạy mm:ss; nói vài câu, **Dừng**: nghe lại được; **Gửi ghi âm**: thấy "Đang đổi sang MP3 và gửi…", rồi bong bóng bên phải có trình phát âm thanh phát được; khách nhận tin thoại phát được trên Messenger (điện thoại và web); tab Đính kèm của Lead có `ghi-am-….mp3`, KHÔNG còn bản `.webm`/`.ogg`/`.m4a` gốc. Thử trên Chrome và Safari (Safari ghi `.m4a`). **Hủy** khi đang ghi hoặc sau khi dừng: không gửi gì, biểu tượng micro của trình duyệt tắt. Chặn micro trong trình duyệt rồi bấm 🎤: báo lỗi tiếng Việt, không gửi gì. Ghi đủ 5 phút: tự dừng. Đang trả lời một tin rồi gửi ghi âm: bong bóng mới có dòng "↪ …". Máy chủ chưa có ffmpeg: 🎤 bị khóa, rê chuột thấy lý do; tắt `messenger_media_send_enabled`: không có 🎤.
17. (ADR 0027 đợt 2) Có hai khách Messenger thử nghiệm (Lead A, Lead B, B còn trong 24 giờ). Ở Lead A, ⋯ trên một tin sale đã gửi (chữ, ảnh hoặc ghi âm) có **Chuyển tiếp**; ⋯ trên tin của khách KHÔNG có. Bấm: hộp thoại liệt kê khách khác, gõ một phần tên B thì lọc; khách ngoài 24 giờ hiện lý do và không bấm được. Chọn B, đọc hộp hỏi, OK: "Đã chuyển tiếp", hộp thoại đóng; khách B nhận tin trên Messenger như tin mới từ Page; mở Lead B: bong bóng bên phải có nhãn "Đã chuyển tiếp" (tệp nằm trong tab Đính kèm của Lead B). Hủy ở hộp hỏi: không gửi gì.
18. (Realtime, 2026-11-13) Mở cùng một Lead ở hai tab trình duyệt (tốt hơn: thêm một người dùng KHÔNG phải người phụ trách hay người được giao), cả hai đang ở tab **Messenger**: khách nhắn tin mới trên Messenger thì bong bóng hiện trong vài giây ở cả hai tab, KHÔNG cần F5. Lặp lại với một Lead CHƯA có người phụ trách, và trên trang Deal của Lead đó. Khách nhắn Zalo: tab **Zalo** cập nhật trong vài giây (trang Lead và trang Deal). Email mới tới Lead / Deal: khung hoạt động / tab Email cập nhật không cần F5. Đóng tab Messenger, mở tab Email: email mới vẫn hiện ngay (trang không rời phòng Lead). Tắt mạng vài giây rồi bật lại (socket kết nối lại): tin mới vẫn hiện ngay. Trên site thử, dừng realtime (`node-socketio`): tab Messenger vẫn tự tải lại sau tối đa 30 giây khi tab trình duyệt đang hiện.
