---
name: xuong-video-ai-pro
description: >-
  Công thức chuẩn Editor Pro để sản xuất video ngắn 9:16/16:9/1:1 Full HD bằng Video Ngắn AI
  (video-factory-member / HyperFrames 0.9.106 / Piper Quang Huy / cx/gpt-image-2) khi nhận lệnh
  trực tiếp hoặc qua OpenClaw Telegram. Kích hoạt khi người dùng yêu cầu tạo video AI từ Video
  Ngắn AI (Xưởng Video AI), dùng skill tao-video-reel, hoặc tái sử dụng phong cách video demo lợi ích AI.
---

# Video Ngắn AI — Công Thức Chuẩn Editor Pro (`xuong-video-ai-pro`)

Skill này lưu giữ công thức chuẩn đã kiểm chứng thực tế để tạo video ngắn sắc nét, đồng nhất nhân vật, chuẩn thời lượng và âm thanh phát sóng bằng module **Video Ngắn AI** (`modules/video-factory-member`) trên mọi máy tính.

## 1. Cấu Hình Bắt Buộc Trong Kịch Bản JSON

Mọi kịch bản xuất ra `{{VIDEO_FACTORY_DIR}}/scripts_in/<job_id>-<version>.json` mặc định bật trọn bộ tính năng Pro (tham khảo file mẫu [script-20s-template.json](./examples/script-20s-template.json)):

- `engine`: `"pro"` (sử dụng **HyperFrames 0.9.106** + `GSAP` + font `BeVietnamPro` + phụ đề highlight từng từ).
- `voice`: `"piper-quang-huy"`, `rate`: `"-3%"` đến `"+0%"` (nhịp đọc điềm đạm, rõ tròn vành tiếng Việt).
- `aspect_ratio`: `"9:16"` (`1080x1920` mặc định), `"16:9"` (`1920x1080`) hoặc `"1:1"` (`1080x1080`).
- `tag`: Nhãn nổi phía trên hook mở đầu, viết hoa ngắn gọn (`2–4 từ`, ví dụ `"TIÊU ĐIỂM A.I"`, `"MẸO TỰ ĐỘNG HÓA"`).
- `show_chapters`: `true` (hiển thị bộ đếm cảnh `01/05`..`05/05` góc trên phải).
- `bgm`: `true` (nhạc nền ambient tự động **auto-ducking** hạ âm khi giọng đọc cất lên).
- `sfx`: `true` (`pop` mở đầu + `whoosh` chuyển cảnh nhẹ).
- `quality`: `"looks"` (CRF 16 sắc nét, dung lượng ~15–25 MB an toàn dưới trần 50 MB của Telegram).
- **Logo thương hiệu**: Giữ nguyên thiết lập trong `{{VIDEO_FACTORY_DIR}}/config/brand.json` (nếu người dùng đã bật logo thương hiệu `enabled: true` thì tự gắn logo bo góc không kéo méo tỷ lệ; nếu chưa bật thì để khung hình thoáng sạch).

## 2. Nhịp Điệu Đồ Họa & Đồng Nhất Nhân Vật (5 Cảnh = ~20 Giây)

1. **Chia nhịp ~4 giây/cảnh** (với video 20 giây dùng đúng **5 cảnh**; video 15 giây dùng **4 cảnh**; video 30 giây dùng **7–8 cảnh**):
   - **Cảnh 1 (Hook 0–4s)**: Có trường `text` (`<= 8 từ`) nêu trực diện nỗi đau/lợi ích cốt lõi; `transition: "zoom_cut"`, `motion: "zoom_in"`. Không đặt `stat` hay `lower_third` ở Cảnh 1.
   - **Cảnh 2 (~4–8s)**: Lợi ích #1 + thẻ KPI `stat` góc trên phải (ví dụ `{"value": "3x", "label": "Tốc độ xử lý"}`); `transition: "slide_left"`, `motion: "pan_right"`.
   - **Cảnh 3 (~8–12s)**: Lợi ích #2 + thẻ `lower_third` góc dưới trái (`title` + `subtitle` ngắn); `transition: "slide_up"`, `motion: "zoom_out"`.
   - **Cảnh 4 (~12–16s)**: Lợi ích #3 + thẻ KPI `stat` góc trên phải (ví dụ `{"value": "80%", "label": "Giảm việc lặp lại"}`); `transition: "fade"`, `motion: "pan_left"`.
   - **Cảnh 5 (~16–20s)**: Kêu gọi hành động + thẻ `lower_third` góc dưới trái; `transition: "zoom_cut"`, `motion: "zoom_in"`.
2. **Ưu tiên số 1 Video tự quay & Đồng nhất nhân vật AI (`Character & Lighting Continuity`)**:
   - Nếu người dùng gửi kèm hoặc vừa gửi video tự quay trên Telegram: **bắt buộc ưu tiên số 1 dùng `source_videos`**, **giữ nguyên 100% độ sáng tự nhiên của video thật như bình thường (tuyệt đối KHÔNG làm tối màu video tự quay)**, lọc ồn `-16 LUFS` và phụ đề Karaoke từng từ.
   - Khi tạo hình minh họa AI (cả 5 `image_prompt` tiếng Anh cho `cx/gpt-image-2`): giữ **cùng 1 nhân vật Việt Nam cụ thể + cùng trang phục + cùng bảng màu ánh sáng** xuyên suốt mọi cảnh.
   - Thay đổi cỡ cảnh giữa các cảnh liên tiếp: `Medium close-up` → `Over-the-shoulder` → `Wide medium shot` → `Medium two-shot` → `Hero portrait golden hour`.
   - Không bao giờ yêu cầu vẽ chữ, biển hiệu hay watermark trong `image_prompt`.
3. **Từ điển phát âm (`config/pronunciation.json`)**:
   - Viết chuẩn từ viết tắt (`AI`, `ChatGPT`, `API`, `KPI`) trong `voice` để bộ tiền xử lý tự đọc tiếng Việt tự nhiên (`"AI" → "ây ai"`) đồng thời khôi phục chữ viết tắt chuẩn trên phụ đề highlight từng từ.

## 3. Quy Trình Duyệt 1 Lần & Canh Chuẩn Thời Lượng (Tận Dụng Cache SHA-256)

- **Công thức ước lượng lời thoại**: Giọng `piper-quang-huy` ở `rate: "-3%"` đọc trung bình **4.6 – 4.8 tiếng (từ đơn tiếng Việt) mỗi giây** → Video **20 giây** cần khoảng **85 – 95 tiếng** chia đều 5 câu (~17–19 tiếng/cảnh).
- **Lượt 1 — Gửi bản nháp (`--draft-only`) duyệt đúng 1 lần**:
  ```powershell
  & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\make_reel.py" --script "{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-v1.json" --draft-only
  ```
- **Lượt 2 — Sau khi người dùng đồng ý duyệt, chạy `--approved --review-only` rồi xuất MP4**:
  ```powershell
  & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\make_reel.py" --script "{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-v1.json" --approved --review-only
  ```
  Kiểm tra trường `duration` trả về. Nếu lệch thời lượng mục tiêu quá `±2.0s`, tạo bản `v2` (`"approved": true`) điều chỉnh độ dài câu `voice` hoặc `rate` nhưng **giữ nguyên 100% chuỗi `image_prompt`** để tái sử dụng toàn bộ ảnh AI trong `.cache/images/`, sau đó đưa vào hàng đợi bền vững:
  ```powershell
  & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\job_queue.py" submit --approved --state-dir "{{OPENCLAW_STATE_DIR}}" --payload "{{VIDEO_FACTORY_DIR}}\scripts_in\<job_id>-v2.json"
  & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\worker.py" --state-dir "{{OPENCLAW_STATE_DIR}}" --once
  & "{{VIDEO_FACTORY_DIR}}\.venv\Scripts\python.exe" -X utf8 "{{VIDEO_FACTORY_DIR}}\job_queue.py" status "<job_id>" --state-dir "{{OPENCLAW_STATE_DIR}}"
  ```

## 4. Checklist Kiểm Định Trước Khi Giao Qua Telegram

1. `status == "SUCCEEDED"` và `engine_used == "pro"` trong receipt JSON.
2. Trích khung hình đại diện kiểm tra: logo (nếu bật) không méo, badge `01/05` góc phải rõ, `stat` / `lower_third` và phụ đề nằm gọn trong vùng an toàn, không cắt dấu tiếng Việt.
3. Âm lượng chuẩn (`volumedetect`): `mean_volume` khoảng `-18 dB` đến `-14 dB`, `max_volume <= -0.5 dB` (không rè vỡ).
4. Gửi đúng đường dẫn `outbound_video` (`{{OPENCLAW_STATE_DIR}}/media/outbound/<slug>.mp4`), nhận `messageId` rồi kết thúc lượt bằng `NO_REPLY`. Tuyệt đối không dùng FFmpeg `drawtext` / `-vf subtitles` đè lên MP4 đã xuất.
