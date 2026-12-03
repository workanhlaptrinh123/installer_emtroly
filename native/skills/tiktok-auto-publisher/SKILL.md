---
name: tiktok-auto-publisher
description: Đăng video TikTok theo hàng đợi Google Sheet qua TikTok Content Posting API, có duyệt trước, retry an toàn và ghi trạng thái từng bài.
---

# Đăng TikTok tự động

Skill này là adapter TikTok của ứng dụng **Đăng Bài Tự Động**. Nó dùng chung
queue và quy tắc idempotency với Facebook/YouTube, nhưng giữ credential và
trạng thái TikTok riêng.

## Luồng người dùng

1. Kết nối Google Sheet và chọn tab `Lịch đăng`.
2. Kết nối tài khoản TikTok qua OAuth chính thức.
3. Chọn chế độ `Xem trước` hoặc `Tự động đăng`.
4. Ứng dụng chỉ lấy các dòng có `Trạng thái = DUYỆT` và `TikTok = BẬT`.
5. Sau khi đăng, ghi `TikTok trạng thái`, `TikTok URL`, `TikTok mã lỗi` và thời gian về đúng dòng.

## Quy tắc an toàn

- Mặc định chạy `Xem trước`. Chỉ đăng thật sau khi chủ tài khoản bật tự động đăng.
- Không tự đăng lại một dòng đã có trạng thái `ĐÃ ĐĂNG` hoặc đã có TikTok post ID.
- Không dùng cookie trình duyệt hoặc password. Chỉ dùng OAuth/token do TikTok cấp.
- Mỗi bài có idempotency key riêng. Facebook, YouTube và TikTok xử lý độc lập.
- Không báo thành công từ task ID. Chỉ báo thành công khi API trả trạng thái hoàn tất và có permalink hoặc post ID.
- Không ghi access token, refresh token hoặc nội dung riêng tư của Sheet vào log.

## Cột TikTok trong Google Sheet

Các cột tối thiểu là `Tiêu đề`, `Mô tả`, `File video`, `Ngày đăng`, `Giờ đăng`,
`Trạng thái`, `TikTok`, `TikTok trạng thái`, `TikTok URL`, `TikTok mã lỗi`.

TikTok yêu cầu video hợp lệ, quyền Content Posting API phù hợp và tài khoản đã
được người dùng cấp quyền. Nếu API yêu cầu người dùng hoàn tất bước xác nhận,
giữ bài ở trạng thái `CHỜ XÁC NHẬN`, không tự retry vô hạn.

