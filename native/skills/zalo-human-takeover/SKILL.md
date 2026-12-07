---
name: zalo-human-takeover
description: "Tự động tạm dừng AI 20 phút ở hội thoại Zalo khi Chủ tài khoản thật trực tiếp nhắn tin từ điện thoại/máy tính, và quản lý danh sách người thân không tự động trả lời."
---

# Tự Động Nhường Lời Chủ Thật & Loại Trừ Người Thân (`zalo-human-takeover`)

Skill này tự động kích hoạt qua `zalo-addon.json` (`suite_feature: "human_takeover"`):

1. **Nhận diện thông minh Chủ thật đang chat**:
   - Phân biệt chính xác tin nhắn do **Chủ tài khoản gõ trên điện thoại/Zalo PC** với tin do **Bot tự gửi**.
   - Ngay khi Chủ thật nhắn vào cuộc trò chuyện nào, Bot tự động **tạm dừng 20 phút** ở đúng cuộc trò chuyện đó để không nhảy vào cướp lời.
   - Chủ có thể gõ nhanh ngay trong khung chat Zalo: `/tamdung 60` (nghỉ 60 phút), `/tatbot` (nghỉ 24 giờ), hoặc `/tieptuc` / `/batbot` (cho Bot hoạt động lại ngay).
2. **Danh sách người thân / VIP loại trừ (`excludedContacts`)**:
   - Khi Chủ sở hữu yêu cầu *"Đừng tự trả lời Zalo của Vợ / Mẹ / Sếp X"*, gọi tool `zalouser_manage_suite` với `action: "add_excluded_contact"`.
   - Kiểm tra hoặc điều chỉnh nhanh bằng lệnh `/zalopause` trong chat riêng với Bot.
