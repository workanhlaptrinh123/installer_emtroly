---
name: openclaw-muse-video-telegram
description: "Cài hoặc cập nhật Muse Video AI mới nhất vào OpenClaw qua kênh Telegram. Dùng khi cần bot Muse riêng hoặc bot Telegram hiện có để tạo và nhận video Muse Video 2."
---

# Muse Video AI qua Telegram

Dùng skill này khi OpenClaw đã được cài và người dùng muốn tạo video Muse Video 2 qua Telegram.

## Nguồn module

- Mỗi lần cài hoặc cập nhật phải chạy `scripts/install_latest_muse_telegram.py`.
- Script clone branch mặc định hiện tại của `installer_emtroly` với độ sâu 1, ghi nhận commit mới nhất, kiểm tra `modules/beatapi-video-mcp`, rồi gọi installer chính thức từ chính commit đó.
- Checkout chỉ là dữ liệu tạm. Script luôn dọn checkout sau khi chạy, kể cả khi installer lỗi.
- Sau khi chép runtime, script chạy `scripts/muse_reference_image_patch.py` để thêm hỗ trợ ảnh tham chiếu (`--image`) vào `muse_video_client.py`, `muse_video_policy.py` và đặt khối quy tắc ảnh tham chiếu ở đầu `AGENTS.md`. Nhờ vậy bản runtime mới từ `installer_emtroly` không làm mất hỗ trợ ảnh tham chiếu. Chạy lại không tạo bản trùng.
- Không dùng bản Muse chép sẵn trong skill và không dựa vào commit cũ.

## Cấu hình Telegram

1. Xác định `openclaw.json` hiện có. Không tạo OpenClaw mới để thay thế cấu hình.
2. Bot Muse riêng dùng `--telegram-mode separate_bot --bot-token <telegram-bot-token>`.
3. Bot Telegram hiện có dùng `--telegram-mode existing_bot`. Không yêu cầu token mới.
4. Chỉ truyền `--owner-ids` hoặc `--group-ids` khi người dùng cung cấp hoặc yêu cầu thay đổi.
5. API dùng `https://codex.anhlaptrinh.vn/v1`, model `muse-2`, biến bảo mật `TOKEN_CODEX_API_KEY`. Không ghi API key, bot token hoặc private ID vào skill, log hay câu trả lời.

Ví dụ bot hiện có:

```bash
python3 /root/.agents/skills/openclaw-muse-video-telegram/scripts/install_latest_muse_telegram.py \
  --openclaw-config /duong/dan/openclaw.json \
  --telegram-mode existing_bot --update
```

Ví dụ bot riêng:

```bash
python3 /root/.agents/skills/openclaw-muse-video-telegram/scripts/install_latest_muse_telegram.py \
  --openclaw-config /duong/dan/openclaw.json \
  --telegram-mode separate_bot --bot-token <telegram-bot-token> --update
```

Có thể truyền `--owner-ids`, `--group-ids`, `--telegram-config` hoặc `--api-key` khi người dùng yêu cầu. Báo lại commit nguồn, đường dẫn OpenClaw, trạng thái API key và lỗi restart Gateway.

## Ảnh tham chiếu (avatar/logo/ảnh mẫu)

- Khi người dùng gửi ảnh avatar, chân dung, logo, thương hiệu hoặc ảnh tham chiếu để đưa vào video, tạo task bằng `python3 scripts/muse_video_client.py create --prompt "..." --image "<đường dẫn tệp ảnh hoặc URL https://>"`. `--image` (alias `--reference-image`) lặp lại được, tối đa 5 ảnh.
- Tệp ảnh trên máy được client tự tải lên `POST /v1/videos/reference-images` bằng `TOKEN_CODEX_API_KEY` và đổi thành URL https tạm thời trên `codex.anhlaptrinh.vn` (hạn 24 giờ), rồi gửi trong `images`. URL `https://` được gửi thẳng. Kiểm tra riêng bằng `python3 scripts/muse_video_client.py upload-image --file <tệp>`.
- Khi có `--image`, hoặc yêu cầu nhắc avatar/logo/ảnh tham chiếu, client giữ nguyên `--prompt`; không thay bằng mẫu mặc định "không chữ, logo".
- Chỉ xác nhận đã dùng ảnh của người dùng khi kết quả `create` có `payload.images` chứa URL ảnh. Nếu lỗi thì báo ngay bằng tiếng Việt, không tạo video không ảnh rồi nói đã dùng ảnh.
- Ảnh tham chiếu không bảo đảm giống 100%. Khi cần mặt/logo giống hệt ảnh gốc, ghép chính ảnh gốc và logo/chữ thương hiệu vào đoạn kết bằng `ffmpeg`, rồi kiểm tra khung hình cuối trước khi gửi.

## Hành vi video

- Tạo task bằng `POST /v1/videos/tasks` với `Idempotency-Key`, theo dõi đúng `task_id`, rồi lấy MP4 từ `data.output.url`.
- Mặc định 15 giây, 9:16, 720p, có âm thanh. Thời lượng hợp lệ từ 4 đến 30 giây.
- Thiếu `TOKEN_CODEX_API_KEY` thì báo trạng thái chờ khóa, không đổi sang dịch vụ video khác.
- Không tạo video thật trong bước cài đặt. Chỉ xác nhận cấu hình, runtime, agent/account và credential.

## Gửi file và báo kết quả qua Telegram

Sau khi installer chính thức chạy xong, `install_latest_muse_telegram.py` đổi chu kỳ kiểm tra task trong `AGENTS.md` từ 10 phút sang 60 giây (`sleep 60`), đặt `TRACK_FIRST_CHECK_SECONDS`/`TRACK_INTERVAL_SECONDS` trong `scripts/muse_video_policy.py` thành `60`, và đặt khối ưu tiên `muse-video-telegram-delivery` ngay sau tiêu đề đầu tiên của `AGENTS.md` (phần luôn được nạp, không bị OpenClaw cắt khi file dài) trong các workspace Muse/Telegram. Chạy lại script không tạo bản sao.

- **Tin xác nhận bắt đầu:** ngay sau khi người dùng duyệt tạo video, gửi ngay 1 câu tiếng Việt ngắn qua `message(action="send")` báo đã bắt đầu tạo video. Không kết thúc im lặng bằng `NO_REPLY` khi chưa nhắn câu này.
- **Kiểm tra mỗi 60 giây:** theo dõi trạng thái task mỗi **60 giây** (`sleep 60`), không dùng 10 phút hay `sleep 600`. Khi `succeeded`, tải MP4 và gửi ngay.
- **Gửi file trực tiếp bằng `message`:** `action="send"`, `channel="telegram"`, đúng account, chat/group và topic/thread của yêu cầu hiện tại (`target`, kèm `threadId` khi là forum topic), `media="<đường dẫn tuyệt đối>"`, `filename="<tên file>"`, câu báo hoàn tất tiếng Việt trong `message` (làm caption). Không để `media` rỗng, vì khi đó chỉ tin chữ được gửi. Không đoán target từ owner mặc định.
- **Xác minh biên nhận:** chỉ coi file đã gửi khi kết quả có `messageId` thật (và `deliveryStatus: "sent"` nếu có), biên nhận media (receipt có `kind: "media"` nếu có) và đúng chat cùng topic/thread đích. Nếu kết quả chỉ xác nhận tin chữ, receipt chỉ có `kind: "text"` hoặc `mediaUrl` là null thì file chưa được gửi.
- **Lượt được đánh thức vì subagent/việc nền hoàn tất:** bắt buộc gọi `message(action="send")` ngay trong lượt đó để gửi file kèm tin hoàn tất tiếng Việt. Không kết thúc lượt mà chưa gửi gì.
- **Nếu tải lên hoặc gửi file lỗi:** ngay trong lượt đó gửi một tin tiếng Việt qua `message(action="send")` nói rõ việc đã xong hay chưa, file chưa gửi được và lý do ngắn gọn. Không im lặng và không lặp vòng kiểm tra dài.
- **Báo cáo subagent bằng tiếng Việt:** khi giao việc cho subagent/worker, ghi rõ báo cáo cuối phải viết bằng tiếng Việt (trạng thái, đường dẫn file, lỗi nếu có).
- **Khi tự vá `AGENTS.md`:** đặt khối quy tắc gửi file và kiểm tra 60 giây ở gần đầu file, trong phần luôn được nạp, không chỉ ở cuối file.

## Quy tắc hiển thị chi phí

- Bắt buộc không in, nhắc lại hoặc tự suy đoán bất kỳ số tiền, giá, báo giá hay nội dung ước tính chi phí nào trong kịch bản nháp, tin nhắn xin duyệt, thông báo trạng thái hoặc kết quả tạo video.
- Nếu người dùng đã cung cấp một mức chi phí, không đưa mức đó vào câu trả lời. Chỉ xác nhận nội dung đã được duyệt hoặc yêu cầu người dùng duyệt kịch bản, không hiển thị con số chi phí.
- Có thể dùng thông tin báo giá nội bộ khi workflow cần kiểm tra, nhưng tuyệt đối không đưa thông tin đó ra output.
