# Chuẩn Hóa Mã Lỗi Tràn Context Trên Máy Chủ Gateway / Proxy (9Router / Custom Router)

Tài liệu này chỉ áp dụng khi người dùng tự vận hành máy chủ AI Gateway / Reverse Proxy (như 9Router hoặc OpenAI-compatible Responses/Chat router) đứng trước model backend và muốn Codex nhận diện chính xác trạng thái tràn ngữ cảnh ở tầng giao thức.

## 1. Nguyên Nhân Codex Không Tự Nhận Diện `ContextWindowExceeded` Qua Custom Proxy

Khi dùng `wire_api = "responses"` hoặc `chat/completions`, `codex_core` phân loại lỗi tràn cửa sổ ngữ cảnh dựa trên cấu trúc JSON chuẩn của OpenAI:

```json
{
  "error": {
    "message": "Your input exceeds the context window of this model. Please adjust your input and try again.",
    "type": "invalid_request_error",
    "param": "input",
    "code": "context_length_exceeded"
  }
}
```

Nhiều upstream/proxy nội bộ trả về HTTP `400` theo định dạng khác, ví dụ:

```json
{
  "code": "invalid-argument",
  "error": "Failed to start sampling: [input_too_large] The prompt is too long for this model's context window (515324 tokens > 500000 tokens)"
}
```

Vì thiếu đối tượng `error.code = "context_length_exceeded"`, Codex coi đây là lỗi `400 Bad Request` chung (`[400]: ...`) thay vì sự kiện `ContextWindowExceeded`.

## 2. Quy Tắc Map Lỗi Trên Server Gateway

Trong middleware xử lý lỗi upstream của Gateway (Node.js / Python / Go), trước khi trả HTTP `400` về cho Codex client:

1. Kiểm tra nếu HTTP status là `400` (hoặc `413`) và chuỗi thông báo lỗi khớp một trong các mẫu không phân biệt hoa thường:
   - `input_too_large`
   - `context_length_exceeded`
   - `prompt is too long`
   - `exceeds the context window`
   - `maximum context length`
2. Giữ nguyên thông điệp gốc (để dễ đọc số token thực tế như `515324 tokens > 500000 tokens`), nhưng bọc lại theo đúng schema chuẩn OpenAI với HTTP `400`:

```javascript
function normalizeContextOverflowError(status, rawBody) {
  if (status !== 400 && status !== 413) return null;
  const text = typeof rawBody === "string" ? rawBody : JSON.stringify(rawBody || {});
  const isOverflow = /input_too_large|context_length_exceeded|prompt is too long|exceeds the context window|maximum context length/i.test(text);
  if (!isOverflow) return null;

  let message = text;
  if (rawBody && typeof rawBody === "object") {
    message =
      (typeof rawBody.error === "string" && rawBody.error) ||
      (rawBody.error && typeof rawBody.error.message === "string" && rawBody.error.message) ||
      (typeof rawBody.message === "string" && rawBody.message) ||
      text;
  }

  return {
    status: 400,
    body: {
      error: {
        message,
        type: "invalid_request_error",
        param: "input",
        code: "context_length_exceeded",
      },
    },
  };
}
```

## 3. Lưu Ý Quan Trọng

- Việc chuẩn hóa mã lỗi trên Gateway là **lớp bảo vệ bổ trợ** giúp Codex hiển thị và phân loại đúng lỗi tràn ngữ cảnh khi có một request đơn lẻ vượt trần.
- **Giải pháp gốc bắt buộc** vẫn là khóa `model_context_window`, `model_auto_compact_token_limit`, `tool_output_token_limit` và `project_doc_max_bytes` trong `config.toml` trên cả máy khách, isolated profile lẫn máy chủ bằng `scripts/apply_codex_context_guard.py`, để `run_auto_compact` luôn nén hội thoại từ sớm (180k–240k tokens) và không bao giờ chạm tới trần 500k/272k của upstream.
