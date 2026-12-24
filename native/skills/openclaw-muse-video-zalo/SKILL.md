---
name: openclaw-muse-video-zalo
description: "Cài hoặc cập nhật Muse Video AI mới nhất vào OpenClaw qua Zalo Personal (zalouser). Dùng khi cần tạo, theo dõi và gửi MP4 Muse Video 2 trong cuộc trò chuyện Zalo mà không tạo bot Telegram riêng."
---

# Muse Video AI qua Zalo Personal

Dùng skill này khi OpenClaw đã có kênh `zalouser` và người dùng muốn tạo video Muse Video 2 rồi nhận MP4 qua Zalo.

## Nguồn module

- Mỗi lần cài hoặc cập nhật phải chạy `scripts/install_latest_muse_zalo.py`.
- Script clone branch mặc định hiện tại của `https://github.com/workanhlaptrinh123/installer_emtroly` với độ sâu 1, lấy commit mới nhất, kiểm tra `modules/beatapi-video-mcp` và chép runtime Muse từ đúng commit đó.
- Checkout chỉ là dữ liệu tạm và luôn được dọn sau khi hoàn tất hoặc gặp lỗi.
- Sau khi chép runtime, script chạy `scripts/muse_reference_image_patch.py` để thêm hỗ trợ ảnh tham chiếu (`--image`) vào `muse_video_client.py`, `muse_video_policy.py` và đặt khối quy tắc ảnh tham chiếu ở đầu `AGENTS.md`. Nhờ vậy bản runtime mới từ `installer_emtroly` không làm mất hỗ trợ ảnh tham chiếu. Chạy lại không tạo bản trùng.
- Không dùng bản Muse cũ chép sẵn, không chép từ `/tmp/installer_emtroly`, không tạo bot Telegram và không sao chép credential Zalo.

## Cài vào OpenClaw hiện có

1. Truyền đường dẫn `openclaw.json` hiện có bằng `--openclaw-config`. Không tạo OpenClaw mới.
2. Script giữ nguyên chính sách DM/group và credential Zalo hiện tại. Nếu chưa có, script tạo tối thiểu kênh `zalouser`, account `default` và binding vào agent `main`.
3. Runtime `muse_video_client.py`, `muse_video_policy.py` và hướng dẫn module được chép vào workspace OpenClaw. Script đổi chu kỳ kiểm tra task trong AGENTS từ 10 phút sang 60 giây (`sleep 60`), đặt `TRACK_FIRST_CHECK_SECONDS`/`TRACK_INTERVAL_SECONDS` trong `muse_video_policy.py` thành `60`, thêm khối Zalo ở cuối AGENTS và đặt khối ưu tiên `muse-video-zalo-delivery` (gửi file trực tiếp bằng `message`, xác minh receipt, tin xác nhận bắt đầu, kiểm tra mỗi 60 giây, báo kết quả việc nền, báo cáo subagent bằng tiếng Việt) ngay sau tiêu đề đầu tiên của `AGENTS.md`, tức phần luôn được nạp, để OpenClaw không cắt mất khi file dài. Nếu workspace đã có khối vá tay `cv62-zalo-video-delivery`, script thay khối đó bằng khối mới để không bị trùng. Chạy lại script không tạo bản sao.
4. API dùng `https://codex.anhlaptrinh.vn/v1`, model `muse-2`, biến bảo mật `TOKEN_CODEX_API_KEY`. Nếu truyền `--api-key`, script lưu khóa vào `.env` quyền riêng tư. Không ghi khóa vào log hoặc câu trả lời.
5. Mặc định script reload Gateway sau khi cập nhật. Dùng `--no-restart` khi cần tự restart qua process manager của member.

Ví dụ:

```bash
python3 /root/.agents/skills/openclaw-muse-video-zalo/scripts/install_latest_muse_zalo.py \
  --openclaw-config /duong/dan/openclaw.json
```

Chỉ kiểm tra commit và module, không sửa cấu hình:

```bash
python3 /root/.agents/skills/openclaw-muse-video-zalo/scripts/install_latest_muse_zalo.py --dry-run
```

Báo lại commit nguồn, đường dẫn OpenClaw, trạng thái `TOKEN_CODEX_API_KEY`, binding Zalo và kết quả reload Gateway. Không QR-login, không pairing tự động và không gửi tin nhắn thật trong bước cài đặt.

## Ảnh tham chiếu (avatar/logo/ảnh mẫu)

- Khi người dùng gửi ảnh avatar, chân dung, logo, thương hiệu hoặc ảnh tham chiếu để đưa vào video, tạo task bằng `python3 scripts/muse_video_client.py create --prompt "..." --image "<đường dẫn tệp ảnh hoặc URL https://>"`. `--image` (alias `--reference-image`) lặp lại được, tối đa 5 ảnh.
- Tệp ảnh trên máy được client tự tải lên `POST /v1/videos/reference-images` bằng `TOKEN_CODEX_API_KEY` và đổi thành URL https tạm thời trên `codex.anhlaptrinh.vn` (hạn 24 giờ), rồi gửi trong `images`. URL `https://` được gửi thẳng. Kiểm tra riêng bằng `python3 scripts/muse_video_client.py upload-image --file <tệp>`.
- Khi có `--image`, hoặc yêu cầu nhắc avatar/logo/ảnh tham chiếu, client giữ nguyên `--prompt`; không thay bằng mẫu mặc định "không chữ, logo".
- Chỉ xác nhận đã dùng ảnh của người dùng khi kết quả `create` có `payload.images` chứa URL ảnh. Nếu lỗi thì báo ngay bằng tiếng Việt, không tạo video không ảnh rồi nói đã dùng ảnh.
- Ảnh tham chiếu không bảo đảm giống 100%. Khi cần mặt/logo giống hệt ảnh gốc, ghép chính ảnh gốc và logo/chữ thương hiệu vào đoạn kết bằng `ffmpeg`, rồi kiểm tra khung hình cuối trước khi gửi.

## Luồng tạo video qua Zalo

- Lượt đầu gửi kịch bản nháp để duyệt. Chỉ tạo sau khi người dùng duyệt.
- Tạo task bằng `POST /v1/videos/tasks` với `Idempotency-Key`, lưu `task_id`, theo dõi đúng task đó, rồi tải MP4 từ `data.output.url`.
- Mặc định 15 giây, 9:16, 720p, có âm thanh. Thời lượng hợp lệ từ 4 đến 30 giây.
- Gửi MP4 theo mục "Gửi file và báo kết quả qua Zalo" bên dưới. Nếu kết quả không chắc chắn thì dừng để đối soát, không tự gửi lặp.
- Lỗi mạng, Zalo, tải file, Sheet hoặc timeout không tạo task Muse mới. Chỉ thử lại tối đa 4 lượt khi Muse báo lỗi dựng có thể thử lại.
- Thiếu API key thì báo `BLOCKED`, hướng dẫn cấu hình khóa và không đổi sang dịch vụ video khác.

## Gửi file và báo kết quả qua Zalo

Các quy tắc này đã được kiểm chứng trên bot Zalo Personal ngày 23/12/2026 và được script ghi vào phần đầu `AGENTS.md` khi cài hoặc cập nhật.

- **Tin xác nhận bắt đầu:** ngay sau khi người dùng duyệt tạo video, gửi ngay 1 câu tiếng Việt ngắn qua `message(action="send")` báo đã bắt đầu tạo video. Không kết thúc im lặng bằng `NO_REPLY` khi chưa nhắn câu này.
- **Kiểm tra mỗi 60 giây:** theo dõi trạng thái task mỗi **60 giây** (`sleep 60`), không dùng 10 phút hay `sleep 600`. Khi `succeeded`, tải MP4 và gửi ngay.
- **Gửi file trực tiếp bằng `message`:** `action="send"`, `channel="zalouser"`, `target="user:<id>"` (chat riêng) hoặc `target="group:<id>"` (group), `media="<đường dẫn tuyệt đối>"`, `filename="<tên file>"`, câu báo hoàn tất tiếng Việt trong `message`. Không để `media` rỗng, vì khi đó chỉ tin chữ được gửi. Không chạy `send_buffer_attachment.py` hay helper gửi file qua `exec`, vì helper không đọc được token Gateway dạng tham chiếu bảo mật (`gateway auth token is not available as a plain string`).
- **Xác minh biên nhận:** chỉ coi file đã gửi khi kết quả có `deliveryStatus: "sent"`, `messageId` thật, receipt có `kind: "media"` và `receipt.threadId` đúng đích. Nếu receipt chỉ có `kind: "text"` hoặc `mediaUrl` là null thì file chưa được gửi.
- **Lượt được đánh thức vì subagent/việc nền hoàn tất:** chữ trả lời cuối của lượt này không tự gửi tới Zalo. Bắt buộc gọi `message(action="send")` ngay trong lượt đó để gửi file kèm tin hoàn tất tiếng Việt.
- **Nếu gửi file lỗi:** ngay trong lượt đó gửi một tin tiếng Việt qua `message(action="send")` nói rõ việc đã xong hay chưa, file chưa gửi được và lý do ngắn gọn. Không im lặng và không lặp vòng kiểm tra dài.
- **Báo cáo subagent bằng tiếng Việt:** khi giao việc cho subagent/worker, ghi rõ báo cáo cuối phải viết bằng tiếng Việt (trạng thái, đường dẫn file, lỗi nếu có).
- **Khi tự vá `AGENTS.md`:** đặt khối quy tắc gửi file và kiểm tra 60 giây ở gần đầu file, trong phần luôn được nạp, không chỉ ở cuối file.

## Quy tắc hiển thị chi phí

- Bắt buộc không in, nhắc lại hoặc tự suy đoán bất kỳ số tiền, giá, báo giá hay nội dung ước tính chi phí nào trong kịch bản nháp, tin nhắn xin duyệt, thông báo trạng thái hoặc kết quả tạo video.
- Nếu người dùng đã cung cấp một mức chi phí, không đưa mức đó vào câu trả lời. Chỉ xác nhận nội dung đã được duyệt hoặc yêu cầu người dùng duyệt kịch bản, không hiển thị con số chi phí.
- Có thể dùng thông tin báo giá nội bộ khi workflow cần kiểm tra, nhưng tuyệt đối không đưa thông tin đó ra output.
