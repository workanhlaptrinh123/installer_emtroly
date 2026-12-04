---
name: mc-video
description: Tạo video dọc 1080×1920 Full HD có người dẫn AI (MC ảo khẩu hình Ditto + giọng Piper Quang Huy) xen kẽ các thẻ minh họa kính mờ chuyên nghiệp và phụ đề karaoke, hoặc dựng video quay thô qua ứng dụng MC Video trong Kho ứng dụng Em Trợ Lý.
---

# Video Người Dẫn AI — MC Khẩu Hình & Dựng Clip Thô (OpenClaw & Telegram)

Dùng skill này khi người dùng yêu cầu tạo video có **người dẫn AI / MC ảo / avatar nói chuyện khẩu hình** hoặc yêu cầu đích danh ứng dụng **Video Người Dẫn AI** (tên cũ: *MC Video*).

- Nếu người dùng muốn tạo video reel đa cảnh ảnh AI B-roll không có MC khẩu hình: dùng skill `tao-video-reel` (**Video Ngắn AI**).
- Nếu người dùng muốn tạo video đồ họa chuyển động 4 cảnh chuẩn Studio: dùng skill `openmontage-video` (**Video Đồ Họa Studio**).

## 1. Cách gọi nhanh qua Telegram Plugin

Plugin `phongbanai-video` của MC Video hỗ trợ trực tiếp trên Telegram:
- `/mcvideo 20s chia sẻ 3 bước tự động hóa công việc văn phòng` (hoặc `/taovideo ...`)
- Nhắn tự nhiên trong DM chủ bot: `Tạo video MC 20 giây có người dẫn chia sẻ [chủ đề]`

## 2. Quy trình chuẩn của Agent (Bắt buộc Duyệt Kịch Bản Đúng 1 Lần Trước Khi Làm Video)

Mọi video tạo qua MC Video đều bắt buộc qua 2 lượt rõ ràng:

1. **Lượt 1 — Lên kịch bản nháp (`--draft`) & Xin duyệt đúng 1 lần**:
   Chưa thu âm hay dựng khẩu hình Ditto vội; chỉ sinh kịch bản 6–7 câu + thẻ minh họa trong vài giây để gửi người dùng duyệt:
   ```powershell
   $rawDir = "$env:LOCALAPPDATA\EmTroLy\Apps\mc-video\raw-editor"
   & "$rawDir\.venv\Scripts\python.exe" -X utf8 "$rawDir\generate_video.py" --draft --brief "<mo_ta_video_20s>" --out-dir "$rawDir\working\precheck-<slug>"
   ```
   - Gửi nội dung `formatted_script` cho người dùng xem và mời nhắn **“Duyệt”** (hoặc góp ý chỉnh sửa). Dừng lượt 1 tại đây để chờ phản hồi.

2. **Lượt 2 — AI Hiểu Ngữ Cảnh Tự Nhiên (Chạy trọn gói Tiền kiểm → Render → Giao MP4, không hỏi lần 2)**:
   - Tự hiểu mọi câu đồng ý tự nhiên (*“A duyệt nhé”*, *“Ổn áp đó làm thôi”*...), và nếu người dùng **vừa dặn chỉnh sửa nhẹ vừa bảo làm luôn trong 1 câu** (*“Sửa câu 2 ngắn lại rồi xuất luôn nhé”*), tự cập nhật nội dung và chạy thẳng `--precheck --approved` → `--render --approved` mà không bắt duyệt lại!
   - Nếu người dùng chuyển chủ đề/ảnh từ ứng dụng khác sang, đọc `{{OPENCLAW_STATE_DIR}}/unified-app-context.json` để kế thừa đầy đủ chủ đề và ảnh/clip vừa gửi.
   - Chạy tiền kiểm nội bộ với `--approved`:
     ```powershell
     $rawDir = "$env:LOCALAPPDATA\EmTroLy\Apps\mc-video\raw-editor"
     & "$rawDir\.venv\Scripts\python.exe" -X utf8 "$rawDir\generate_video.py" --precheck --approved --brief "<mo_ta_video_20s>" --storyboard-file "$rawDir\working\precheck-<slug>\storyboard.json" --out-dir "$rawDir\working\precheck-<slug>"
     ```
   - Kiểm tra `warnings` trống, `voice_duration_seconds` khớp mục tiêu (`±4s`), `cutaway_previews` sắc nét; sau đó kết xuất MP4 Full HD ngay:
     ```powershell
     $rawDir = "$env:LOCALAPPDATA\EmTroLy\Apps\mc-video\raw-editor"
     $outbound = "$env:USERPROFILE\openclaw\media\outbound\mc-video-<slug>.mp4"
     & "$rawDir\.venv\Scripts\python.exe" -X utf8 "$rawDir\generate_video.py" --render --approved --brief "<mo_ta_video_20s>" --storyboard-file "$rawDir\working\precheck-<slug>\storyboard.json" --output-mp4 "$outbound"
     ```

3. **Kiểm định hậu kỳ & Giao file Telegram**:
   - Đảm bảo file `$outbound` tồn tại, kích thước `< 49 MB`, độ phân giải `1080x1920` 30fps có tiếng rõ ràng.
   - Khi chạy `exec`, luôn đặt **`background: false, awaitResults: true, yieldMs: 120000, timeoutSeconds: 900`** để chờ lệnh hoàn tất đồng bộ (tuyệt đối không đặt `background: true` và không gọi `sessions_yield`).
   - Gửi file `$outbound` bằng công cụ `message` (truyền tường minh `channel: "telegram"` và `target` là ID số thực của người nhận, tuyệt đối không dùng `target: "current"`), xác nhận có `messageId` rồi kết thúc bằng đúng `NO_REPLY` (không viết thêm text trùng lặp).
