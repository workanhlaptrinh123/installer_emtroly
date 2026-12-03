---
name: openmontage-video
description: Điều phối hệ thống sản xuất video chuyên nghiệp OpenMontageInc Video đã cài trong Em Trợ Lý (12+ pipeline, Remotion, HyperFrames, Piper TTS, FFmpeg và bảng theo dõi trực quan Backlot). Dùng khi người dùng yêu cầu tạo video bằng OpenMontage / OpenMontageInc Video, dựng explainer, motion reel, trailer, documentary montage hoặc mở Backlot storyboard.
---

# OpenMontageInc Video Studio

Skill này kết nối Em Trợ Lý với ứng dụng **OpenMontageInc Video** trong Kho ứng dụng (`https://github.com/OpenMontageInc/OpenMontage`).

## Vị trí cài đặt Runtime

- **Windows:** `%LOCALAPPDATA%\EmTroLy\Apps\openmontage-video`
- **macOS / Linux:** `~/.local/share/installer_emtroly/apps/openmontage-video`
- **Python thực thi:** `.venv\Scripts\python.exe` (Windows) hoặc `.env/bin/python` / `.venv/bin/python` (Unix)
- **Tệp cấu hình khóa API:** `.env` ngay tại thư mục gốc của `openmontage-video` (quản lý trực tiếp từ nút `API Key & URL` trong Kho ứng dụng).
- **Bảng theo dõi trực quan Backlot:** `http://127.0.0.1:4750/` (`python -m backlot open [project-id]`).

## Quy trình sản xuất chuẩn 7 bước (Bắt buộc tuân thủ)

OpenMontage vận hành theo kiến trúc pipeline có kiểm soát chất lượng, không gọi rời rạc từng lệnh tự phát:

1. **Đọc hợp đồng điều phối & kiểm tra công cụ sẵn có**
   - Đọc `AGENT_GUIDE.md` và `PROJECT_CONTEXT.md` trong thư mục runtime.
   - Kiểm tra công cụ khả dụng qua `tools.tool_registry.registry.support_envelope()`.
2. **Chọn Pipeline phù hợp (`pipeline_defs/*.yaml`)**
   - `animation`: Motion graphics, kinetic typography, giới thiệu sản phẩm/thương hiệu ngắn (10s–60s).
   - `animated-explainer`: Video giải thích có thuyết minh, biểu đồ, thẻ số liệu, phụ đề.
   - `documentary-montage`: Dựng tư liệu chuyển động thật từ kho mở (Archive.org, NASA, Wikimedia, Pexels).
   - `cinematic`: Trailer, teaser giàu cảm xúc.
3. **Khởi tạo dự án & mở Backlot (`projects/<project-id>/`)**
   - Khởi tạo `project.json` và ghi checkpoint từng chặng qua `lib.checkpoint` để Backlot hiển thị trực tiếp tiến độ.
   - Mở bảng theo dõi: `python -m backlot open <project-id>`.
4. **Lên kịch bản & phân cảnh (`research` -> `proposal` -> `script` -> `scene_plan`)**
   - Xác định rõ thời lượng mục tiêu (ví dụ 10 giây gồm Hook 0–2.5s, Value/Stat 2.5–6.5s, Proof/Feature 6.5–8.5s, CTA/Brand Outro 8.5–10s), nhịp chuyển cảnh và engine kết xuất (`remotion` hoặc `hyperframes`).
5. **Tạo tài nguyên âm thanh & hình ảnh (`assets`)**
   - Sinh giọng đọc (Piper TTS offline miễn phí hoặc ElevenLabs/OpenAI TTS nếu có key trong `.env`), nhạc nền/SFX và hình minh họa.
6. **Biên tập & Kết xuất (`edit` -> `compose`)**
   - Đóng gói `edit_decisions` + `asset_manifest` và kết xuất qua `remotion-composer` (`npx remotion render`) hoặc `hyperframes` + `ffmpeg` ra `projects/<project-id>/renders/final.mp4` chuẩn H.264 (`yuv420p`) + AAC.
7. **Tự kiểm định hậu kỳ bắt buộc (`final_review`)**
   - Dùng `ffprobe` kiểm tra độ phân giải, FPS, thời lượng chính xác, codec hình/tiếng.
   - Trích xuất khung hình đại diện ở đầu, giữa và cuối video bằng `ffmpeg` để xác nhận bố cục không lỗi chữ, không đen hình, âm lượng rõ ràng trước khi bàn giao cho người dùng.
