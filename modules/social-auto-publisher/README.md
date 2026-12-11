# Đăng Bài Đa Kênh

Ứng dụng dùng OAuth để kết nối Facebook Fanpage, Google Sheet, YouTube và
TikTok. Mỗi nền tảng hoạt động độc lập: chỉ cần điền nhóm key của nền tảng sẽ
dùng, không bắt buộc điền đủ cả ba nhóm.

## Key cần điền

Trên Windows, bốn ô dùng để tạo Google Sheet và kết nối Fanpage, YouTube nằm
ngay trên nút **Lưu và kết nối kênh**. Nút lưu các giá trị đã nhập rồi mở cửa
sổ để cấp quyền Facebook và Google riêng. Sau khi lưu Sheet, bấm **Mở Google
Sheet duyệt bài** để mở bảng lịch đăng. Khóa TikTok và các Base URL nằm trong
mục **Mở rộng**.

- **Facebook qua OAuth:** `META_APP_ID`, `META_APP_SECRET`.
- **Facebook dùng token có sẵn:** `META_ACCESS_TOKEN`, `META_PAGE_ID`; không
  bắt buộc Meta App ID/Secret để đăng Fanpage.
- **Google/YouTube:** `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`.
  Bật **Google Sheets API** và **YouTube Data API v3** trong dự án Google Cloud
  chứa OAuth client. Sheet ID và URL được lưu tự động, không cần nhập để tạo Sheet.
- **TikTok:** `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`.

Sáu ô trong Kho ứng dụng luôn dùng đúng tên biến cố định ở trên để nhãn và
giá trị không bị lệch trên Windows, macOS hay Linux. Các token, Page ID,
Sheet ID và Channel ID bên dưới do wizard tự tạo/cập nhật sau khi kết nối;
người dùng không cần nhập thủ công và dữ liệu cũ vẫn được giữ nguyên.

Sau khi kết nối, wizard chỉ tự cập nhật token và ID của nền tảng tương ứng:

- Facebook: `META_ACCESS_TOKEN`, `META_PAGE_ID`, `META_PAGE_NAME`.
- Google/YouTube: `GOOGLE_OAUTH_REFRESH_TOKEN`, `GOOGLE_SHEET_ID`, `YOUTUBE_CHANNEL_ID`.
- TikTok: `TIKTOK_ACCESS_TOKEN`, `TIKTOK_REFRESH_TOKEN`, `TIKTOK_OPEN_ID`.

Các biến Base URL không bắt buộc khi dùng API mặc định.

## Redirect URI cần khai báo

Facebook và TikTok dùng chung một trang HTTPS chuyển tiếp về máy khách:

```text
https://workanhlaptrinh123.github.io/openclaw-video-factory/oauth-callback.html
```

Google dùng callback cục bộ:

```text
http://127.0.0.1:18765/callback
```

## Quyền cần xin duyệt

- Facebook: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`.
- Google: Sheets, YouTube readonly và YouTube upload. Không xin `drive.file`;
  scope `spreadsheets` đủ để đọc và cập nhật Sheet người dùng đã chọn.
- TikTok: `user.info.basic`, `video.publish`, `video.upload`; ứng dụng TikTok
  phải được duyệt Content Posting API trước khi đăng công khai.

Wizard dùng Sheet đã lưu nếu truy cập được, hoặc tạo Google Sheet
**Lịch Đăng Bài Đa Kênh - Em Trợ Lý**. Dữ liệu bí
mật được ghi vào `.env` và `channel-connections.json` trong thư mục ứng dụng,
với quyền truy cập giới hạn cho tài khoản Windows đang cài.

Không có quy trình nào tự tạo tài khoản hoặc tự đăng nhập thay khách hàng.
Khách hàng luôn đăng nhập và xác nhận quyền trên trang chính thức của nền tảng.

## Worker đăng bài thật

Bộ cài triển khai runtime ngay trong thư mục ứng dụng, không chỉ tạo queue:

- `app/cli.py` đọc tab `Lịch đăng`, lấy các dòng `Trạng thái = DUYỆT` và kênh
  `BẬT`, ghi vào SQLite với khóa chống đăng trùng, rồi xử lý từng kênh độc lập.
- Facebook dùng Graph API (bài chữ, ảnh hoặc video), YouTube dùng resumable
  upload, TikTok dùng Content Posting API và upload video.
- Kết quả mỗi kênh được ghi về các cột trạng thái, URL và mã lỗi tương ứng;
  lỗi một kênh không làm mất kết quả kênh khác.
- `manage.sh`/`manage.ps1` cung cấp `status`, `check`, `sheet-sync`, `run-once`,
  `list`, `show`, `retry`, `pause`, `resume`, `dry-run` và `live`.

Mặc định sau khi cài là `DRY_RUN=true` và `PAUSED=true`. Xem trước hàng đợi:

```bash
./manage.sh sheet-sync --dry-run
./manage.sh run-once --dry-run
```

Sau khi kiểm tra nội dung và muốn đăng thật, bật rõ ràng:

```bash
./manage.sh live
./manage.sh resume
```

`setup_and_start.sh` tạo user systemd service trên Linux có systemd; trên Windows,
`setup_and_start.ps1` đăng ký Scheduled Task **EmTroLy Social Auto Publisher**.
Worker vẫn tạm dừng cho tới khi chạy `resume`. File media tương đối được tìm
trong thư mục `media/` của ứng dụng (hoặc dùng đường dẫn tuyệt đối trong Sheet).
