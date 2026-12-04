---
name: openmontage-video
description: Điều phối hệ thống sản xuất video chuyên nghiệp OpenMontageInc Video (Remotion Studio 4 cảnh + AI Hero Visual + giọng Piper Quang Huy speaker=2 khớp từng cảnh + phụ đề highlight từng từ + tiền kiểm --precheck) qua OpenClaw Telegram.
---

# Video Đồ Họa Studio (OpenMontage & Telegram)

Skill này kết nối Em Trợ Lý với ứng dụng **Video Đồ Họa Studio** (tên kỹ thuật: *OpenMontageInc Video*) trong Kho ứng dụng để sản xuất video Motion Graphics & Editorial Studio Full HD (`1920×1080` ngang `16:9` hoặc `1080×1920` dọc `9:16`).

- Nếu người dùng yêu cầu **Video Ngắn AI** (*Xưởng Video AI* — video reel B-roll đa cảnh nhân vật AI xuyên suốt): dùng skill `tao-video-reel`.
- Nếu người dùng yêu cầu **Video Người Dẫn AI** (*MC Video* — người dẫn AI khẩu hình nói chuyện): dùng skill `mc-video`.

## 1. Chuẩn chất lượng Studio bắt buộc

- **Kịch bản AI 4 cảnh bám sát 100% chủ đề**:
  1. `01 / 04` — **Hero Hook + Ảnh AI minh họa chủ đề** (`cx/gpt-image-2` có chuyển động Ken Burns mượt).
  2. `02 / 04` — **3 Bước / 3 Trụ cột triển khai** (thẻ kính mờ giật cấp rõ ràng).
  3. `03 / 04` — **Chỉ số trọng tâm & Đối chiếu Trước → Sau khi tối ưu**.
  4. `04 / 04` — **Thông điệp đúc kết & Nhận diện Studio**.
- **Giọng đọc mặc định**: **Piper Quang Huy** (`vi_VN-csa-voice-piper-v3-medium.onnx`, `speaker_id = 2`) thu riêng từng cảnh để điểm cắt hình khớp 100% điểm ngắt câu, chuẩn hóa âm lượng `-16 LUFS` kèm nhạc nền ambient ấm và phụ đề highlight từng từ.

## 2. Cách gọi nhanh qua Telegram Plugin

- `/openmontage 18s 9:16 về 3 bí quyết quản lý thời gian hiệu quả`
- Hoặc nhắn tự nhiên trong DM chủ bot: `Tạo video OpenMontage 18s về [chủ đề]` (thêm `dọc` hoặc `9:16` nếu muốn khung dọc Reels/TikTok).

## 3. Quy trình chuẩn của Agent (Bắt buộc Duyệt Kịch Bản Đúng 1 Lần Trước Khi Làm Video)

Mọi video tạo qua OpenMontageInc Video đều bắt buộc qua 2 lượt rõ ràng:

1. **Lượt 1 — Lên kịch bản 4 cảnh (`--plan-only`) & Xin duyệt đúng 1 lần**:
   Chỉ sinh kịch bản AI 4 cảnh trong vài giây (chưa tạo ảnh Hero AI hay render video) để gửi người dùng duyệt:
   ```powershell
   $omDir = "$env:LOCALAPPDATA\EmTroLy\Apps\openmontage-video"
   & "$omDir\.venv\Scripts\python.exe" -X utf8 "$omDir\studio\telegram_studio_render.py" --job-id "om-<slug>" --prompt "<yeu_cau_cua_khach>" --plan-only
   ```
   - Gửi nội dung `formatted_script` cho người dùng xem và mời nhắn **“Duyệt”** (hoặc góp ý chỉnh sửa). Dừng lượt 1 tại đây để chờ phản hồi.

2. **Lượt 2 — Sau khi người dùng nhắn “Duyệt” / “OK” / “Làm đi” (Chạy trọn gói Tiền kiểm → Render → Giao MP4, không hỏi lần 2)**:
   - Bước 2a — Chạy tiền kiểm nội bộ với `--approved`:
     ```powershell
     $omDir = "$env:LOCALAPPDATA\EmTroLy\Apps\openmontage-video"
     & "$omDir\.venv\Scripts\python.exe" -X utf8 "$omDir\studio\telegram_studio_render.py" --job-id "om-<slug>" --prompt "<yeu_cau_cua_khach>" --approved --precheck
     ```
     Kiểm tra `ok == true`, `warnings` trống và 4 khung hình `review_frames` cân đối, rõ nét.
   - Bước 2b — Kết xuất MP4 Full HD (tận dụng 100% cache từ tiền kiểm):
     ```powershell
     $omDir = "$env:LOCALAPPDATA\EmTroLy\Apps\openmontage-video"
     $outbound = "$env:USERPROFILE\openclaw\media\outbound\om-<slug>.mp4"
     & "$omDir\.venv\Scripts\python.exe" -X utf8 "$omDir\studio\telegram_studio_render.py" --job-id "om-<slug>" --prompt "<yeu_cau_cua_khach>" --approved --outbound-mp4 "$outbound"
     ```

3. **Giao video qua Telegram**:
   - Khi chạy `exec`, luôn đặt **`background: false, awaitResults: true, yieldMs: 120000, timeoutSeconds: 900`** để chờ lệnh hoàn tất đồng bộ trong cùng lượt chạy (tuyệt đối không đặt `background: true` và không gọi `sessions_yield`).
   - Xác nhận `review_status == "pass"` và file `$outbound` `< 49 MB`, sau đó gửi bằng công cụ `message` (truyền tường minh `channel: "telegram"` và `target` là ID số thực của người nhận, tuyệt đối không dùng `target: "current"`), nhận `messageId` rồi kết thúc bằng đúng `NO_REPLY` (không viết thêm text trùng lặp).
