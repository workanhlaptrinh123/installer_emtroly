---
name: mc-video
description: Tạo video dọc 1080×1920 Full HD có người dẫn AI (MC ảo khẩu hình Ditto + giọng Piper Quang Huy) xen kẽ các thẻ minh họa kính mờ chuyên nghiệp và phụ đề karaoke, hoặc dựng video quay thô qua ứng dụng MC Video trong Kho ứng dụng Em Trợ Lý.
---

# MC Video — Người Dẫn AI & Dựng Video Quay Thô (OpenClaw & Telegram)

Dùng skill này khi người dùng yêu cầu tạo video có **MC ảo / người dẫn chương trình / avatar nói chuyện khẩu hình** hoặc yêu cầu đích danh ứng dụng **MC Video**.

- Nếu người dùng muốn tạo video reel đa cảnh ảnh AI B-roll không có MC khẩu hình: dùng skill `tao-video-reel` (**Xưởng Video AI**).
- Nếu người dùng muốn tạo video motion graphics studio bằng **OpenMontage**: dùng skill `openmontage-video` (**OpenMontageInc Video**).

## 1. Cách gọi nhanh qua Telegram Plugin

Plugin `phongbanai-video` của MC Video hỗ trợ trực tiếp trên Telegram:
- `/mcvideo 20s chia sẻ 3 bước tự động hóa công việc văn phòng` (hoặc `/taovideo ...`)
- Nhắn tự nhiên trong DM chủ bot: `Tạo video MC 20 giây có người dẫn chia sẻ [chủ đề]`

## 2. Quy trình chuẩn của Agent (Ưu tiên Tiền Kiểm Trước Khi Render)

Khi điều phối trực tiếp từ OpenClaw Agent (bắt buộc chạy tiền kiểm `--precheck` trước khi render toàn phần):

1. **Bước 1 — Chạy tiền kiểm (`--precheck`)**:
   Sinh kịch bản 6–7 câu xen kẽ MC ↔ Thẻ minh họa, tổng hợp thử giọng đọc Piper Quang Huy và xuất ảnh chụp trước các thẻ minh họa (`cutaway_previews`):
   ```powershell
   $rawDir = "$env:LOCALAPPDATA\EmTroLy\Apps\mc-video\raw-editor"
   & "$rawDir\.venv\Scripts\python.exe" -X utf8 "$rawDir\generate_video.py" --precheck --brief "<mo_ta_video_20s>" --out-dir "$rawDir\working\precheck-<slug>"
   ```
   - Kiểm tra JSON trả về:
     - `warnings` trống, `voice_duration_seconds` khớp thời lượng mục tiêu (`±4s`), `cutaway_count >= 2`.
     - Kiểm tra các ảnh PNG trong `cutaway_previews` đảm bảo chữ tiếng Việt sắc nét, ngắn gọn, không tràn khung và nền không lẫn khuôn mặt người lạ.
   - Nếu chưa đạt, tinh chỉnh lại `--brief` (hoặc chỉnh trực tiếp file `storyboard.json`) rồi kiểm tra lại trước khi dựng khẩu hình Ditto.

2. **Bước 2 — Kết xuất MP4 Full HD từ `storyboard.json` đã duyệt**:
   ```powershell
   $rawDir = "$env:LOCALAPPDATA\EmTroLy\Apps\mc-video\raw-editor"
   $outbound = "$env:USERPROFILE\openclaw\media\outbound\mc-video-<slug>.mp4"
   & "$rawDir\.venv\Scripts\python.exe" -X utf8 "$rawDir\generate_video.py" --render --brief "<mo_ta_video_20s>" --storyboard-file "$rawDir\working\precheck-<slug>\storyboard.json" --output-mp4 "$outbound"
   ```

3. **Bước 3 — Kiểm định hậu kỳ & Giao file Telegram**:
   - Đảm bảo file `$outbound` tồn tại, kích thước `< 49 MB`, độ phân giải `1080x1920` 30fps có tiếng rõ ràng.
   - Khi chạy `exec`, luôn đặt **`background: false, awaitResults: true, yieldMs: 120000, timeoutSeconds: 900`** để chờ lệnh hoàn tất đồng bộ (tuyệt đối không đặt `background: true` và không gọi `sessions_yield`).
   - Gửi file `$outbound` bằng công cụ `message` (truyền tường minh `channel: "telegram"` và `target` là ID số thực của người nhận, tuyệt đối không dùng `target: "current"`), xác nhận có `messageId` rồi kết thúc bằng đúng `NO_REPLY` (không viết thêm text trùng lặp).
