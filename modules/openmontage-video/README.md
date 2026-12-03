# OpenMontageInc Video module

**OpenMontageInc Video** (`openmontage-video`) là ứng dụng sản xuất video độc lập
trong Kho ứng dụng của Em Trợ Lý, tích hợp từ kho mã nguồn mở
`https://github.com/OpenMontageInc/OpenMontage`. Ứng dụng tồn tại độc lập với
`video-factory-ai` và `mc-video`, có thư mục runtime riêng, tệp `.env` riêng,
skill điều phối cho Em Trợ Lý và bảng theo dõi trực quan **Backlot** chạy cục bộ
tại `http://127.0.0.1:4750/`.

## Kiến trúc cài đặt & cập nhật

- Thông tin commit nguồn và mã kiểm tra SHA-256 được ghim trong
  `openmontage-video.lock.json`.
- Khi bấm **Cài đặt** trong Kho ứng dụng:
  1. Tải gói nguồn đã ghim từ GitHub (hoặc dùng `OPENMONTAGE_SOURCE_DIR` khi phát triển cục bộ) và đối chiếu SHA-256.
  2. Giải nén an toàn vào `%LOCALAPPDATA%\EmTroLy\Apps\openmontage-video` (Windows) hoặc `~/.local/share/installer_emtroly/apps/openmontage-video` (macOS/Linux), hỗ trợ đường dẫn dài Windows (`\\?\`) và giữ nguyên tệp `.env` của người dùng.
  3. Khởi tạo môi trường ảo Python `.venv`, cài `requirements.txt`, `piper-tts` (TTS offline miễn phí) và cài đặt `remotion-composer` (`npm install`).
  4. Đồng bộ skill `openmontage-video` vào workspace của Em Trợ Lý (nếu đã cài OpenClaw) để trợ lý nắm rõ quy trình pipeline của OpenMontage.
  5. Mở bảng điều khiển **Backlot Living Storyboard** (`python -m backlot open`).
- Khi đã cài, nút **Mở** khởi chạy ngay Backlot mà không tải lại gói nguồn; nút
  **Cập nhật từ GitHub** kiểm tra bản phát hành hoặc commit mới nhất trên nhánh
  `main` của `OpenMontageInc/OpenMontage` để nâng cấp tại chỗ.

## Biến môi trường phát triển & kiểm thử

- `OPENMONTAGE_SOURCE_DIR`: Trỏ tới thư mục mã nguồn OpenMontage hoặc tệp `.zip` cục bộ để cài offline nhanh.
- `OPENMONTAGE_SKIP_DEPENDENCIES=1`: Bỏ qua bước cài đặt gói Python/Node khi kiểm thử nhanh luồng cài đặt.
