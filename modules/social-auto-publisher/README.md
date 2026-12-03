# Đăng Bài Tự Động

Ứng dụng đọc lịch nội dung từ Google Sheet, đưa vào hàng đợi SQLite và đăng độc
lập lên Facebook Fanpage, YouTube và TikTok. Người dùng chỉ cần bật kênh trong
từng dòng, đặt trạng thái `DUYỆT` và theo dõi kết quả ngay trong Sheet.

## Mẫu Sheet

| Cột | Ý nghĩa |
|---|---|
| Tiêu đề | Tiêu đề video/bài đăng |
| Mô tả | Nội dung mô tả |
| File video | Đường dẫn hoặc URL file đã được cấp quyền |
| Ngày đăng / Giờ đăng | Lịch theo múi giờ Asia/Ho_Chi_Minh |
| Trạng thái | `NHÁP`, `DUYỆT`, `TẠM DỪNG` |
| Facebook / YouTube / TikTok | `BẬT` hoặc `TẮT` |
| `<Kênh> trạng thái` | Kết quả riêng của từng kênh |
| `<Kênh> URL` | Liên kết bài đã đăng |
| `<Kênh> mã lỗi` | Mã lỗi an toàn để hỗ trợ |

Mặc định là xem trước. Ứng dụng không đăng thật nếu chưa kết nối OAuth, chưa
có quyền kênh hoặc chưa được bật chế độ tự động đăng.
