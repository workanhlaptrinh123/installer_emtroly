---
name: cap-nhat-kho-skill-github
description: Kéo và đồng bộ trực tiếp toàn bộ kỹ năng mới nhất dành cho khách hàng từ kho GitHub chính thức nhuanlaptrinh/skills vào cả Em Trợ Lý (OpenClaw), Codex CLI và Antigravity IDE. Dùng ngay khi chủ sở hữu nhắn yêu cầu cập nhật kho skill, tải kỹ năng mới từ GitHub, đồng bộ skill mới hoặc gõ /updateskills trên Telegram hay Zalo.
---

# Cập Nhật Kho Skill Mới Nhất Từ GitHub (`nhuanlaptrinh/skills`)

## Khi nào kích hoạt
Sử dụng ngay kỹ năng này khi Chủ sở hữu (Owner) nhắn qua Telegram hoặc Zalo các yêu cầu tự nhiên như:
- *"Em ơi cập nhật kho skill mới nhất cho anh"*
- *"Kéo skill mới từ GitHub về máy đi em"*
- *"Đồng bộ lại bộ kỹ năng mới nhất"*
- Hoặc gửi lệnh `/updateskills`.

## Quy trình thực thi 1 lệnh (Đa nền tảng Windows, macOS, Linux)

1. Xác định thư mục gốc OpenClaw hiện tại từ biến môi trường `OPENCLAW_STATE_DIR` / `OPENCLAW_ROOT` (mặc định trên Windows là `%USERPROFILE%\openclaw`, trên macOS/Linux là `~/.openclaw`).
2. Thực thi trực tiếp bộ đồng bộ chuẩn đi kèm trợ lý (`apply_skill_pack.py`):

### Trên Windows (PowerShell):
```powershell
$ocRoot = if ($env:OPENCLAW_STATE_DIR) { $env:OPENCLAW_STATE_DIR } else { Join-Path $env:USERPROFILE 'openclaw' }
$pyExe = if (Test-Path "$ocRoot\installer-instance.json") { ((Get-Content "$ocRoot\installer-instance.json" -Raw | ConvertFrom-Json).python) } else { 'python' }
if (-not $pyExe -or -not (Test-Path $pyExe)) { $pyExe = 'python' }
& $pyExe -X utf8 "$ocRoot\apply_skill_pack.py" sync-github --openclaw-root "$ocRoot" --apply-all --json
```

### Trên macOS / Linux (Bash):
```bash
OC_ROOT="${OPENCLAW_STATE_DIR:-$HOME/.openclaw}"
python3 "$OC_ROOT/apply_skill_pack.py" sync-github --openclaw-root "$OC_ROOT" --apply-all --json
```

3. Đọc kết quả JSON trả về (`fetched_customer_skills`, `new_discovered_skills`, `skill_count`, `synced_at`) và báo cáo ngắn gọn, rõ ràng bằng tiếng Việt cho Chủ sở hữu:
   - Tổng số kỹ năng sạch đã cập nhật từ GitHub `nhuanlaptrinh/skills`.
   - Liệt kê tên các kỹ năng mới vừa được bổ sung (nếu `new_discovered_skills` không rỗng).
   - Xác nhận đã đồng bộ vào cả 3 môi trường: **Em Trợ Lý (Telegram/Zalo)**, **Codex CLI** và **Antigravity IDE** (dùng được ngay không cần khởi động lại máy).

## Nguyên tắc an toàn
- Chỉ gọi đúng `apply_skill_pack.py sync-github` (script tự động xác thực nguồn `nhuanlaptrinh/skills`, lọc bỏ toàn bộ skill nội bộ và loại bỏ tệp nhạy cảm).
- Không yêu cầu người dùng cài Git hay đăng nhập tài khoản GitHub.
