# V6 modules

V6 separates the member runtime into a stable core, default core modules and
optional modules. Every module is versioned and must contain a `module.json`.

Core modules are selected by `profiles/basic-assistant-full.json` and are
installed from the image without downloading dependencies during member
provisioning. Optional modules are selected per member through the member
settings file or a profile.

The standalone Windows EXE uses `profiles/installer-basic.json`: it installs
only the OpenClaw core, Telegram Full Exec/media delivery, Zalo QR, image
generation and basic Office document skills. Antigravity and the private Codex
Extension remain a separate installer step; advanced OpenClaw modules can be
added later through the local module manager.

Zalo Personal (`zalo-personal`) is selectable in both new-install and member
module-update forms. Selecting it on a new VPS install also enables Zalo
onboarding. For an existing VPS, select the member and this module; the updater
backs up its configuration, installs/enables the plugin and waits for QR login.
Choose a verified Telegram owner to receive the QR through the member's own
bot, not the installer bot. Updates appear in Recent Jobs and Telegram status
buttons. Telegram tokens, provider keys and the existing member are reused;
no reinstall or credential copy from another member is needed. The default
profile may include Zalo skill files without activating a Zalo account.

Modules contain clean code, skills, scripts and service templates only. Native
local installations use the same catalog through `native/module-manager.py`,
`native/module-manager.sh` and `native/module-manager.ps1`; Docker keeps using
the container-side `member-module`. Both managers write per-member state and
never share credentials.

Modules contain clean code, skills, scripts and service templates only. They
must never contain credentials, tokens, cookies, browser profiles, sessions,
databases, logs, generated media or customer history. The native skill mapping
used by local installations is stored in `native/module-skills.json`.


## Kho skill Zalo Personal

Catalog `native/skills/core-openclaw-zalo/github-skills.json` giữ link GitHub
gốc, commit đã duyệt và quy tắc sử dụng cho từng skill. Trên Windows, mở
**Kho skill Zalo** từ màn hình QR để xem commit trong bộ cài và mở nguồn gốc.
Các bản cài dùng payload đi kèm, kể cả khi repo nguồn có thay đổi.

Để cập nhật, sửa tại repo gốc, chuyển nội dung đã duyệt vào thư mục tương ứng
trong `native/skills/`, cập nhật commit trong catalog, tăng phiên bản các module
Zalo liên quan rồi phát hành. Bản quản lý module dùng catalog đi kèm bộ cài
hoặc payload cập nhật. Với skill typing, chỉ đóng gói bản vá thích ứng hiện
hành. Quy tắc gửi tệp dùng đường dẫn của workspace thay cho đường dẫn riêng
trong hướng dẫn gốc.

Bản cài native kiểm tra plugin đang hoạt động để xác định có cần xem xét bản
vá typing. Vận hành xác nhận lỗi qua log trước khi vá và xác nhận riêng bước
khởi động lại Gateway. Xoay phiên 70k chạy qua onboarding VPS Docker sau
dry-run thành công. Cả hai gói Zalo cài quy tắc xử lý Zalo trong `AGENTS.md`.
