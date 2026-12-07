---
name: zalo-watchdog-and-rotation
description: "Tự động kiểm tra và khôi phục kết nối Zalo sau khi máy tính Sleep/Wake hoặc đổi Wi-Fi, đồng thời tự xoay gọn phiên chat Zalo vượt ngưỡng 70.000 token."
---

# Canh Gác Kết Nối Zalo & Xoay Ngữ Cảnh 70k Token (`zalo-watchdog-and-rotation`)

Skill này tự động kích hoạt qua `zalo-addon.json` (`suite_feature: "watchdog_and_rotation"`):

1. **Tự phục hồi sau Sleep / Wake**: Theo dõi bước nhảy đồng hồ hệ thống (`> 95s` trên chu kỳ `45s`) khi laptop gập máy hoặc ngủ đông để kiểm tra sức khỏe phiên `zca-js` và kích hoạt kết nối lại khi WebSocket bị treo ngầm.
2. **Xoay ngữ cảnh chống đơ 70k Token**: Tự động quét các tệp lịch sử phiên Zalo (`.jsonl` > `390 KB`, đang nghỉ `>= 45s`), sao lưu bản đầy đủ sang `.rotated-<timestamp>.jsonl` và giữ lại 15 lượt hội thoại gần nhất để Bot luôn phản hồi nhanh, không bị lỗi tràn ngữ cảnh.
