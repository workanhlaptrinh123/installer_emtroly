---
name: zalo-voice-stt
description: "Tự động tải và chuyển tin nhắn thoại Zalo (Voice Note) sang văn bản tiếng Việt miễn phí bằng Faster-Whisper cục bộ để AI hiểu và trả lời ngay."
---

# Nghe & Hiểu Tin Nhắn Thoại Zalo Miễn Phí (`zalo-voice-stt`)

Skill này tự động kích hoạt qua `zalo-addon.json` (`suite_feature: "voice_stt"`):

- Khi người dùng hoặc khách hàng gửi **tin nhắn thoại (Voice Note)** trên Zalo (`msgType: "chat.voice"`), hệ thống tự động tải luồng âm thanh tạm thời, chuyển đổi qua `ffmpeg` + `faster-whisper` tiếng Việt ngay trên máy (tự tận dụng môi trường Python Faster-Whisper sẵn có, không tốn phí API STT).
- Nội dung được chuyển thành `[Tin nhắn thoại Zalo]: <lời nói đã bóc băng>` trước khi gửi tới Trợ lý AI, sau đó xóa sạch tệp âm thanh tạm.
