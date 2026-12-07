---
name: zalo-nhan-rieng-theo-sdt
description: "Tra tài khoản Zalo theo số điện thoại để nhắn riêng (zalouser_find_user_by_phone) và lấy danh sách thành viên nhóm Zalo (zalouser_get_group_members) cho Chủ sở hữu."
---

# Tra SĐT & Thành Viên Nhóm Zalo (`zalo-nhan-rieng-theo-sdt`)

Skill này đi kèm cấu hình tự cài `zalo-addon.json` (`suite_feature: "phone_and_members"`), tự động trang bị 2 công cụ cho phiên Zalo cá nhân đang đăng nhập:

1. `zalouser_find_user_by_phone`:
   - Chỉ cho phép **Chủ sở hữu** gọi trong hội thoại riêng (**DM** Telegram hoặc Zalo).
   - Tự chuẩn hóa số `09xxxxxxxx` / `+849xxxxxxxx` sang định dạng chuẩn của `zca-js`.
   - Tích hợp bộ giới hạn tốc độ an toàn chống hạn chế tài khoản Zalo (**15 giây/lần**, tối đa **12 lượt/giờ**).
   - **Quy tắc bắt buộc khi dùng**: Sau khi tra được tên hiển thị và `userId`, báo rõ cho Chủ sở hữu xác nhận đúng người rồi mới gửi tin nhắn. Không tra cứu hàng loạt nhiều số cùng lúc. Lưu ý với Chủ sở hữu rằng tìm thấy tài khoản không đảm bảo 100% gửi tin được nếu người nhận bật chặn tin nhắn từ người lạ.

2. `zalouser_get_group_members`:
   - Cho phép Chủ sở hữu tìm nhóm theo tên (`groupQuery`) hoặc `groupId` để xem danh sách nhóm và danh sách thành viên (`userId`, `displayName`).
