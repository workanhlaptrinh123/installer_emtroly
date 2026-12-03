---
name: "tao-video-reel"
description: "Tạo video dọc 9:16 (1080x1920), ngang 16:9 hoặc vuông 1:1 chuẩn Editor Pro (HyperFrames 0.9.106) với một giọng đọc tiếng Việt đồng nhất (Piper Quang Huy mặc định), phụ đề highlight từng từ, nhân vật AI xuyên suốt (cx/gpt-image-2), nhạc nền auto-ducking & SFX."
---

# Tạo Video Reel Chuẩn Editor Pro (Em Trợ Lý — Xưởng Video AI)

Dùng skill này khi người dùng yêu cầu tạo video ngắn, video reel, video TikTok/Reels/Shorts, hoặc chỉnh sửa/làm lại video đã tạo qua Telegram.

## Quy trình chuẩn Editor Pro

1. **Lên kịch bản JSON chuẩn Pro** (lưu vào `{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-<version>.json`):
   - `job_id`: slug chữ thường không dấu, chỉ gồm `a-z`, `0-9`, `-` (ví dụ `loi-ich-cua-ai-20261204`).
   - `version`: `"v1"` (khi tinh chỉnh thời lượng hoặc sửa lại tăng lên `"v2"`, `"v3"`...).
   - `title`: tiêu đề ngắn gọn.
   - `caption`: mô tả thu hút + hashtag đăng bài.
   - `voice`: `"piper-quang-huy"` (mặc định, giữ một giọng đọc đồng nhất xuyên suốt). Chỉ chọn giọng khác khi người dùng chỉ định.
   - `rate`: `"-3%"` đến `"+0%"` (mặc định khuyên dùng `"-3%"` để nhịp đọc điềm đạm, rõ chữ tiếng Việt; với `piper-quang-huy` tốc độ trung bình đạt **4.6 – 4.8 tiếng/giây**, ví dụ video **20 giây** cần khoảng **90–95 tiếng** chia đều 5 cảnh).
   - `aspect_ratio`: `"9:16"` (video dọc TikTok/Reels/Shorts `1080x1920` — mặc định), `"16:9"` (`1920x1080`), hoặc `"1:1"` (`1080x1080`).
   - **Cấu hình đồ họa & âm thanh Pro (`HyperFrames 0.9.106`)**:
     - `engine`: `"pro"` (mặc định khuyên dùng để bật chuyển cảnh mượt, phụ đề highlight từng từ, nhạc nền auto-ducking & SFX; tự động fallback an toàn nếu môi trường thiếu trình duyệt).
     - `tag`: nhãn nổi phía trên hook mở đầu, viết hoa `2–4 từ` (ví dụ `"TIÊU ĐIỂM A.I"`, `"MẸO TỰ ĐỘNG HÓA"`).
     - `show_chapters`: `true` để hiện badge đếm cảnh (`01/05`, `02/05`...) góc trên phải.
     - `bgm`: `true` (tạo nhạc nền ambient êm có auto-ducking tự giảm âm khi giọng đọc cất lên), đường dẫn `.mp3`/`.wav` tùy chọn, hoặc `false` để tắt.
     - `sfx`: `true` (thêm hiệu ứng `pop` mở đầu và `whoosh` chuyển cảnh nhẹ), hoặc `false`.
     - `quality`: `"looks"` (mặc định CRF 16 sắc nét, dung lượng tối ưu dưới trần 50 MB của Telegram) hoặc `"delivery"`.
   - **Nhịp cảnh & Đồng nhất nhân vật (`scenes`)**:
     - Chia nhịp **~4 giây/cảnh** (clip 15s chọn **4 cảnh**, clip 20s chọn **5 cảnh**, clip 30s chọn **7–8 cảnh**). Mỗi cảnh một ý gọn (~18–19 tiếng với clip 20s):
       - `voice`: lời thoại tiếng Việt tự nhiên, viết chuẩn từ viết tắt (`AI`, `ChatGPT`, `API`, `KPI` để bộ phát âm tự đọc `"ây ai"` nhưng vẫn giữ nguyên chữ `AI` trên phụ đề), kết thúc bằng dấu `.`/`?`/`!`.
       - `text`: dòng tiêu đề ngắn cho cảnh 1 (hook mở đầu `<= 8 từ`, hiển thị 3 giây đầu).
       - **Xen kẽ đồ họa điểm nhấn** để khung hình sinh động chuẩn Editor:
         - Cảnh chẵn (ví dụ cảnh 2, 4): gắn thẻ KPI `stat` góc trên phải, ví dụ `{"value": "3x", "label": "Tốc độ xử lý"}` hoặc `{"value": "80%", "label": "Giảm việc lặp lại"}`.
         - Cảnh lẻ & cảnh kết (ví dụ cảnh 3, 5): gắn `lower_third` góc dưới trái, ví dụ `{"title": "Tự Động Hóa Quy Trình", "subtitle": "Tổng hợp dữ liệu · Lên lịch · Báo cáo"}`.
       - Luân phiên `transition` (`"zoom_cut"`, `"slide_left"`, `"slide_up"`, `"fade"`) và `motion` (`"zoom_in"`, `"pan_right"`, `"zoom_out"`, `"pan_left"`).
     - **Nguồn hình ảnh & Quy tắc đồng nhất xuyên suốt**:
       - `video`: đường dẫn MP4/MOV do khách gửi hoặc có sẵn trên máy.
       - `image`: đường dẫn ảnh tĩnh do khách gửi hoặc có sẵn trên máy.
       - `image_prompt` (mặc định khi khách không gửi ảnh/video): mô tả chi tiết bằng tiếng Anh cho `cx/gpt-image-2`. **Bắt buộc giữ đồng nhất cùng 1 nhân vật Việt Nam + cùng trang phục + cùng bảng màu ánh sáng** (ví dụ nắng ấm tự nhiên qua cửa kính văn phòng hiện đại kết hợp ánh màn hình xanh teal) xuyên suốt mọi cảnh; chỉ thay đổi cỡ cảnh và góc máy giữa các cảnh (`Medium close-up` → `Over-the-shoulder` → `Wide medium shot` → `Medium two-shot` → `Hero portrait golden hour`). Tuyệt đối không yêu cầu chữ, biển hiệu hay watermark trong ảnh.
       - `pixabay_query`: từ khóa tiếng Anh tìm video/ảnh nền miễn phí từ Pixabay (khi `.env` có `PIXABAY_API_KEY`).

2. **Báo tiến độ ngắn trước khi render**:
   - Gửi đúng 1 tin nhắn tiến độ bằng công cụ `message` trước khi chạy lệnh duyệt/render.

3. **Canh chuẩn thời lượng 2 bước (`--review-only`) rồi đưa vào hàng đợi SQLite**:
   - Chạy bước duyệt nháp để sinh song song ảnh AI, thu giọng đọc và đo `duration` thực tế:
     ```powershell
     & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\make_reel.py" --script "{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-<version>.json" --review-only
     ```
   - Kiểm tra `duration` trong JSON trả về. Nếu người dùng yêu cầu độ dài cụ thể (ví dụ 20s) mà `duration` lệch quá `±1.5s`: tạo bản `v2` điều chỉnh độ dài câu `voice` hoặc `rate`, nhưng **giữ nguyên 100% các chuỗi `image_prompt`** để tái sử dụng tức thì ảnh đã lưu trong `.cache/images/` (không tốn thời gian sinh lại ảnh), rồi chạy lại `--review-only` xác nhận.
   - Khi đạt, đưa job vào hàng đợi bền vững và kích hoạt worker xử lý ngay (truyền tường minh `--state-dir "{{OPENCLAW_STATE_DIR}}"`):
     ```powershell
     & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\job_queue.py" submit --state-dir "{{OPENCLAW_STATE_DIR}}" --payload "{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-<version>.json"
     & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\worker.py" --state-dir "{{OPENCLAW_STATE_DIR}}" --once
     ```
     *(Nếu tiến trình nền `worker.py` đã nhận job trước, lệnh `--once` sẽ thoát an toàn ngay; nếu chưa có worker nền, `--once` sẽ trực tiếp render Full HD và ghi biên nhận vào SQLite, đảm bảo không bao giờ kẹt `QUEUED`.)*

4. **Kiểm tra biên nhận và gửi video kết quả qua Telegram**:
   - Kiểm tra trạng thái bằng:
     ```powershell
     & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\job_queue.py" status "<job_id>" --state-dir "{{OPENCLAW_STATE_DIR}}"
     ```
   - Khi `status == "SUCCEEDED"`, gửi file tại đường dẫn `outbound_video` trong `result` kèm caption qua Telegram.
   - Nếu `FAILED`, kiểm tra log trong `{{VIDEO_FACTORY_DIR}}\logs`, xử lý nguyên nhân rồi chạy `job_queue.py retry <job_id> --state-dir "{{OPENCLAW_STATE_DIR}}"`.
   - Sau khi gửi thành công (có `messageId`), kết thúc lượt bằng `NO_REPLY`.

5. **Lưu Google Sheet hoặc đăng Facebook/YouTube sau khi được duyệt**:
   ```powershell
   & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 -m social.orchestrator --root "{{VIDEO_FACTORY_DIR}}" --platform facebook|youtube --video "<duong_dan_mp4>" --title "<tieu_de>" --caption "<caption>"
   ```
   - Cấu hình kênh đăng nằm tại `{{VIDEO_FACTORY_DIR}}\social_config.json`.
   - Chỉ đăng lên Facebook/YouTube sau khi người dùng yêu cầu hoặc đồng ý duyệt.

## Quy tắc bắt buộc
- **TUYỆT ĐỐI CẤM** dùng FFmpeg `drawtext`, `drawbox` hoặc `-vf subtitles` để dán chữ/sub đè lên MP4 cũ.
- Khi cần sửa chữ, đổi giọng, đổi ảnh hay chỉnh thời lượng: sửa file kịch bản JSON (tăng `version`) rồi chạy lại qua `make_reel.py` / `job_queue.py`.
- Không in API key hay token ra tin nhắn hoặc log.
