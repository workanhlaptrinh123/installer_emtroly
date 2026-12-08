# Chống Tràn Cửa Sổ Ngữ Cảnh Cho Codex (Client, Isolated Profile & Server — Windows / macOS / Linux)

Khắc phục triệt để lỗi tràn cửa sổ ngữ cảnh `[400]: ... [input_too_large] The prompt is too long for this model's context window` (`context_length_exceeded`, `Failed to start sampling`) và đồng bộ ngưỡng tự động nén (`auto-compact`) an toàn cho Codex Extension, Codex Desktop và Codex CLI trên cả máy khách, profile cô lập (`CODEX_HOME`) lẫn máy chủ Remote-SSH.

## Cơ Chế Gây Lỗi Cần Nắm

1. **Bước nhảy token vượt trần trước khi kịp nén**: Catalog mặc định (`models_cache.json`) thường đặt `effective_context_window_percent = 95` (ví dụ `475.000 / 500.000` cho dòng `gpt-6.2-sol` / `GPT-6.1-terra`, hoặc `258.400 / 272.000` cho dòng `gpt-6.2-astra`) và chỉ kiểm tra tổng token từ lượt trả lời *trước đó*. Nếu chưa khóa `model_auto_compact_token_limit` đủ thấp và chưa giới hạn `tool_output_token_limit`, một lượt gửi kèm ảnh độ phân giải gốc (`supports_image_detail_original = true`) hoặc đọc nhiều file lớn sẽ vọt thẳng qua trần cứng `500.000` / `272.000` trước khi model bắt đầu sampling.
2. **Tách biệt cấu hình Máy khách, Isolated Profile và Máy chủ**:
   - Mở Antigravity / VS Code / Codex Desktop ở máy cá nhân qua launcher cô lập $\rightarrow$ đọc `$CODEX_HOME/config.toml` của profile đó (hoặc `~/.codex/config.toml` nếu chạy mặc định).
   - Kết nối **Remote-SSH** từ Antigravity / VS Code vào máy chủ VPS $\rightarrow$ Extension Host chạy trên VPS nên đọc `~/.codex/config.toml` (hoặc `$CODEX_HOME/config.toml`) trên **máy chủ** (độc lập hoàn toàn với máy khách).
3. **Kẹt lặp vô tận (Deadlock)**: Lỗi HTTP `400` bị chặn ở cổng API trước khi model đọc tin nhắn. Gõ tiếp *"sửa lỗi và làm tiếp"* ở cuối luồng chat chỉ nối thêm token vào lịch sử đã tràn làm lỗi lặp lại.

## Nguyên Tắc An Toàn Bắt Buộc

- Không đọc, không in và không chỉnh sửa `auth.json`, API key, bearer token, MCP secret hay `base_url` hiện có.
- Các khóa `model_context_window`, `model_auto_compact_token_limit`, `tool_output_token_limit`, `project_doc_max_bytes` bắt buộc nằm ở **đầu file `config.toml`** (trước mọi thẻ `[section]`). Luôn dùng `scripts/apply_codex_context_guard.py` để ghi nguyên tử và kiểm tra toàn vẹn TOML, tuyệt đối không dùng `echo >> config.toml` (sẽ làm khóa bị chèn nhầm vào section cuối file).
- Luôn chạy `--dry-run` để kiểm tra trước khi chạy `--apply`, trừ khi người dùng đã yêu cầu áp dụng trực tiếp.

---

## Quy Trình Thực Hiện

### Bước 1: Gỡ Kẹt Luồng Hội Thoại Đang Bị Lỗi `[400] input_too_large`

Nếu người dùng đang có một thread bị kẹt lỗi `[400]`:
1. Hướng dẫn người dùng **không gõ thêm tin nhắn mới ở cuối luồng**.
2. Kéo lên tin nhắn ngay trước lỗi `[400]` đầu tiên (thường là tin nhắn đính kèm ảnh lớn hoặc yêu cầu đọc file nặng), chọn **Edit / Revert (Sửa / Quay lại mốc này)** để cắt bỏ phần lịch sử vượt trần.
3. Gửi lệnh `/compact` trong ô chat để nén gọn ngữ cảnh xuống mức an toàn trước khi gửi lại ảnh hoặc yêu cầu tiếp theo.
4. Trường hợp toàn bộ phần đầu cuộc trò chuyện đã sát trần không thể gọi `/compact`, mở **New Thread (Trò chuyện mới)** và trỏ trực tiếp tới các file đang làm dở trong workspace.

### Bước 2: Khóa Ngưỡng Chống Tràn Trên Máy Khách, Isolated Profile & Máy Chủ

Chọn preset phù hợp (mặc định luôn ưu tiên `universal`):

| Preset | `model_context_window` | `model_auto_compact_token_limit` | `tool_output_token_limit` | `project_doc_max_bytes` | Khi nào dùng |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `universal` *(mặc định)* | `272000` | `180000` | `10000` | `65536` | An toàn tuyệt đối cho **mọi model Token Codex** (chuyển đổi tự do giữa `gpt-6.2-sol` 500k, `GPT-6.1-terra` 500k và `gpt-6.2-astra` 272k mà không bao giờ tràn). |
| `high-500k` | `400000` | `240000` | `12000` | `65536` | Chỉ dùng khi cố định hoàn toàn trên các model có trần $\ge 500.000$ tokens (`gpt-6.2-sol` / `GPT-6.1-terra`). |

Đặt biến trỏ tới script trong thư mục skill `cau-hinh-alt-codex` (`<skill-dir>/scripts/apply_codex_context_guard.py`) và chạy theo hệ điều hành:

#### 1. Cho một Isolated Profile cụ thể (`CODEX_HOME`)

```bash
# Kiểm tra dry-run cho một isolated profile cụ thể
python3 "<skill-dir>/scripts/apply_codex_context_guard.py" --config "$PROFILE_HOME/config.toml" --dry-run

# Áp dụng (tự tạo bản sao lưu config.toml.bak-*)
python3 "<skill-dir>/scripts/apply_codex_context_guard.py" --config "$PROFILE_HOME/config.toml" --apply
```

#### 2. Trên Windows (PowerShell — Máy khách hoặc Windows Server)

```powershell
# Kiểm tra hiện trạng profile hiện tại (dry-run)
python "<skill-dir>\scripts\apply_codex_context_guard.py" --dry-run

# Áp dụng cho mọi user (.codex) và mọi isolated profile (codex-profiles\*\.codex) trên máy
python "<skill-dir>\scripts\apply_codex_context_guard.py" --all-users --apply
```

#### 3. Trên macOS & Linux (Bash / Zsh — Máy khách hoặc chạy trực tiếp trên VPS)

```bash
# Kiểm tra hiện trạng cho user hiện tại
python3 "<skill-dir>/scripts/apply_codex_context_guard.py" --dry-run

# Áp dụng cho user hiện tại
python3 "<skill-dir>/scripts/apply_codex_context_guard.py" --apply

# Trên máy chủ Linux/macOS có nhiều user hoặc nhiều isolated profile (/root/.codex, /home/*/.codex, codex-profiles/*/.codex):
python3 "<skill-dir>/scripts/apply_codex_context_guard.py" --all-users --apply
```

#### 4. Đồng bộ đồng thời cả Máy khách lẫn nhiều Máy chủ VPS qua OpenSSH (Từ Windows / macOS / Linux)

Script hỗ trợ truyền trực tiếp qua `ssh` mà không cần copy file thủ công lên máy chủ:

```bash
# Kiểm tra đồng loạt cả máy khách hiện tại + các máy chủ Linux/macOS trong ~/.ssh/config
python "<skill-dir>/scripts/apply_codex_context_guard.py" --include-local --ssh user@your-vps --all-users --dry-run

# Áp dụng đồng loạt sau khi xác nhận dry-run
python "<skill-dir>/scripts/apply_codex_context_guard.py" --include-local --ssh user@your-vps --all-users --apply
```

*(Nếu máy chủ SSH đích chạy Windows OpenSSH Server, thêm cờ `--remote-os windows`; nếu SSH dùng cổng riêng không khai báo trong `~/.ssh/config`, thêm `--ssh-port <port>`).*

### Bước 3: Nạp Lại Cấu Hình & Nghiệm Thu

1. **Trong Antigravity IDE / VS Code** (thực hiện trên cả cửa sổ Local lẫn cửa sổ Remote-SSH):
   - Nhấn `Ctrl + Shift + P` (trên macOS nhấn `Cmd + Shift + P`) $\rightarrow$ chạy **`Developer: Reload Window`** (hoặc **`Developer: Restart Extension Host`**) để tiến trình `codex app-server` nạp `config.toml` mới.
   - Nếu sau khi reload xuất hiện thông báo *"This is open in another app. Close it there to continue here."*, xử lý dọn writer lock mồ côi trong `~/.codex/thread-writer-locks/` theo quy trình của skill `fix-codex-antigravity-extension`.
2. **Trong Codex Desktop hoặc Codex CLI**:
   - Đóng hoàn toàn và mở lại ứng dụng Codex Desktop (hoặc mở lại qua launcher cô lập), hoặc mở phiên CLI mới.
3. **Nghiệm thu**:
   - Chạy lại script với `--dry-run` (hoặc `--json`) và xác nhận trạng thái báo `ĐÃ CHUẨN (KHÔNG ĐỔI)` (`"changed": false`) trên cả máy khách, isolated profile lẫn máy chủ.
