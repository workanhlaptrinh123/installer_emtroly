---
name: "tao-video-reel"
description: "Tạo video dọc 9:16 (1080x1920) với một giọng đọc tiếng Việt đồng nhất (Piper Quang Huy mặc định, không ghép nhiều audio rời), phụ đề khớp câu, ảnh AI (cx/gpt-image-2) hoặc b-roll Pexels, dựng và render sạch."
---

# Tạo Video Reel 9:16 (Em Trợ Lý Video Factory)

Dùng skill này khi người dùng yêu cầu tạo video ngắn, video reel, video TikTok/Reels/Shorts, hoặc chỉnh sửa/làm lại video đã tạo.

## Quy trình chuẩn

1. **Lên kịch bản JSON** (lưu vào `{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-<version>.json`):
   - `job_id`: slug chữ thường không dấu, chỉ gồm `a-z`, `0-9`, `-` (ví dụ `meo-dung-ai-20261125`).
   - `version`: `"v1"` (khi sửa lại tăng lên `"v2"`, `"v3"`...).
   - `title`: tiêu đề ngắn gọn.
   - `caption`: mô tả + hashtag đăng bài.
   - `voice`: `"piper-quang-huy"` (mặc định, có thể bỏ trường này). Chỉ chọn giọng khác khi người dùng chỉ định.
   - `rate`: `"+5%"` (mặc định).
   - `aspect_ratio`: `"9:16"` (video dọc TikTok/Reels/Shorts — mặc định), `"16:9"` (video ngang YouTube/Facebook 1920×1080), hoặc `"1:1"` (video vuông 1080×1080).
   - **Tùy chọn nâng cao chuẩn Editor (HyperFrames 0.9.106)**:
     - `engine`: `"auto"` (mặc định: tự dùng **Pro HyperFrames** với chuyển cảnh mượt, phụ đề highlight từng từ, nhạc nền ducking & SFX; tự fallback sang `fast` nếu thiếu trình duyệt), `"pro"` (ép dựng HyperFrames Pro), hoặc `"fast"` (dựng siêu tốc ~10–15s có `xfade` & highlight câu).
     - `tag`: nhãn nổi phía trên hook mở đầu (ví dụ `"MẸO AI HAY"`, `"TIÊU ĐIỂM"`).
     - `show_chapters`: `true` để hiện badge đếm cảnh (`01/05`, `02/05`...) góc trên phải.
     - `bgm`: `true` (mặc định tạo nhạc nền êm có auto-ducking giảm âm khi giọng đọc nói), đường dẫn `.mp3`/`.wav` tùy chọn, hoặc `false` để tắt.
     - `sfx`: `true` (mặc định thêm hiệu ứng chuyển cảnh `pop`/`whoosh` nhẹ), hoặc `false`.
     - `quality`: `"looks"` (mặc định CRF 16 sắc nét) hoặc `"delivery"` (chất lượng cao nhất).
   - `scenes`: chia nhịp 2–5 giây mỗi ảnh minh họa. Với clip 15 giây, ưu tiên 4 cảnh, mỗi cảnh có một ảnh và một ý. Viết lời đọc ngắn để câu vừa nhịp cảnh:
     - `voice`: lời thoại tiếng Việt tự nhiên, rõ câu, kết thúc bằng dấu chấm/hỏi/chấm than.
     - `text`: dòng tiêu đề ngắn cho cảnh 1 (hook mở đầu <= 8 từ, hiển thị 3 giây đầu).
     - `lower_third` *(tùy chọn)*: `{"title": "Tiêu đề ngắn", "subtitle": "Mô tả phụ"}` trượt mượt góc dưới trái ở cảnh điểm nhấn.
     - `stat` *(tùy chọn)*: `{"value": "3x", "label": "Nhanh hơn"}` — thẻ KPI/điểm nổi bật góc trên phải.
     - `transition` *(tùy chọn)*: `"zoom_cut"`, `"slide_left"`, `"slide_up"`, hoặc `"fade"` (mặc định tự luân phiên).
     - `motion` *(tùy chọn cho ảnh tĩnh)*: `"zoom_in"`, `"pan_right"`, `"zoom_out"`, `"pan_left"`.
     - Một trong 3 nguồn hình ảnh:
       - `video`: đường dẫn file video MP4/MOV do khách gửi qua Telegram hoặc có sẵn trên máy (tự căn khung, cắt/lặp khớp lời thoại và lồng giọng đọc + phụ đề).
       - `image`: đường dẫn file ảnh do khách gửi qua Telegram hoặc có sẵn trên máy (tự tạo chuyển động zoom mượt).
       - `image_prompt` (khi khách không gửi ảnh/video): mô tả chi tiết bằng tiếng Anh cho ảnh photorealistic (tự tạo song song bằng `cx/gpt-image-2`). Không yêu cầu chữ/logo trong ảnh.
       - `pixabay_query`: từ khóa tiếng Anh tìm video/ảnh nền miễn phí từ Pixabay (dùng khi `{{VIDEO_FACTORY_DIR}}\.env` có `PIXABAY_API_KEY`).

2. **Báo tiến độ ngắn trước khi render**:
   - Gửi đúng 1 tin nhắn tiến độ bằng công cụ `message` trước khi chạy lệnh render.

3. **Duyệt bản dựng trước khi đưa vào hàng đợi render**:
   - Chạy `make_reel.py --script <script.json> --review-only`. Bước này tạo ảnh
     từ các `image_prompt` bằng `cx/gpt-image-2`, chuẩn bị clip cảnh, thoại và
     phụ đề, rồi ghi `review.json` để kiểm tra. Chọn một chủ thể, bảng màu và
     ánh sáng xuyên suốt. Thay đổi góc máy hoặc cỡ cảnh giữa các ảnh.
   - Xem từng cảnh và kiểm tra thời lượng, crop ảnh dọc, điểm cắt, vùng an toàn
     cho phụ đề, cách đọc và thời điểm hiển thị chữ. Sửa kịch bản nếu cần rồi
     chạy lại bước duyệt. Khi đạt, đưa job vào hàng đợi:

   ```powershell
   & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\job_queue.py" submit --payload "{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-<version>.json"
   ```
   Worker riêng xử lý từng job, lưu trạng thái bền vững và ghi log vào `{{VIDEO_FACTORY_DIR}}\logs`.

4. **Theo dõi job và gửi video kết quả qua Telegram**:
   - Dùng `job_queue.py status <job_id>` hoặc `job_queue.py list` để kiểm tra trạng thái.
   - Khi job `SUCCEEDED`, gửi file `outbound_video` trong JSON receipt qua Telegram.
   - Nếu job `FAILED`, dùng `job_queue.py retry <job_id>` sau khi đã xử lý nguyên nhân.

   Sau khi gửi thành công (có `messageId`), kết thúc lượt bằng `NO_REPLY`.

5. **Lưu Google Sheet hoặc đăng Facebook/YouTube sau khi được duyệt**:
   ```powershell
   & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 -m social.orchestrator --root "{{VIDEO_FACTORY_DIR}}" --platform facebook|youtube --video "<duong_dan_mp4>" --title "<tieu_de>" --caption "<caption>"
   ```
   - Cấu hình kênh đăng nằm tại `{{VIDEO_FACTORY_DIR}}\social_config.json`.
   - Chỉ đăng lên Facebook/YouTube sau khi người dùng yêu cầu hoặc đồng ý duyệt.

## Quy tắc bắt buộc
- **TUYỆT ĐỐI CẤM** dùng FFmpeg `drawtext`, `drawbox` hoặc `-vf subtitles` để dán chữ/sub đè lên MP4 cũ.
- Khi cần sửa chữ, đổi giọng, đổi ảnh hay làm lại: sửa file kịch bản JSON (tăng `version`) rồi chạy lại `make_reel.py`.
- Không in API key hay token ra tin nhắn hoặc log.
