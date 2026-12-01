# Việt hóa truyện trên Windows

Mở nhanh bằng **[VietHoaTruyen.lnk](VietHoaTruyen.lnk)** (hoặc chạy trực tiếp `dist\VietHoaTruyen\VietHoaTruyen.exe`) — không cần cửa sổ đen `.cmd` hay cài Python trên máy khác.

> Nếu chạy trực tiếp từ mã nguồn Python, vẫn có thể dùng **VietHoaPDF.cmd**.

## Sử dụng nhanh trên giao diện mới

1. **Tab "Từ Link Truyện"** (mặc định):
   - Dán link chương truyện (**Kuaikan, Manhuagui, Newtoki, MangaDex, MangaKatana, MangaPark**, hoặc web HTML).
   - Chọn **AI Agent (API)** (**Gemini**, **OpenAI / Codex**, **Claude**, **Grok**, **OpenRouter**, hoặc **Custom API**), chọn/nhập **Model** nếu cần, và nhập **API Key** tương ứng (chỉ cần nhập **1 lần đầu**, phần mềm tự mã hóa lưu riêng vào `%LOCALAPPDATA%\VietHoaTruyen\secrets.dat` trên Windows).
   - Chọn **Bắt đầu Việt hóa**, theo dõi thanh % tiến độ và bấm **Mở file PDF vừa xuất** khi xong.
2. **Tab "Từ File PDF Có Sẵn"**:
   - Chọn file PDF đã có mục `[OCR]` và `[Dịch]` rồi bấm **Bắt đầu Việt hóa**.
3. **Tùy chọn nén nhẹ**:
   - Mặc định bật **Nén JPEG nét cao** (giảm dung lượng PDF đi ~6–8× so với PNG, đọc mượt trên cả máy tính lẫn điện thoại) và **Nối liền trang** (xóa khoảng hở giữa các khung).

## Tự đóng gói lại `.exe` khi sửa mã nguồn

```bat
.venv\Scripts\pyinstaller.exe --noconfirm VietHoaTruyen.spec
```

## PDF đầu vào

Mỗi trang gồm tranh phía trên và bảng có nhãn **[OCR]**, **[Dịch]** phía dưới. Với trang không có lời, công cụ nhận biết ghi chú **(Không có hội thoại)**. Công cụ đọc được cả chữ chọn được trong PDF và bảng dịch đã in thành ảnh. Bảng ở một tệp riêng hoặc gom vào cuối chương cần được ghép theo trang trước.

## Chỉnh khung và lời thoại

Theo mặc định công cụ tự ghép lời theo thứ tự, dấu câu và độ dài thoại. Trang không đọc được bảng dịch hoặc không định vị được khung sẽ được giữ nguyên cùng bảng dịch; số trang được ghi trong mục dấu trang (Bookmarks) của PDF kết quả. Khi bạn bật chế độ duyệt, cửa sổ chỉnh trang sẽ mở. Chọn một khung để sửa lời Việt. Để thay đổi vị trí, xóa khung cũ rồi kéo chuột trên tranh để tạo khung mới. Có thể sao chép câu ở ô bản dịch phía trên. Bấm **Xem thử trang đã dàn chữ** để kiểm tra, sau đó **Áp dụng cho trang này**.

Bật **Duyệt từng trang có bản dịch trước khi xuất** nếu bạn muốn sửa lỗi OCR, tên riêng, ranh giới bóng thoại hoặc kiểu chữ hiệu ứng. Ảnh đã gộp chữ và nét vẽ có thể còn dấu phục dựng ở vị trí chữ cũ.

Đúng bản PDF chương 1 đã dùng trong dự án được nhận diện bằng SHA-256 và dùng các vùng chữ, bản dịch và kiểu hiệu ứng đã chỉnh tay. PDF khác dùng OCR. Chế độ duyệt từng trang cũng cho phép xử lý chương mẫu bằng OCR từ đầu.

## Cài trên máy khác

Giải nén toàn bộ thư mục. Trên Windows x64, cài Python 3.12 x64 kèm Python Launcher và Tcl/Tk. Mở VietHoaPDF.cmd. Lần đầu công cụ tạo môi trường Python và tải các thư viện. Các lần xử lý PDF sau chạy cục bộ, không tải truyện lên máy chủ. Hai mô hình Tesseract nằm trong tessdata, lấy từ kho tesseract-ocr/tessdata_fast, kèm giấy phép Apache 2.0.

## Tải & dịch trực tiếp từ URL hoặc thư mục ảnh

Công cụ tích hợp sẵn luồng tải ảnh đa nguồn, OCR/dịch bằng AI Agent đã chọn (Gemini, OpenAI/Codex, Claude, Grok, OpenRouter hoặc Custom API), tạo PDF `[OCR]`/`[Dịch]` rồi tự động đưa sang bộ Việt hóa để thay chữ trực tiếp lên tranh.

- **Trên giao diện**: Mở `VietHoaTruyen.exe` (hoặc `VietHoaPDF.cmd`), chọn **AI Agent**, dán **URL chương truyện** và **API Key** (hoặc đặt biến môi trường `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`), rồi bấm **Bắt đầu Việt hóa**.
- **Qua dòng lệnh**:

```bat
python comic_ocr_translate.py --url "https://www.kuaikanmanhua.com/webs/comic-next/418724" --engine openai --model gpt-4.1-mini --output-dir ./comic_output
```

Hoặc gọi trực tiếp qua `app.py`:

```bat
VietHoaPDF.cmd --url "https://www.kuaikanmanhua.com/webs/comic-next/418724" --engine claude --model claude-sonnet-5-5 --output-dir ./comic_output
```

## Dòng lệnh

```bat
VietHoaPDF.cmd "C:\Truyen\chuong.pdf" -o "C:\Truyen\chuong-vi.pdf"
```

Có thể bỏ tùy chọn -o để công cụ tự đặt tên tệp. Bật chế độ duyệt trong giao diện trước khi chọn PDF nếu muốn tự chỉnh.
