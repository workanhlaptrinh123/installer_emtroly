# Video Đồ Họa Studio Pro (`openmontage-video`)

Ứng dụng sản xuất **Motion Graphics Đa Phong Cách** & **Hậu Kỳ Ghép Nối Video Quay Sẵn** chuyên nghiệp tích hợp trong Kho ứng dụng **Em Trợ Lý** (nền tảng Remotion 4 + OpenMontage + FFmpeg + AI Art Director).

## Tính năng nổi bật (v2.0 Pro)

1. **Đạo diễn Motion Graphics Đa Cảnh (`StudioProReel`)**:
   - **5 Phong cách Studio**: Giải thích Công nghệ & AI, Điện ảnh B-Roll Vox, Quảng cáo Khóa học/Sản phẩm, Phân tích Số liệu Infographic, Bản tin nhanh 30s.
   - **8 Loại cảnh Remotion chuyển động** kèm chuyển cảnh mượt `@remotion/transitions` (`slide`, `wipe`, `fade`), Live Counter nhảy số, Biểu đồ cột động, Mô phỏng cửa sổ lệnh `terminal_ui`, B-Roll Pexels/Pixabay Full HD & Ảnh AI đa cảnh.
2. **Biên tập & Ghép nối Video Quay Sẵn (`StudioFootageReel`)**:
   - Nhận 1 hoặc nhiều clip quay sẵn (`.mp4`, `.mov`, `.mkv`, `.webm` — điện thoại, máy ảnh, OBS quay màn hình).
   - Tự động lọc tạp âm, bóc băng `faster-whisper` tiếng Việt, **cắt bỏ khoảng nghỉ im lặng (`> 0.4s`)**, **lược bỏ câu nói vấp/nháp lặp lại**, ghép mượt với **Punch-In Zoom**, tự chèn B-Roll xen kẽ (`cutaway`), chia đôi màn hình (`split_vertical`) hoặc ô góc dưới (`pip`).
3. **Âm thanh Đạo diễn & Phụ đề Chuẩn Từng Từ**:
   - Giọng đọc phân tầng thông minh: ElevenLabs `eleven_v3` (`/with-timestamps`) → Nam Minh / Hoài My Neural (`WordBoundary`) → OpenAI → Piper Quang Huy offline.
   - Nhạc nền đa nhạc cụ theo tâm trạng + Hiệu ứng âm thanh SFX (`whoosh`, `pop`, `riser_hit`, `tick`) + `sidechaincompress` tự dìm nhạc dưới giọng nói chuẩn `-14 LUFS`.
4. **Bàn Đạo Diễn Web Studio Tiếng Việt (`http://127.0.0.1:4750/`) & Telegram (`/videodohoa`)**:
   - Quản lý **Brand Kit** (Logo thương hiệu bo góc chuẩn tỷ lệ không méo, màu thương hiệu, CTA riêng), cắt video bằng văn bản (Text-based Cut) và xuất MP4 1080p trực tiếp.
