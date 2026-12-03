---
name: openmontage-video
description: Điều phối hệ thống sản xuất video chuyên nghiệp OpenMontageInc Video đã cài trong Em Trợ Lý qua OpenClaw Telegram hoặc trực tiếp (giọng mặc định Piper Quang Huy speaker=2, thiết kế tối giản Full HD, Remotion, HyperFrames & Backlot).
---

# OpenMontageInc Video Studio (OpenClaw & Telegram)

Skill này kết nối Em Trợ Lý với ứng dụng **OpenMontageInc Video** (`https://github.com/OpenMontageInc/OpenMontage`) trong Kho ứng dụng.

## 1. Giọng đọc mặc định bắt buộc

- Mặc định sử dụng **Piper Quang Huy** (`vi_VN-csa-voice-piper-v3-medium.onnx` với **`speaker_id = 2`**) — đồng bộ 100% với chuẩn giọng đọc của Em Trợ Lý trong `AGENTS.md` và `core-audio-voice`.
- Tự động chuẩn hóa phát âm tiếng Việt cho từ viết tắt tiếng Anh khi đọc (`AI → ây ai`, `Full HD → phun hát đê`, `MP4 → em pi bốn`, `OpenClaw → Ô pần Clo`, `OpenMontage → Ô pần Mông ta`) nhưng giữ nguyên chữ chuẩn trên màn hình và phụ đề.

## 2. Cách sử dụng đơn giản qua OpenClaw Telegram

Sau khi cài ứng dụng từ Kho ứng dụng, plugin `openmontage-video` tự động đăng ký lệnh `/openmontage` vào `openclaw.json`:

- **Lệnh nhanh (1 dòng):** `/openmontage 3 lợi ích khi dùng trợ lý AI mỗi ngày`
- **Chat tự nhiên trong DM chủ bot:** `Tạo video OpenMontage 10s về [chủ đề]` (thêm từ `dọc` hoặc `9:16` nếu muốn xuất khung dọc Reels/TikTok `1080×1920`).
- **Kiểm tra / nhận lại file:** `Tiến độ OpenMontage` hoặc `Gửi lại video OpenMontage`.

## 3. Gọi trực tiếp từ dòng lệnh của Agent

Khi OpenClaw Agent cần dựng nhanh một video tối giản, sang trọng và gửi qua Telegram/Zalo:

```bash
python "<OPENMONTAGE_DIR>/studio/telegram_studio_render.py" \
  --job-id "om-custom-10s" \
  --prompt "Tạo video OpenMontage 10s về [chủ đề]" \
  --outbound-mp4 "<OPENCLAW_STATE_DIR>/media/outbound/om-custom-10s.mp4"
```

Trình dựng tự thực thi đầy đủ **7 bước chuẩn của OpenMontage** (`research` → `proposal` → `script` → `scene_plan` → `assets` với giọng Piper Quang Huy `speaker=2` + nhạc nền stereo ấm → `edit` → `compose` qua Remotion Atelier `MinimalStudioReel` + tự kiểm định hậu kỳ `ffprobe` 4 khung hình) trước khi xuất MP4.
