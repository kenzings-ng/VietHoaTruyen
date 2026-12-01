#!/usr/bin/env python3
"""
Comic / Webtoon OCR + Translate + PDF + Viet Hoa helper
=======================================================
Tối ưu cho truyện tranh dạng ảnh dọc (Kuaikan Manhua / webtoon / manhwa),
tự động tạo PDF [OCR]/[Dịch] và đưa sang `viet_hoa.convert` để thay chữ trực tiếp lên tranh.

Ví dụ đầy đủ:
  python comic_ocr_translate.py ^
    --url "https://www.kuaikanmanhua.com/webs/comic-next/418724" ^
    --make-pdf ^
    --output-dir ./new_town_ch1

Hoặc dùng thư mục ảnh có sẵn:
  python comic_ocr_translate.py --images-dir ./pages --lang eng --make-pdf
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps
except ImportError:
    print("Cần cài đặt Pillow: pip install pillow")
    sys.exit(1)

try:
    import pymupdf
except ImportError:
    pymupdf = None

try:
    import tesserocr
except ImportError:
    tesserocr = None

try:
    import pytesseract
except ImportError:
    pytesseract = None

REPO_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _resolve_app_dir() -> Path:
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    return Path(sys.executable).resolve().parent


APP_DIR = _resolve_app_dir()
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

CJK_FONTS = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "C:/Windows/Fonts/ARIAL_UNICODE_MS.ttf",
]

KR_FONTS = [
    "C:/Windows/Fonts/malgun.ttf",
    "C:/Windows/Fonts/malgunbd.ttf",
    *CJK_FONTS,
]

VI_FONTS = [
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "C:/Windows/Fonts/ARIAL_UNICODE_MS.ttf",
]


def natural_sort_key(path: Path) -> list:
    """Sắp xếp tự nhiên theo số trong tên file (vd: page_2 trước page_10)."""
    parts = re.split(r"(\d+)", path.stem.lower())
    return [int(p) if p.isdigit() else p for p in parts]


def safe_filename(name: str, fallback: str = "comic_ocr") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", (name or "").strip()).strip(". ")
    return cleaned or fallback


def _config_path() -> Path:
    return APP_DIR / "config.json"


def _user_config_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    base = Path(local_app) if local_app else Path.home() / ".config"
    return base / "VietHoaTruyen" / "config.json"


def _secret_path() -> Path:
    return _user_config_path().with_name("secrets.dat")


_DPAPI_ENTROPY = b"VietHoaTruyen.secrets.v1"


def _dpapi_crypt(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _make_blob(raw: bytes):
        buf = ctypes.create_string_buffer(raw, len(raw))
        return _Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    src, _k1 = _make_blob(data)
    ent, _k2 = _make_blob(_DPAPI_ENTROPY)
    out = _Blob()
    if encrypt:
        ok = ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(src), "VietHoaTruyen", ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)
        )
    else:
        ok = ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)
        )
    if not ok:
        raise OSError("DPAPI thất bại")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def load_gemini_api_key(cli_key: str | None = None) -> str | None:
    if cli_key and cli_key.strip():
        return cli_key.strip()
    env_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if env_key:
        return env_key
    sec = _secret_path()
    if sys.platform == "win32" and sec.exists():
        try:
            raw = _dpapi_crypt(sec.read_bytes(), encrypt=False)
            key = (json.loads(raw.decode("utf-8")).get("gemini_api_key") or "").strip()
            if key:
                return key
        except Exception:
            pass
    for cfg_path in (_config_path(), _user_config_path(), REPO_ROOT / "config.json"):
        if cfg_path.exists():
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    key = (json.load(f).get("gemini_api_key") or "").strip()
                    if key:
                        return key
            except Exception:
                pass
    return None


def save_gemini_api_key(api_key: str) -> Path | None:
    key = (api_key or "").strip()
    if not key:
        return None
    if sys.platform == "win32":
        try:
            sec = _secret_path()
            sec.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps({"gemini_api_key": key}, ensure_ascii=False).encode("utf-8")
            sec.write_bytes(_dpapi_crypt(payload, encrypt=True))
            return sec
        except Exception:
            pass
    cfg_path = _user_config_path()
    data: dict = {}
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8")) or {}
        except Exception:
            data = {}
    if data.get("gemini_api_key") != key:
        data["gemini_api_key"] = key
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg_path


def resolve_lang(lang_arg: str, url: str | None = None) -> str:
    if lang_arg and lang_arg != "auto":
        return lang_arg
    if url:
        low = url.lower()
        if "tw.manhuagui.com" in low:
            return "chi_tra"
        if "newtoki" in low or "manatoki" in low:
            return "kor"
        return "chi_sim"
    return "eng"


def _lang_from_hint(hint: str | None) -> str | None:
    if not hint:
        return None
    low = hint.strip().lower()
    if low.startswith("ko"):
        return "kor"
    if low.startswith("en"):
        return "eng"
    if low.startswith("ja"):
        return "jpn"
    if low in ("zh-hk", "zh-tw"):
        return "chi_tra"
    if low.startswith("zh"):
        return "chi_sim"
    return None


def _local_tessdata_langs() -> set[str]:
    tess_dir = REPO_ROOT / "tessdata"
    if not tess_dir.is_dir():
        return set()
    return {p.stem for p in tess_dir.glob("*.traineddata")}


def has_tesserocr(lang: str) -> bool:
    if tesserocr is None:
        return False
    available = _local_tessdata_langs()
    required = [part.strip() for part in lang.split("+") if part.strip()]
    return bool(required) and all(r in available for r in required)


def has_tesseract(lang: str) -> bool:
    if has_tesserocr(lang):
        return True
    if pytesseract is None or shutil.which("tesseract") is None:
        return False
    try:
        available = set(pytesseract.get_languages(config=""))
        required = [part.strip() for part in lang.split("+") if part.strip()]
        return all(r in available for r in required)
    except Exception:
        return False


def choose_engine(
    requested: str,
    lang: str,
    api_key: str | None,
    ocr_only: bool = False,
) -> str:
    if requested == "tesseract":
        if not has_tesseract(lang):
            raise RuntimeError(
                f"Đã chọn --engine tesseract nhưng chưa đủ gói ngôn ngữ '{lang}' "
                f"(trong tessdata/ hoặc tesseract PATH)."
            )
        return "tesseract"

    if requested == "gemini":
        if not api_key:
            raise RuntimeError(
                "Đã chọn --engine gemini nhưng không tìm thấy GEMINI_API_KEY "
                "(truyền --api-key, biến môi trường GEMINI_API_KEY hoặc config.json)."
            )
        return "gemini"

    # auto: khi cần dịch sang tiếng Việt bắt buộc có Gemini API key (Tesseract không dịch được)
    if not ocr_only:
        if api_key:
            return "gemini"
        raise RuntimeError(
            "Chưa có Gemini API Key để OCR và dịch sang tiếng Việt.\n"
            "- Nhập khóa vào ô Gemini API Key, đặt biến môi trường GEMINI_API_KEY hoặc tạo config.json.\n"
            "- Nếu chỉ muốn OCR nguyên văn không dịch, dùng thêm cờ --ocr-only hoặc --engine tesseract."
        )
    if has_tesseract(lang):
        return "tesseract"
    if api_key:
        return "gemini"
    raise RuntimeError(
        "Không tìm thấy Tesseract OCR cho ngôn ngữ này lẫn Gemini API Key.\n"
        "- Để OCR + dịch tự động: thiết lập GEMINI_API_KEY, --api-key hoặc config.json.\n"
        "- Hoặc dùng --ocr-only với ngôn ngữ có sẵn trong tessdata/ (chi_sim, vie)."
    )


def _clean_ocr_lines(raw_lines: list[str], lang: str) -> list[str]:
    is_cjk = any(k in lang for k in ("chi", "jpn", "kor"))
    candidates = []
    for line in raw_lines:
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        if re.match(r'^[\|\\/\-_=~.\[\]{}()<>\'"`*!?,;:。，、？！…【】《》 ]+$', line):
            continue
        letters = sum(c.isalpha() for c in line)
        if is_cjk:
            if letters < 1:
                continue
        else:
            if len(line) < 3 or letters < 2:
                continue
            ratio = letters / max(len(line), 1)
            if ratio < 0.3 and " " not in line:
                continue
        candidates.append(line)

    seen = set()
    unique = []
    for line in candidates:
        key = re.sub(r"[\W_]+", "", line.lower(), flags=re.UNICODE)
        if key and key not in seen:
            seen.add(key)
            unique.append(line)
    return unique


def is_dialogue(line: str, lang: str = "eng") -> bool:
    """Heuristic giữ dòng có vẻ là hội thoại (hỗ trợ cả tiếng Anh và CJK)."""
    if any(k in lang for k in ("chi", "jpn", "kor")):
        cjk_chars = sum(
            1
            for ch in line
            if "\u4e00" <= ch <= "\u9fff"
            or "\u3040" <= ch <= "\u30ff"
            or "\uac00" <= ch <= "\ud7af"
        )
        return cjk_chars >= 2

    keywords = re.compile(
        r"\b(THE|I|YOU|HE|SHE|WE|THEY|MY|YOUR|WHAT|HOW|YES|NO|HELLO|"
        r"TEACHER|CLASS|TODAY|MUST|NAME|SORRY|PLEASE|COME|GO|SEE|KNOW|"
        r"THINK|CAN|WILL|DON'T|I'M|YOU'RE|IT'S|THIS|HERE|NOW|WELL|"
        r"REALLY|OH|AH|HEY|BUILDING|OPEN|DOOR|STUDY|COFFEE|MARRIED)\b",
        re.I,
    )
    if keywords.search(line):
        return True
    return len(line) > 10 and " " in line and sum(c.isalpha() for c in line) >= 6


def _ocr_with_tesseract(image: Image.Image, lang: str) -> str:
    if has_tesserocr(lang):
        with tesserocr.PyTessBaseAPI(
            path=str(REPO_ROOT / "tessdata"),
            lang=lang,
            psm=tesserocr.PSM.SPARSE_TEXT,
        ) as api:
            api.SetImage(image)
            return api.GetUTF8Text()
    return pytesseract.image_to_string(image, lang=lang, config="--oem 3 --psm 11")


def tesseract_ocr_image(img_path: str, lang: str = "chi_sim") -> list[str]:
    """OCR bằng Tesseract (ưu tiên tesserocr nội bộ), xử lý cả nền sáng và nền tối."""
    with Image.open(img_path) as raw:
        gray = raw.convert("L")
    enhanced = ImageEnhance.Contrast(gray).enhance(2.2)
    enhanced = ImageEnhance.Sharpness(enhanced).enhance(1.5)

    lines = _ocr_with_tesseract(enhanced, lang).splitlines()

    hist = enhanced.histogram()
    dark_pixels = sum(hist[:80])
    total_pixels = max(sum(hist), 1)
    if dark_pixels / total_pixels > 0.45:
        inverted = ImageOps.invert(enhanced)
        lines.extend(_ocr_with_tesseract(inverted, lang).splitlines())

    return _clean_ocr_lines(lines, lang=lang)


def _post_json(
    url: str,
    payload: dict,
    timeout: int = 90,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    body = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        return exc.code, err_body


def gemini_ocr_batch(
    image_paths: list[Path],
    api_key: str,
    lang: str = "chi_sim",
    ocr_only: bool = False,
    chunk_size: int = 5,
    progress=print,
) -> dict[str, dict]:
    """OCR (và dịch tiếng Việt nếu không bật --ocr-only) theo từng batch ảnh bằng Gemini Vision."""
    lang_label = {
        "eng": "English",
        "chi_sim": "Simplified Chinese",
        "chi_tra": "Traditional Chinese",
        "kor": "Korean",
        "jpn": "Japanese",
    }.get(lang, lang)

    translate_rule = (
        "4. Không cần dịch, để 'translated_vi' là chuỗi rỗng \"\".\n"
        if ocr_only
        else (
            "4. Dịch toàn bộ nội dung lời thoại/dẫn truyện trên trang sang tiếng Việt tự nhiên, "
            "đúng văn phong truyện tranh ở trường 'translated_vi': mỗi bóng thoại/hộp thoại tách thành 1 dòng riêng (ngăn cách bằng \\n), "
            "không thêm gạch đầu dòng '- ', kết thúc mỗi bóng thoại bằng dấu câu rõ ràng (., !, ?, …, ~).\n"
        )
    )

    instruction = (
        f"Bạn là hệ thống OCR truyện tranh/webtoon chuyên nghiệp (ngôn ngữ gốc ưu tiên: {lang_label}).\n"
        "Nhiệm vụ cho từng ảnh được gửi theo thứ tự:\n"
        "1. CHỈ đọc lời thoại nằm trong bóng thoại (speech bubbles), hộp dẫn truyện (narration boxes) và bảng thông báo hệ thống/game.\n"
        "2. BỎ QUA hoàn toàn chữ hiệu ứng âm thanh vẽ tay (SFX như 轰, 啪, 吼, 砰, 嗡, 哔, 呼, 飒, 哈, 쾅, 퍽, 후, 쓱, 탁), logo tên truyện thư pháp lớn (ví dụ: 全职剑修), dòng credit (原著, 编剧, 分镜, 主笔, 助手, 制作方), watermark/cảnh báo bản quyền/banner quảng cáo tên miền web truyện (快看漫画, 未经许可，不能转载。一经发现，必追究法律责任。, 뉴토끼, 뉴엑스툰, 마나토끼, 툰코, 툰코웹툰, TOON, newtoki, newxtoon, câu quảng cáo kiểu '이 작품은 툰코에서 이어서 보실 수 있습니다' hoặc '주소창에 ... 검색하세요'), và chữ nền/môi trường (chữ trên lịch, tường, bảng hiệu, biển chỉ đường, màn hình điện thoại/ti vi, chữ nghiêng bối cảnh). Nếu trang chỉ có SFX, tiêu đề, banner web hoặc chữ nền mà không có bóng thoại/hộp thoại thì trả về 'ocr_lines': [], 'translated_vi': \"\".\n"
        "3. Sắp xếp các dòng chữ theo thứ tự đọc tự nhiên từ trên xuống dưới, trả về trong mảng 'ocr_lines'.\n"
        f"{translate_rule}"
        "BẮT BUỘC trả về JSON hợp lệ theo schema:\n"
        "[\n"
        "  {\n"
        "    \"image_index\": 0,\n"
        "    \"ocr_lines\": [\"dòng 1\", \"dòng 2\"],\n"
        "    \"translated_vi\": \"bản dịch tiếng Việt\"\n"
        "  }\n"
        "]"
    )

    candidate_models = [
        "gemini-2.5-flash",
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
        "gemini-3-flash-preview",
    ]
    results: dict[str, dict] = {}
    prior_history: list[tuple[str, str]] = []
    total = len(image_paths)

    def process_chunk(chunk: list[Path], start: int, retry_single: bool = True) -> None:
        prompt_text = instruction
        if not ocr_only and prior_history:
            ctx_lines = "\n".join(f"- {src} => {dst}" for src, dst in prior_history[-10:])
            prompt_text += (
                "\nNGỮ CẢNH CÁC TRANG TRƯỚC (giữ nhất quán tuyệt đối tên riêng, danh xưng, "
                "chiêu thức và cách xưng hô):\n"
                + ctx_lines
            )
        parts: list[dict] = [{"text": prompt_text}]
        for idx, img_path in enumerate(chunk):
            ext = img_path.suffix.lower()
            mime_type = "image/jpeg"
            if ext == ".png":
                mime_type = "image/png"
            elif ext == ".webp":
                mime_type = "image/webp"
            b64_data = base64.b64encode(img_path.read_bytes()).decode("utf-8")
            parts.append({"text": f"--- Ảnh thứ {idx} ({img_path.name}) ---"})
            parts.append({"inline_data": {"mime_type": mime_type, "data": b64_data}})

        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }

        response_json = None
        last_err = ""
        for model in candidate_models:
            api_url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            )
            for attempt in range(2):
                try:
                    status, resp_text = _post_json(
                        api_url,
                        payload,
                        timeout=90,
                        extra_headers={"x-goog-api-key": api_key},
                    )
                    if status == 200:
                        response_json = json.loads(resp_text)
                        break
                    last_err = f"{model} ({status}): {resp_text[:160]}"
                    if status in (429, 503):
                        time.sleep(2.0 * (attempt + 1))
                    else:
                        break
                except Exception as exc:
                    last_err = re.sub(r"key=[^&\s]+", "key=***", str(exc), flags=re.I)
                    time.sleep(1.0)
            if response_json is not None:
                break

        if response_json is None:
            raise RuntimeError(f"Gemini OCR thất bại tại batch {start}: {last_err}")

        try:
            candidate = response_json["candidates"][0]
            if candidate.get("finishReason", "STOP") != "STOP":
                raise ValueError(f"finishReason={candidate['finishReason']}")
            parts_out = candidate["content"]["parts"]
            content = "".join(
                part.get("text", "") for part in parts_out if not part.get("thought")
            ).strip()
            if content.startswith("```") and content.endswith("```"):
                content = content.partition("\n")[2][:-3].strip()
            parsed = json.loads(content)
            if not isinstance(parsed, list) or len(parsed) != len(chunk):
                raise ValueError("Số kết quả OCR không khớp với số ảnh")
            by_idx = {}
            for item in parsed:
                idx = item["image_index"]
                lines = item["ocr_lines"]
                if (
                    type(idx) is not int
                    or idx not in range(len(chunk))
                    or idx in by_idx
                    or not isinstance(lines, list)
                    or not all(isinstance(line, str) for line in lines)
                    or not isinstance(item["translated_vi"], str)
                ):
                    raise ValueError("Cấu trúc kết quả OCR không hợp lệ")
                by_idx[idx] = item
        except (ValueError, IndexError, KeyError, TypeError, AttributeError) as exc:
            if len(chunk) > 1:
                middle = len(chunk) // 2
                progress(
                    f"Phản hồi OCR lỗi ở trang {start + 1}–{start + len(chunk)}, đang chia nhỏ batch."
                )
                process_chunk(chunk[:middle], start)
                process_chunk(chunk[middle:], start + middle)
                return
            if retry_single:
                process_chunk(chunk, start, retry_single=False)
                return
            raise RuntimeError(
                f"Gemini trả kết quả OCR lỗi cho trang {start + 1} ({chunk[0].name}): {exc}"
            ) from exc

        for local_idx, img_path in enumerate(chunk):
            item = by_idx[local_idx]
            ocr_lines = [str(x).strip() for x in (item.get("ocr_lines") or []) if str(x).strip()]
            translated_vi = str(item.get("translated_vi") or "").strip()
            results[str(img_path)] = {
                "ocr_lines": ocr_lines,
                "translated_vi": translated_vi,
            }
            if ocr_lines and translated_vi:
                prior_history.append(
                    (" | ".join(ocr_lines)[:160], translated_vi.replace("\n", " | ")[:200])
                )
        progress(f"OCR & dịch xong {min(start + len(chunk), total)}/{total} trang...")

    for start in range(0, total, chunk_size):
        end = min(start + chunk_size, total)
        progress(f"Đang gửi Gemini OCR & dịch trang {start + 1}–{end}/{total}...")
        process_chunk(image_paths[start:end], start)
        if start + chunk_size < total:
            time.sleep(0.5)

    return results


def download_from_url(
    url: str,
    raw_dir: Path,
    max_pages: int | None = None,
    progress=print,
    meta_out: dict | None = None,
) -> tuple[str, list[Path]]:
    """Tải toàn bộ ảnh/lát cắt từ link chapter của nhiều trang đọc truyện."""
    from crawler import download_chapter

    progress(f"Đang phân tích link: {url}")
    info = download_chapter(
        url, output_dir=str(raw_dir), max_images=max_pages, progress=progress
    )
    if meta_out is not None:
        meta_out.update(info)
    title = info.get("title") or f"chapter_{info.get('comic_id', 'unknown')}"
    downloaded = [
        Path(item["local_path"])
        for item in info.get("images", [])
        if item.get("local_path") and os.path.exists(item["local_path"])
    ]
    progress(
        f"Chapter: {title} | Đã tải {len(downloaded)}/{info.get('total_images', len(downloaded))} ảnh gốc."
    )
    return title, downloaded


def collect_local_images(images_dir: Path, max_pages: int | None = None) -> list[Path]:
    files = sorted(
        [f for f in images_dir.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS],
        key=natural_sort_key,
    )
    if max_pages and max_pages > 0:
        files = files[:max_pages]
    return files


def maybe_merge_slices(
    image_paths: list[Path],
    scenes_dir: Path,
    enabled: bool = True,
    progress=print,
) -> list[Path]:
    """Ghép các lát cắt webtoon thành khung tranh tự nhiên để không cắt đôi chữ ở mép slice."""
    if not enabled or not image_paths:
        return image_paths

    sizes: list[tuple[int, int]] = []
    for p in image_paths[:8]:
        with Image.open(p) as im:
            sizes.append(im.size)

    looks_like_slices = any(p.stem.startswith("slice_") for p in image_paths)
    has_tall_strip = any(h > 2800 for _, h in sizes)
    uniform_strip = (
        len(sizes) >= 2
        and len({w for w, _ in sizes}) == 1
        and len({h for _, h in sizes[:-1]}) == 1
        and all(h >= w * 1.4 for w, h in sizes[:-1])
    )
    if len(image_paths) <= 1 and not has_tall_strip:
        return image_paths

    if not (looks_like_slices or has_tall_strip or uniform_strip):
        return image_paths

    try:
        from utils.image_utils import detect_natural_comic_scenes

        progress("Đang ghép lát cắt và tách theo khung tranh tự nhiên...")
        scene_files = detect_natural_comic_scenes(
            [str(p) for p in image_paths],
            target_scenes=-1,
            output_dir=str(scenes_dir),
            max_panel_h=2600,
        )
        if scene_files:
            progress(f"Đã gom {len(image_paths)} lát cắt -> {len(scene_files)} khung/cảnh.")
            return [Path(p) for p in scene_files]
    except Exception as exc:
        progress(f"Cảnh báo: không ghép được lát cắt ({exc}), dùng trực tiếp ảnh gốc.")
    return image_paths


def _first_existing(candidates: list[str]) -> str | None:
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = _first_existing(candidates)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _wrap_unicode_line(
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
    draw: ImageDraw.ImageDraw,
) -> list[str]:
    """Xuống dòng theo đoạn (\n), theo từ (tiếng Việt/Anh) và theo ký tự (CJK)."""
    if not text:
        return []
    lines: list[str] = []
    for paragraph in text.splitlines():
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        current = ""
        tokens = paragraph.split(" ") if " " in paragraph else list(paragraph)
        sep = " " if " " in paragraph else ""

        for token in tokens:
            candidate = token if not current else f"{current}{sep}{token}"
            bbox = draw.textbbox((0, 0), candidate, font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                token_bbox = draw.textbbox((0, 0), token, font=font)
                if (token_bbox[2] - token_bbox[0]) > max_width:
                    sub = ""
                    for ch in token:
                        sub_cand = sub + ch
                        sb = draw.textbbox((0, 0), sub_cand, font=font)
                        if (sb[2] - sb[0]) <= max_width:
                            sub = sub_cand
                        else:
                            if sub:
                                lines.append(sub)
                            sub = ch
                    current = sub
                else:
                    current = token
        if current:
            lines.append(current)
    return lines


def create_ocr_pdf(
    pages_data: list[dict],
    pdf_path: Path,
    ocr_only: bool = False,
    max_width: int = 1280,
    compact: bool = True,
) -> Path:
    """Tạo file PDF nhiều trang gồm ảnh truyện + bảng [OCR]/[Dịch] (kèm text layer UTF-8)."""
    if not pages_data:
        raise ValueError("Không có trang nào để tạo PDF.")

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    cjk_font = _load_font(CJK_FONTS, 22)
    kr_font = _load_font(KR_FONTS, 22)
    vi_font = _load_font(VI_FONTS, 22)
    header_font = _load_font(VI_FONTS, 20)
    cjk_font_path = _first_existing(CJK_FONTS)
    kr_font_path = _first_existing(KR_FONTS)
    vi_font_path = _first_existing(VI_FONTS)
    dummy_img = Image.new("RGB", (max_width, 100), "white")
    dummy_draw = ImageDraw.Draw(dummy_img)

    import io

    doc = pymupdf.open() if pymupdf is not None else None
    fallback_imgs: list[Image.Image] = []
    try:
        for idx, page in enumerate(pages_data, 1):
            with Image.open(page["image_path"]) as src:
                img = src.convert("RGB")

            if img.width > max_width:
                new_h = int(img.height * (max_width / img.width))
                img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

            ocr_lines = page.get("ocr_lines") or []
            translated_vi = "" if ocr_only else (page.get("translated_vi") or "").strip()

            padding_x = 28
            text_width = max(200, img.width - padding_x * 2)
            rendered_blocks: list[tuple[str, ImageFont.ImageFont, tuple[int, int, int]]] = []
            logical_lines: list[tuple[str, str]] = []

            header_text = f"Trang {idx} ({Path(page['image_path']).name})"
            rendered_blocks.append((header_text, header_font, (90, 95, 105)))
            logical_lines.append(("vi", header_text))

            if ocr_lines:
                ocr_text = " | ".join(ocr_lines)
                ocr_full = f"[OCR] {ocr_text}"
                has_hangul = bool(re.search(r"[\uac00-\ud7af]", ocr_full))
                ocr_font = kr_font if has_hangul else cjk_font
                ocr_kind = "kr" if has_hangul else "cjk"
                ocr_wrapped = _wrap_unicode_line(ocr_full, ocr_font, text_width, dummy_draw)
                for wrapped in ocr_wrapped:
                    rendered_blocks.append((wrapped, ocr_font, (25, 25, 30)))
                    logical_lines.append((ocr_kind, wrapped))
            else:
                no_dlg = "[OCR] (Không có hội thoại)"
                rendered_blocks.append((no_dlg, vi_font, (130, 130, 140)))
                logical_lines.append(("vi", no_dlg))

            if translated_vi:
                clean_vi_lines = [
                    re.sub(r"^\s*[-•–—]\s+", "", para.strip())
                    .replace("【", "[")
                    .replace("】", "]")
                    for para in translated_vi.splitlines()
                    if para.strip()
                ]
                vi_full = "[Dịch] " + "\n".join(clean_vi_lines)
                vi_wrapped = _wrap_unicode_line(vi_full, vi_font, text_width, dummy_draw)
                for wrapped in vi_wrapped:
                    rendered_blocks.append((wrapped, vi_font, (12, 74, 150)))
                for v_idx, raw_vi in enumerate(clean_vi_lines):
                    logical_lines.append(("vi", f"[Dịch] {raw_vi}" if v_idx == 0 else raw_vi))
            elif not ocr_only and ocr_lines:
                no_vi = "(Không có hội thoại)"
                rendered_blocks.append((no_vi, vi_font, (130, 130, 140)))
                logical_lines.append(("vi", no_vi))

            line_h = 30
            card_h = 24 + len(rendered_blocks) * line_h + 16
            canvas = Image.new("RGB", (img.width, img.height + card_h), (247, 248, 250))
            canvas.paste(img, (0, 0))
            art_h = img.height
            img.close()

            draw = ImageDraw.Draw(canvas)
            draw.line([(0, art_h), (canvas.width, art_h)], fill=(210, 214, 220), width=2)
            y = art_h + 16
            for text_line, font_obj, color in rendered_blocks:
                draw.text((padding_x, y), text_line, font=font_obj, fill=color)
                y += line_h

            if doc is not None:
                pdf_page = doc.new_page(width=canvas.width, height=canvas.height)
                buf = io.BytesIO()
                if compact and max(canvas.width, canvas.height) <= 65000:
                    canvas.save(buf, "JPEG", quality=90, optimize=True, subsampling=0)
                else:
                    canvas.save(buf, "PNG", compress_level=6)
                pdf_page.insert_image(pdf_page.rect, stream=buf.getvalue())
                step = min(14, max(8, (canvas.height - art_h - 20) // max(1, len(logical_lines))))
                y_pos = art_h + 18
                for kind, line_text in logical_lines:
                    if kind == "kr" and kr_font_path:
                        fontfile = kr_font_path
                    elif kind == "cjk" and cjk_font_path:
                        fontfile = cjk_font_path
                    else:
                        fontfile = vi_font_path
                    if fontfile:
                        pdf_page.insert_text(
                            (28, y_pos),
                            line_text,
                            fontsize=5,
                            fontname={"vi": "F0", "cjk": "F1", "kr": "F2"}.get(kind, "F0"),
                            fontfile=fontfile,
                            render_mode=3,
                        )
                    y_pos += step
                canvas.close()
            else:
                fallback_imgs.append(canvas)

        if doc is not None:
            doc.save(str(pdf_path), deflate=True)
            return pdf_path

        fallback_imgs[0].save(
            str(pdf_path),
            "PDF",
            resolution=100.0,
            save_all=True,
            append_images=fallback_imgs[1:],
        )
        return pdf_path
    finally:
        if doc is not None:
            doc.close()
        for im in fallback_imgs:
            im.close()


def translate_and_apply(
    *,
    url: str | None = None,
    images_dir: str | Path | None = None,
    output_dir: str | Path = "./comic_output",
    lang: str = "auto",
    make_pdf: bool = False,
    ocr_only: bool = False,
    engine: str = "auto",
    api_key: str | None = None,
    max_pages: int | None = None,
    merge_slices: bool = True,
    apply_viet_hoa: bool = True,
    viet_hoa_output: str | Path | None = None,
    stitch: bool = True,
    compact: bool = True,
    progress=print,
    review=None,
    review_all: bool = False,
) -> dict:
    """Thực thi toàn bộ luồng: tải/đọc ảnh -> OCR/dịch -> xuất PDF -> Việt hóa nội dung tranh."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ocr_dir = out_dir / "ocr_output"
    ocr_dir.mkdir(parents=True, exist_ok=True)

    resolved_lang = resolve_lang(lang, url)
    resolved_key = load_gemini_api_key(api_key)
    chosen_engine = choose_engine(engine, resolved_lang, resolved_key, ocr_only=ocr_only)

    if url:
        raw_dir = out_dir / "raw_pages"
        dl_meta: dict = {}
        title, raw_files = download_from_url(
            url, raw_dir, max_pages=max_pages, progress=progress, meta_out=dl_meta
        )
        if lang == "auto":
            hinted = _lang_from_hint(dl_meta.get("lang_hint"))
            if hinted:
                resolved_lang = hinted
            elif re.search(r"[\uac00-\ud7af]", title):
                resolved_lang = "kor"
    elif images_dir:
        src_dir = Path(images_dir)
        if not src_dir.exists():
            raise FileNotFoundError(f"Không tìm thấy thư mục ảnh: {src_dir}")
        title = src_dir.name
        raw_files = collect_local_images(src_dir, max_pages=max_pages)
    else:
        raise ValueError("Cần truyền `url` hoặc `images_dir`.")

    if not raw_files:
        raise ValueError("Không có ảnh nào để xử lý.")

    pages = maybe_merge_slices(
        raw_files,
        scenes_dir=out_dir / "scenes",
        enabled=merge_slices,
        progress=progress,
    )
    if max_pages and max_pages > 0:
        pages = pages[:max_pages]

    progress(f"Bắt đầu OCR {len(pages)} trang (engine={chosen_engine}, lang={resolved_lang})...")
    pages_data: list[dict] = []

    if chosen_engine == "gemini":
        gemini_map = gemini_ocr_batch(
            pages,
            api_key=resolved_key,
            lang=resolved_lang,
            ocr_only=ocr_only,
            progress=progress,
        )
        for img_path in pages:
            item = gemini_map.get(str(img_path), {})
            pages_data.append(
                {
                    "image_path": str(img_path),
                    "ocr_lines": item.get("ocr_lines", []),
                    "translated_vi": item.get("translated_vi", ""),
                }
            )
    else:
        for idx, img_path in enumerate(pages, 1):
            progress(f"OCR [{idx}/{len(pages)}] {img_path.name}...")
            lines = tesseract_ocr_image(str(img_path), lang=resolved_lang)
            dialogue = [line for line in lines if is_dialogue(line, lang=resolved_lang)]
            if not dialogue:
                dialogue = lines[:12]
            pages_data.append(
                {
                    "image_path": str(img_path),
                    "ocr_lines": dialogue,
                    "translated_vi": "",
                }
            )

    full_dialogue_sections: list[str] = []
    for idx, page in enumerate(pages_data, 1):
        img_path = Path(page["image_path"])
        ocr_lines = page["ocr_lines"]
        translated_vi = page["translated_vi"]

        page_txt = ocr_dir / f"{img_path.stem}_ocr.txt"
        with open(page_txt, "w", encoding="utf-8") as f:
            f.write("\n".join(ocr_lines))
            if translated_vi and not ocr_only:
                f.write("\n\n[Dịch tiếng Việt]\n" + translated_vi + "\n")

        full_dialogue_sections.append(f"=== PAGE {idx} ({img_path.name}) ===")
        if ocr_lines:
            full_dialogue_sections.extend(ocr_lines)
        else:
            full_dialogue_sections.append("(Không có hội thoại)")
        if translated_vi and not ocr_only:
            full_dialogue_sections.append(f"-> VI: {translated_vi}")
        full_dialogue_sections.append("")

    full_txt_path = ocr_dir / "full_dialogue.txt"
    full_txt_path.write_text("\n".join(full_dialogue_sections), encoding="utf-8")

    json_path = ocr_dir / "ocr_results.json"
    json_path.write_text(
        json.dumps(
            {
                "title": title,
                "lang": resolved_lang,
                "engine": chosen_engine,
                "pages": pages_data,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    progress(f"Đã lưu kết quả OCR: {full_txt_path}")

    has_translation = any((p.get("translated_vi") or "").strip() for p in pages_data)
    should_apply = apply_viet_hoa and not ocr_only and has_translation
    should_make_pdf = make_pdf or (bool(url) and not ocr_only) or should_apply

    pdf_path: Path | None = None
    viet_hoa_pdf: Path | None = None

    if should_make_pdf:
        pdf_name = f"{safe_filename(title)}.pdf"
        pdf_path = out_dir / pdf_name
        progress(f"Đang tạo PDF bản dịch: {pdf_path.name}...")
        create_ocr_pdf(pages_data, pdf_path, ocr_only=ocr_only, compact=compact)
        progress(f"Đã tạo PDF bản dịch: {pdf_path}")

    if should_apply and pdf_path is not None:
        from viet_hoa import convert

        progress("Đang đưa PDF đã dịch sang bộ Việt hóa để thay chữ lên tranh...")
        viet_hoa_pdf = convert(
            pdf_path,
            dst=viet_hoa_output,
            progress=progress,
            review=review,
            automatic=True,
            review_all=review_all,
            stitch=stitch,
            compact=compact,
        )
        progress(f"Đã xuất PDF Việt hóa hoàn chỉnh: {viet_hoa_pdf}")

    return {
        "title": title,
        "engine": chosen_engine,
        "lang": resolved_lang,
        "full_txt_path": full_txt_path,
        "json_path": json_path,
        "translated_pdf_path": pdf_path,
        "viet_hoa_pdf_path": viet_hoa_pdf,
    }


def run_pipeline(args: argparse.Namespace) -> dict:
    return translate_and_apply(
        url=args.url,
        images_dir=args.images_dir,
        output_dir=args.output_dir,
        lang=args.lang,
        make_pdf=args.make_pdf,
        ocr_only=args.ocr_only,
        engine=args.engine,
        api_key=args.api_key,
        max_pages=args.max_pages,
        merge_slices=not args.no_merge_slices,
        apply_viet_hoa=not args.no_viet_hoa,
        viet_hoa_output=args.viet_hoa_output,
        stitch=not args.no_stitch,
        compact=not args.lossless,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Tải truyện đa nguồn / đọc thư mục ảnh, OCR, dịch và Việt hóa trực tiếp PDF."
    )
    source_group = parser.add_mutually_exclusive_group(required=True)
    source_group.add_argument(
        "--url", help="Link chapter (Kuaikan, Manhuagui, MangaDex, HTML…) để tự động tải ảnh"
    )
    source_group.add_argument("--images-dir", help="Thư mục chứa sẵn các trang ảnh")

    parser.add_argument(
        "--output-dir",
        default="./comic_output",
        help="Nơi lưu kết quả (mặc định: ./comic_output)",
    )
    parser.add_argument(
        "--lang",
        default="auto",
        help="Ngôn ngữ OCR: eng, chi_sim hoặc auto (mặc định: auto)",
    )
    parser.add_argument(
        "--make-pdf",
        action="store_true",
        help="Tạo file PDF trung gian (ảnh + bảng [OCR]/[Dịch])",
    )
    parser.add_argument(
        "--ocr-only",
        action="store_true",
        help="Chỉ OCR nguyên văn, bỏ qua bước dịch tiếng Việt",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "tesseract", "gemini"],
        default="auto",
        help="Engine OCR (mặc định: auto)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="Gemini API Key (tùy chọn, mặc định đọc từ GEMINI_API_KEY hoặc config.json)",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Giới hạn số ảnh tải/xử lý (tùy chọn, mặc định lấy toàn bộ)",
    )
    parser.add_argument(
        "--no-merge-slices",
        action="store_true",
        help="Không tự ghép lát cắt dọc trước khi OCR",
    )
    parser.add_argument(
        "--no-viet-hoa",
        action="store_true",
        help="Chỉ tạo PDF bản dịch ở chân trang, không chạy bước thay chữ lên tranh",
    )
    parser.add_argument(
        "--no-stitch",
        action="store_true",
        help="Không nối liền các trang sau khi cắt bỏ bảng [OCR]/[Dịch]",
    )
    parser.add_argument(
        "--lossless",
        action="store_true",
        help="Xuất ảnh PNG không nén thay vì JPEG nén nhẹ (file sẽ nặng hơn nhiều)",
    )
    parser.add_argument(
        "-o",
        "--viet-hoa-output",
        default=None,
        help="Đường dẫn file PDF Việt hóa đầu ra (tùy chọn)",
    )
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    run_pipeline(args)


if __name__ == "__main__":
    main()
