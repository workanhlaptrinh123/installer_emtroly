---
name: openclaw-zalouser-typing-fix
description: >-
  Vá lỗi bot Zalo Personal (zalouser) không hiện "đang gõ..." trên OpenClaw, áp
  linh hoạt nhiều phiên bản (dò file theo nội dung code). Dùng khi bot Zalo trả
  lời được nhưng không có "đang gõ", hoặc log spam `typing start failed ... No
  saved Zalo session for profile "default"`, thường sau nâng cấp (đã gặp ở
  2026.11.10).
---
# Vá "đang gõ" cho Zalo Personal (zalouser) — áp theo code, không theo phiên bản

Gói vá nằm ở thư mục `bundle/` cạnh file này (trên box dùng chung: `/home/box/agent-data/workflows/openclaw-zalouser-typing-fix/bundle/`; bản dự phòng ở `/workspace/skill-zalo-typing-fix/bundle/`). Công cụ **không tự restart gateway**; mọi bước restart phải được chủ sở hữu xác nhận.

## 1. Triệu chứng và nguyên nhân
- Bot nhận/gửi tin Zalo bình thường nhưng **không hiện "đang gõ..."**.
- Log gateway (`~/.openclaw/logs/openclaw-YYYY-MM-DD.log`, giờ UTC) lặp ~3 giây/lần khi bot đang xử lý:
  `zalouser typing start failed ... No saved Zalo session for profile "default"`.
- Phiên đăng nhập Zalo (SQLite `plugin_state_entries`, `plugin_id=zalouser`) vẫn tốt — không cần đăng nhập lại.

**Nguyên nhân gốc:** vòng giữ trạng thái gõ của core gọi `typing.start` của kênh **ngoài phạm vi AsyncLocalStorage của plugin**. Ở các bản mà cache phiên Zalo nằm trong store gắn với plugin (`getZaloSessionState()` → `createPluginRuntimeStore()`), lúc đó store trả về slot rỗng: không có API đang sống, `getZalouserRuntime()` ném lỗi, `ensureApi` nuốt lỗi và báo thành "No saved Zalo session". Các bản cũ hơn giữ cache ở biến module (`const apiByProfile = new Map()`), không phụ thuộc phạm vi nên **không bị lỗi này**.

## 2. Bản vá làm gì (tự đủ, không cần delivery-guard)
`bundle/zalouser_typing_patch.py` chỉ sửa **file định nghĩa `sendZaloTypingEvent`** (tên file có hash, đổi theo bản — tìm theo nội dung):
1. `startZaloListener()` (chạy trong phạm vi plugin) ghi nhớ state phiên vào biến module `__zaloTypingScopedState`.
2. `sendZaloTypingEvent()` được thay bằng bản dùng lại API **đang sống** từ state đã nhớ (`apiByProfile`; bỏ qua nếu listener đang ghi rõ `connected === false`), thêm hỗ trợ tùy chọn `getConnectedZalouserApi()` nếu bản vá/upstream khác cung cấp. **Không bao giờ đăng nhập lại**; không có API sống thì bỏ qua im lặng.
3. Văn bản hàm gốc được nhúng (base64) trong chú thích marker `/* zalouser-typing-fix v2 */` → `--revert` khôi phục **đúng từng byte**.

**Logic thích ứng phiên bản (không dùng số phiên bản/hash để quyết định):**
| Phát hiện trong code | Kết quả |
|---|---|
| Có marker `zalouser-typing-fix v2` hoặc marker cũ `zalo-typing-fix-20261127` | `SKIP-ALREADY` |
| File không dùng `getZaloSessionState(...)` (cache là biến module) | `SKIP-NOT_AFFECTED` |
| Thân `sendZaloTypingEvent` không còn đi qua `withZaloApi`/`ensureApi` | `SKIP-FIXED_UPSTREAM` |
| Dạng bị lỗi và mọi neo khớp đúng 1 lần (`sendZaloTypingEvent`, `startZaloListener`, lời gọi `getZaloSessionState`, dòng `const type = ...`, `apiByProfile`, `activeListeners`) | `PATCH` |
| Thiếu/trùng neo, cắt hàm không được, `startZaloListener` không gọi state… | `STOP` + chẩn đoán, **không ghi gì**, mã thoát 2 |

Hệ quả: các bản có tên hash khác, tên biến alias (`getZaloSessionState$1`), có/không có `normalizeZalouserCredentialProfile`, `state` dạng destructuring… đều được xử lý; còn dạng lạ hẳn thì dừng chứ không ép.

> Kiểm tra tĩnh chỉ cho biết build **có dạng** dễ bị lỗi. Triệu chứng thật vẫn phải xác nhận bằng log (mục 3). `SKIP-NOT_AFFECTED` mà log vẫn spam → xem mục 9.

## 3. Preflight (chỉ đọc)
`<C>` = tên container (bỏ `docker exec <C>` nếu OpenClaw chạy trên host).
```bash
hostname
docker exec <C> openclaw --version                      # chỉ để ghi nhận, KHÔNG phải điều kiện
docker exec -e HOME=/root <C> openclaw plugins inspect zalouser | grep -E 'Version|Install path'
docker exec <C> bash -c 'grep -c "No saved Zalo session" /root/.openclaw/logs/openclaw-$(date -u +%F).log'   # >0 = còn lỗi
cd bundle && ./install.sh --container <C> --check-only   # phân tích theo code, không đổi gì
```
Báo cáo `--check-only` ghi từng file: `WOULD-PATCH` / `SKIP-ALREADY` / `SKIP-NOT_AFFECTED` / `SKIP-FIXED_UPSTREAM` / `STOP`. Hash sha256 in ra chỉ để tham khảo.

## 4. Đưa gói lên VPS đích
```bash
scp -r bundle user@VPS:/root/zalo-typing-fix-bundle
```
Gói không chứa credential/cookie/token/state. Cần `python3` và `node` trong môi trường chạy. (Không chạy `reference-only-VPS3-specific/phase*.sh`.)

## 5. Áp bản vá
```bash
cd /root/zalo-typing-fix-bundle
./install.sh --container <C> --check-only     # 1) xem kết luận
./install.sh --container <C>                  # 2) áp
# OpenClaw chạy trực tiếp trên host / đang ở trong container: bỏ --container
# nhiều generation plugin: thêm --pkg <đường dẫn thư mục plugin đang chạy>
```
Installer: xác định thư mục plugin đang chạy (`openclaw plugins inspect zalouser` → "Install path"; dự phòng glob `npm/projects/openclaw-zalouser-*`, `extensions/zalouser*`, bundled core; **nhiều ứng viên mà không xác định được thì dừng và yêu cầu `--pkg`, không vá hàng loạt**) → phân tích → **backup** `*.bak-typingfix-<STAMP>` → vá → `node --check` (bản sao `.mjs` tạm, dùng được cả cho `.js`) → kiểm marker. Bất kỳ lỗi nào → tự khôi phục từ backup. Ghi lại `STAMP`.

Nếu kết quả là `STOP`: **dừng**, gửi nguyên văn chẩn đoán cho người bảo trì; không sửa tay cho "khớp", không ép.

### Tùy chọn: delivery-guard (không bắt buộc)
`--with-delivery-guard` áp thêm *text-delivery-guard port* (bỏ markdown, cắt ~1000 ký tự, retry, watchdog 180 s, mention/reply, 2 tool `zalouser_find_user_by_phone`, `zalouser_get_group_members`). Đây là thay đổi hành vi gửi tin và **chỉ viết cho `@openclaw/zalouser` 2026.11.10** (neo chính xác; `port.py` ghi nguyên tử, lệch là hủy và không ghi gì). Chỉ dùng khi chủ muốn đúng cấu hình VPS3; bản vá "đang gõ" **không cần** nó. Nếu có guard, bản vá tự dùng thêm `getConnectedZalouserApi`.

## 6. Restart gateway (BẮT BUỘC hỏi chủ trước)
Có hiệu lực sau khi restart (ngắt Zalo vài giây). Chỉ chạy khi chủ đồng ý rõ ràng:
```bash
docker exec <C> supervisorctl restart openclaw-gateway     # hoặc: openclaw gateway restart
```
Đợi ~30–60 giây để listener Zalo kết nối lại.

## 7. Kiểm tra sau khi vá
1. Số dòng `No saved Zalo session` (log hôm nay, UTC) không tăng sau thời điểm restart; không còn `typing start failed`.
2. Trên Zalo nhắn bot một câu hỏi thật → thấy "đang gõ..." khi bot xử lý (log không ghi khi typing thành công, phải nhìn trên Zalo).
3. Gửi vẫn bình thường (tin đến máy người nhận; nếu dùng guard: log `part_confirmed`).
4. `docker exec -e HOME=/root <C> openclaw channels status --probe` vẫn báo Zalo connected.

## 8. Rollback
```bash
./install.sh --container <C> --rollback            # liệt kê STAMP
./install.sh --container <C> --rollback <STAMP>    # khôi phục mọi file đã backup (kể cả delivery-guard nếu có dùng)
./install.sh --container <C> --rollback-typing     # chỉ gỡ bản vá typing (khôi phục byte-exact hàm gốc)
```
Rollback xong cũng phải restart gateway (hỏi chủ).

## 9. Không áp được / vẫn lỗi
- `STOP`: cấu trúc code khác dự kiến. Gửi chẩn đoán + tên file/phiên bản; người bảo trì chỉnh `zalouser_typing_patch.py` (neo trong `analyse()`) rồi chạy `tests/run_tests.sh` trước khi dùng.
- `SKIP-NOT_AFFECTED`/`SKIP-FIXED_UPSTREAM` nhưng log vẫn spam "No saved Zalo session": nguyên nhân khác (ví dụ mất credential thật — kiểm tra bảng `plugin_state_entries`, đăng nhập lại QR theo hướng dẫn riêng). Không dùng bản vá này để che lỗi đăng nhập thật.
- Nâng cấp/cài lại plugin tạo generation mới → mất bản vá; chạy lại `--check-only` rồi áp lại. Không vá các generation cũ/backup.
- Trước khi dùng cho một họ phiên bản mới: chạy `bundle/tests/run_tests.sh` (kiểm hành vi: typing gửi được khi gọi ngoài phạm vi, không đăng nhập lại, bỏ qua khi không có API sống, idempotent, revert đúng byte, dừng đúng khi neo sai).
- Không bao giờ in/ghi cookie, imei, token; không sửa `openclaw.json` hay SQLite khi vá.
