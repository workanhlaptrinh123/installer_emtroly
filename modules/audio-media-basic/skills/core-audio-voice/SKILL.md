---
name: core-audio-voice
description: Điều phối TTS, STT, MagicVoice, RVC và xử lý giọng nói.
---

Đây là skill chính (entry point). Dùng nó để chọn và điều phối các skill chuyên biệt bên dưới; không tạo workflow trùng lặp khi skill phụ đã có hướng dẫn chi tiết.

Skill liên quan: magicvoice-direct-audio, shared-local-stt-service, openclaw-shared-voice-stt, zalo-voice-transcription, rvc-metal-rock-voice-changer, rvc-video-voice-changer, cai-dat-audio-local-openclaw

Giữ nguyên nguyên tắc an toàn của project và đọc AGENTS.md, Second AI Brain, checklist production trước khi thay đổi hệ thống.

## Giọng đọc mặc định EmTroLy

Dùng **Piper Quang Huy** cho tạo file giọng đọc, voice note và lời đọc video,
trừ khi người dùng yêu cầu giọng khác. Xưởng Video AI tự chọn
`piper-quang-huy`. Khi tạo audio riêng, ghi nội dung cần đọc vào file UTF-8 và
chạy helper đi kèm skill từ thư mục workspace:

```text
python skills/core-audio-voice/scripts/piper_voice.py --text-file <text.txt> --output <output.wav> --state-dir <openclaw-state-dir>
```

Chọn đúng state directory của instance hiện tại. Lượt đầu tải model đã ghim
commit, kiểm tra SHA-256 và chuẩn bị Piper. Lượt sau dùng lại cache model.
Nếu lỗi tổng hợp, báo lỗi cụ thể để xử lý. Chỉ dùng giọng thay thế nếu người
dùng chọn. Khi bàn giao audio, áp dụng quy tắc gửi tệp của kênh hiện tại.
