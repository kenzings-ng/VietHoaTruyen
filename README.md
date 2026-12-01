# Việt Hóa Truyện (Windows)

Công cụ desktop trên Windows giúp tải chương truyện tranh từ link web hoặc file PDF `[OCR]`/`[Dịch]` có sẵn, tự động OCR, dịch sang tiếng Việt bằng Gemini và chèn lại chữ Việt lên khung thoại, xuất ra file PDF đọc liền mạch.

---

## Tải bản chạy ngay (Không cần cài Python)

1. Vào mục **[Releases](https://github.com/kenzings-ng/VietHoaTruyen/releases)** của repository.
2. Tải file **`VietHoaTruyen-Windows.zip`** trong bản phát hành mới nhất.
3. Giải nén **toàn bộ thư mục** (giữ nguyên `VietHoaTruyen.exe` nằm cùng thư mục `_internal/`) và chạy **`VietHoaTruyen.exe`**.

> [!IMPORTANT]
> Không tách riêng file `VietHoaTruyen.exe` ra khỏi thư mục giải nén vì app cần thư mục `_internal/` đi kèm để hoạt động. Kết quả mặc định được lưu vào thư mục `comic_output/` ngay cạnh `VietHoaTruyen.exe`.

---

## Tính năng chính

- **Tab `Từ Link Truyện`**:
  - Hỗ trợ đa nguồn: **Kuaikan Manhua**, **Manhuagui** (bao gồm trang phân trang), **Newtoki / Manatoki**, **MangaDex**, **MangaKatana**, **MangaPark (`mangapark.pro`)**, và bộ quét tổng quát cho các trang đọc truyện HTML/phân trang khác.
  - Hỗ trợ **nhiều AI Agent qua API Key** (chọn trực tiếp trên giao diện, có thể chọn hoặc tự gõ tên **Model**):
    - **Gemini (Google AI)** (`GEMINI_API_KEY`)
    - **OpenAI / Codex (GPT)** (`OPENAI_API_KEY`)
    - **Claude (Anthropic)** (`ANTHROPIC_API_KEY`)
    - **Grok (xAI)** (`XAI_API_KEY`)
    - **OpenRouter (Đa model)** (`OPENROUTER_API_KEY`)
    - **Custom API (OpenAI-Compatible)** — hỗ trợ nhập **Base URL**, **Model** và **API Key** tùy chọn (Ollama, LM Studio, Qwen VL, Groq, Proxy…).
  - Trên Windows, API key và cấu hình theo từng provider sau khi nhập ở tab `Từ Link Truyện` và bấm **Bắt đầu Việt hóa** được mã hóa bằng Windows DPAPI và lưu riêng tại `%LOCALAPPDATA%\VietHoaTruyen\secrets.dat` (chỉ cần nhập 1 lần cho mỗi provider).
- **Tab `Từ File PDF Có Sẵn`**:
  - Chọn file `.pdf` đã có mục `[OCR]` và `[Dịch]` để chèn chữ Việt lên trang truyện và xuất ra file `- Việt hóa.pdf` ngay cạnh file nguồn.
- **Tùy chọn xử lý**:
  - **Nối liền trang (bỏ khoảng hở)**
  - **Nén JPEG nét cao (nhẹ hơn 6×)**
  - **Duyệt chỉnh từng trang trước khi xuất (nâng cao)** — cho phép chỉnh sửa trực tiếp lời thoại và khung trước khi xuất PDF.

---

## Chạy từ mã nguồn hoặc tự build `.exe`

Yêu cầu **Windows x64** và **Python 3.12 x64** (kèm Tcl/Tk; nếu chạy qua `VietHoaPDF.cmd` cần thêm Python Launcher `py`).

### Chạy trực tiếp bằng Python

```bat
VietHoaPDF.cmd
```

Hoặc cài thủ công vào môi trường ảo:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe app.py
```

### Đóng gói lại ra `VietHoaTruyen.exe`

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller
.venv\Scripts\pyinstaller.exe --noconfirm VietHoaTruyen.spec
```

Bản build hoàn chỉnh sẽ nằm tại `dist\VietHoaTruyen\` (file spec giữ lại thư mục `comic_output` trong bản build cũ nếu có).

---

## Cấu trúc dự án

- `app.py` — Giao diện desktop (`tkinter`) và điểm vào chương trình (`--url`, `--pdf` hoặc GUI).
- `comic_ocr_translate.py` — Điều phối tải chương truyện, OCR/dịch bằng Gemini API, lưu khóa API an toàn (`secrets.dat`), tạo PDF trung gian và gọi pipeline Việt hóa.
- `viet_hoa.py` — Xử lý ảnh, nhận diện/phục chế bóng thoại, căn chỉnh font và xuất PDF Việt hóa.
- `chuong_mau.py` — Dữ liệu tinh chỉnh riêng cho bản PDF chương mẫu.
- `crawler/` — Bộ tải ảnh đa nguồn (`kuaikan.py`, `manhuagui.py`, `newtoki.py`, `mangadex.py`, `generic.py`, `common.py`).
- `utils/` — Tiện ích xử lý ảnh dùng chung.
- `fonts/` — Các font chữ Việt hóa kèm file giấy phép OFL trong `fonts/licenses/`.
- `tessdata/` — Dữ liệu Tesseract (`chi_sim.traineddata`, `vie.traineddata`) và `LICENSE`.
- `VietHoaTruyen.spec` — Cấu hình đóng gói PyInstaller.
- `HUONG-DAN.md` — Tài liệu hướng dẫn chi tiết bổ sung.
