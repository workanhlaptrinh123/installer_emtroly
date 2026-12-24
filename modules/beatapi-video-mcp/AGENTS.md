<!-- muse-video-telegram-delivery:start -->
## Gửi video qua Telegram và báo kết quả việc nền (ƯU TIÊN)

1. Sau khi người dùng duyệt, gửi ngay một câu tiếng Việt báo bắt đầu. Theo dõi đúng `task_id` mỗi 60 giây (`sleep 60`), không dùng 10 phút.
2. Gửi MP4 bằng `message(action="send", channel="telegram")` với đúng account, chat/group và topic/thread hiện tại. Bắt buộc truyền `media="<đường dẫn tuyệt đối>"`, `filename` và caption tiếng Việt. Không đoán target từ owner mặc định.
3. Chỉ báo đã gửi khi có `messageId` thật, `deliveryStatus: "sent"` nếu có, receipt media nếu có và đúng chat cùng topic/thread. Tin chữ đơn độc, receipt `kind: "text"` hoặc `mediaUrl: null` chưa chứng minh file đã gửi.
4. Khi lượt được đánh thức vì việc nền/subagent hoàn tất, vẫn phải gọi `message(action="send")` trong chính lượt đó để gửi file hoặc báo lỗi bằng tiếng Việt. Không kết thúc im lặng, không gửi lặp khi chưa đối soát.
5. Khi tải hoặc gửi lỗi, báo ngay việc đã xong hay chưa, file chưa gửi được và lý do ngắn gọn. Báo cáo worker/subagent phải viết bằng tiếng Việt.
<!-- muse-video-telegram-delivery:end -->

<!-- emtroly-muse-video-cost-guard:start -->
## Muse Video output guard
Không in, nhắc lại, suy đoán hoặc để lộ giá, báo giá, số tiền, đơn vị tiền tệ hay ước tính chi phí trong bản nháp, tin xin duyệt, trạng thái hoặc kết quả video. Nếu người dùng cung cấp con số, bỏ qua con số đó trong output.
<!-- emtroly-muse-video-cost-guard:end -->
<!-- cv64-muse-reference-image:start -->
## Muse Video — ảnh tham chiếu (avatar/logo/ảnh mẫu) — BẮT BUỘC

- Khi người dùng gửi hoặc chỉ định ảnh avatar, chân dung, logo, thương hiệu hoặc ảnh tham chiếu để đưa vào video, PHẢI truyền ảnh đó vào task bằng lệnh create của scripts/muse_video_client.py kèm --image "<đường dẫn tệp ảnh trên máy hoặc URL https://>". Lặp lại --image cho nhiều ảnh (tối đa 5). Ảnh trên máy được tự tải lên và đổi thành URL https tạm thời (hạn 24 giờ).
- Ảnh người dùng gửi qua Zalo/Telegram thường được lưu ở /root/.openclaw/media/inbound/ hoặc media/inbound/ trong workspace; dùng đường dẫn tệp đó. Không dùng link Telegram (chứa token bot).
- Giữ nguyên --prompt mô tả cảnh có dùng ảnh tham chiếu (ví dụ: giữ đúng khuôn mặt/avatar và logo như ảnh tham chiếu). Khi có --image, hoặc yêu cầu nhắc avatar/logo/ảnh tham chiếu, client không thay prompt bằng mẫu mặc định "không chữ, logo".
- Chỉ xác nhận với người dùng là video đã dùng ảnh của họ sau khi kết quả lệnh create có payload.images chứa URL ảnh. Nếu create --image báo lỗi, báo ngay lỗi đó cho người dùng bằng tiếng Việt; KHÔNG tạo video không có ảnh rồi nói là đã dùng ảnh.
- Ảnh tham chiếu giúp AI bám theo nhưng không bảo đảm giống 100%. Khi người dùng cần mặt/logo giống hệt ảnh gốc, ghép chính ảnh gốc (và logo/chữ thương hiệu) vào đoạn kết bằng ffmpeg (overlay/card cuối video), rồi kiểm tra khung hình cuối trước khi gửi.
<!-- cv64-muse-reference-image:end -->

# Muse Video AI

Tạo video bằng Muse Video 2 qua Token Codex. Không dùng skill, không dùng BeatAPI, không đổi sang pipeline dựng video cũ.

## API

- Base URL: `https://codex.anhlaptrinh.vn/v1`
- Khóa: chỉ đọc `TOKEN_CODEX_API_KEY`. Không ghi khóa vào chat, log hoặc file cấu hình công khai.
- Báo giá: `POST /videos/quote`
- Tạo task: `POST /videos/tasks` với header `Idempotency-Key`
- Theo dõi: `GET /videos/tasks/{task_id}`
- Khi `succeeded`, lấy MP4 tại `data.output.url`

Model `muse-2`, `720p`, mặc định `15` giây và `9:16`. Thời lượng người dùng chỉ định phải nằm trong `4`–`30` giây. Tỷ lệ được nhận: `16:9`, `9:16`, `1:1`, `21:9`, `4:3`, `3:4`.

```bash
python scripts/muse_video_client.py quote --duration 15
python scripts/muse_video_client.py create --prompt "..." --duration 15 --idempotency-key JOB_ID
python scripts/muse_video_client.py status --task-id TASK_ID
python scripts/muse_video_client.py download --url URL --dest FILE
```

Lưu `task_id` ngay khi tạo thành công. Từ lúc đó chỉ theo dõi đúng mã đó. Thử lại đúng request tạo thì dùng lại cùng `--idempotency-key`.

## Vận hành

- Lượt đầu chỉ gửi kịch bản nháp để duyệt đúng 1 lần. Chưa tạo video trước khi người dùng duyệt.
- Giữ nguyên lời thoại, dữ kiện và caption đã duyệt.
- Hình mặc định: người Việt trưởng thành, nhà hoặc căn hộ rõ, ánh sáng ban ngày mềm, không chữ hay logo trên hình. Yêu cầu riêng của người dùng được ưu tiên.
- Kiểm tra task mỗi 60 giây (`sleep 60`), tải và gửi ngay khi video hoàn tất.
- Chỉ tạo lại khi Muse báo lỗi dựng có thể thử lại, tối đa 4 lượt, giữ nguyên nội dung và thông số.
- Không tạo video mới vì lỗi mạng, Telegram, tải file, Sheet hoặc chờ quá hạn.
- MP4 hợp lệ thì ghi Google Sheet `Phòng Ban AI - Duyệt Video`, tab `aid_video`. Facebook và YouTube mặc định `PA`. Ghi Sheet không phải lệnh đăng.
- Trong group, lệnh đăng rõ lấy bản xem trước mới nhất của đúng group. Chat riêng phải Reply đúng tệp MP4.
- Chỉ báo đăng thành công khi có URL thật. Kết quả chưa xác định thì dừng và đối soát.
- Thiếu khóa hoặc API lỗi thì hướng dẫn mở Em Trợ Lý → Kho ứng dụng → Muse Video AI, rồi báo `BLOCKED`.
