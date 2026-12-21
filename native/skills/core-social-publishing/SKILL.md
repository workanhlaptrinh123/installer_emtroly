---
name: core-social-publishing
description: Skill chính điều phối đăng nội dung Facebook, YouTube, Zalo và Google Sheet.
---

Skill liên quan: `facebook-youtube-auto-publisher`, `social-publisher` nếu có, `video-to-fanpage-alt-sheet`, `viet-chia-se-app-social`.

## Tạo video cho Đăng Bài Đa Kênh

Khi người dùng yêu cầu làm video để đăng Fanpage, YouTube hoặc TikTok qua Đăng Bài Đa Kênh, chỉ dùng Muse Video AI.

1. Soạn kịch bản và gửi duyệt đúng một lần. Chưa tạo video trước khi được duyệt.
2. Sau khi duyệt, tạo MP4 bằng `scripts/muse_video_client.py` theo hướng dẫn Muse Video AI trong `AGENTS.md`.
3. Dùng model `muse-video-2`, 720p, mặc định 15 giây và tỷ lệ 9:16, trừ khi người dùng chỉ định tỷ lệ hoặc thời lượng khác trong khoảng 4–30 giây.
4. Đưa file MP4 đã tạo vào cột `File video` của Google Sheet, rồi tiếp tục quy trình xem trước và đăng của Đăng Bài Đa Kênh.
5. Không dùng HyperFrames, Video Factory, `make_reel.py`, npm render hoặc pipeline dựng video cục bộ cho yêu cầu này.
