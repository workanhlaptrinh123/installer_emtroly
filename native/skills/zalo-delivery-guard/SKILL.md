---
name: zalo-delivery-guard
description: "Làm sạch Markdown sang văn bản Zalo dễ đọc, tự chia đoạn <= 1000 ký tự theo câu tiếng Việt kèm retry, và gửi file đính kèm ổn định qua bộ đệm zalouser_send_file."
---

# Chuẩn Hóa Tin Nhắn & Gửi File Zalo Ổn Định (`zalo-delivery-guard`)

Skill này tự động kích hoạt qua `zalo-addon.json` (`suite_feature: "delivery_guard"`):

- **Làm sạch văn bản Zalo**: Tự chuyển tiêu đề `###`, dấu `**đậm**`, bảng Markdown và khối mã thành bố cục văn bản thuần kèm ký hiệu trực quan gọn đẹp trên điện thoại/Zalo PC.
- **Chia đoạn tiếng Việt thông minh**: Tin nhắn dài trên `1000` ký tự được ngắt tự nhiên theo đoạn/câu/cụm âm tiết tiếng Việt (`Intl.Segmenter`), đánh số `[1/N]` và giãn nhịp gửi `550ms` kèm cơ chế thử lại tự động khi mạng chập chờn.
- **Gửi file qua bộ đệm (`zalouser_send_file`)**: Khi cần gửi tài liệu PDF, DOCX, XLSX, Ảnh, MP3, MP4 (`<= 25MB`) cho cá nhân hoặc nhóm Zalo, ưu tiên gọi tool `zalouser_send_file` để truyền trực tiếp từ bộ nhớ đệm, tránh lỗi đường dẫn Unicode tiếng Việt.
