---
name: zalo-auto-bind-owner
description: "Tự động phát hiện Zalo UID của chủ tài khoản ngay khi quét mã QR đăng nhập Zalo xong và cấp đủ 5 lớp quyền Owner trong openclaw.json."
---

# Tự Nhận Diện & Cấp Quyền Owner Zalo (`zalo-auto-bind-owner`)

Skill này tự động kích hoạt qua `zalo-addon.json` (`suite_feature: "auto_bind_owner"`):

- Ngay khi người dùng quét mã QR đăng nhập Zalo xong (hoặc khi phiên Zalo kết nối lại), hệ thống tự động đọc `ownUserId` từ phiên `zca-js` và kiểm tra `openclaw.json`.
- Nếu `zalouser:<ownUserId>` chưa có trong `commands.ownerAllowFrom`, hệ thống tự động sao lưu `openclaw.json` và bổ sung đủ 5 lớp phân quyền Owner (`commands.ownerAllowFrom`, `allowFrom`, `toolsBySender`, `tools.elevated.allowFrom.zalouser`, `approvals`) mà người dùng không phải tìm Zalo UID thủ công.
