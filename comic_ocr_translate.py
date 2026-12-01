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
import io
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.parse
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


AI_PROVIDERS: dict[str, dict] = {
    "gemini": {
        "label": "Gemini (Google AI)",
        "api_style": "gemini",
        "env_vars": ("GEMINI_API_KEY",),
        "default_base_url": "https://generativelanguage.googleapis.com",
        "default_models": [
            "gemini-2.5-flash",
            "gemini-3.5-flash",
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
        ],
        "requires_key": True,
        "custom_url": False,
        "key_label": "Gemini API Key",
        "key_hint": "Lấy API key tại aistudio.google.com (mã hóa lưu riêng cho Windows).",
    },
    "openai": {
        "label": "OpenAI / Codex (GPT)",
        "api_style": "openai_compat",
        "env_vars": ("OPENAI_API_KEY",),
        "default_base_url": "https://api.openai.com/v1",
        "default_models": [
            "gpt-4.1-mini",
            "gpt-5-mini",
            "gpt-4o-mini",
            "gpt-4o",
            "gpt-4.1",
            "gpt-5",
        ],
        "requires_key": True,
        "custom_url": False,
        "key_label": "OpenAI API Key",
        "key_hint": "Dùng OpenAI API Key (platform.openai.com) cho các model GPT / Codex.",
    },
    "claude": {
        "label": "Claude (Anthropic)",
        "api_style": "anthropic",
        "env_vars": ("ANTHROPIC_API_KEY",),
        "default_base_url": "https://api.anthropic.com/v1",
        "default_models": [
            "claude-sonnet-5-5",
            "claude-haiku-5-5",
            "claude-opus-5-5",
            "claude-3-5-sonnet-20241022",
            "claude-3-5-haiku-20241022",
        ],
        "requires_key": True,
        "custom_url": False,
        "key_label": "Claude API Key",
        "key_hint": "Dùng Anthropic API Key (platform.claude.com / console.anthropic.com).",
    },
    "xai": {
        "label": "Grok (xAI)",
        "api_style": "openai_compat",
        "env_vars": ("XAI_API_KEY",),
        "default_base_url": "https://api.x.ai/v1",
        "default_models": [
            "grok-4.7",
            "grok-2-vision-1212",
        ],
        "requires_key": True,
        "custom_url": False,
        "key_label": "xAI (Grok) API Key",
        "key_hint": "Dùng xAI API Key (console.x.ai) hỗ trợ Grok Vision.",
    },
    "openrouter": {
        "label": "OpenRouter (Đa model)",
        "api_style": "openai_compat",
        "env_vars": ("OPENROUTER_API_KEY",),
        "default_base_url": "https://openrouter.ai/api/v1",
        "default_models": [
            "google/gemini-2.5-flash",
            "openai/gpt-4.1-mini",
            "anthropic/claude-sonnet-5-5",
            "qwen/qwen2.5-vl-72b-instruct",
        ],
        "requires_key": True,
        "custom_url": False,
        "key_label": "OpenRouter API Key",
        "key_hint": "1 API key OpenRouter dùng nhiều model (GPT, Claude, Gemini, Qwen VL…).",
    },
    "custom": {
        "label": "Custom API (OpenAI-Compatible)",
        "api_style": "openai_compat",
        "env_vars": ("CUSTOM_AI_API_KEY",),
        "default_base_url": "http://localhost:11434/v1",
        "default_models": [
            "qwen2.5vl:7b",
            "gemma3:12b",
            "gpt-4.1-mini",
        ],
        "requires_key": False,
        "custom_url": True,
        "key_label": "API Key (tùy chọn với server nội bộ)",
        "key_hint": "Hỗ trợ Groq, Qwen/DashScope, Ollama, LM Studio, Proxy chuẩn OpenAI.",
    },
}


def _read_secret_dict() -> dict:
    sec = _secret_path()
    if sys.platform == "win32" and sec.exists():
        try:
            raw = _dpapi_crypt(sec.read_bytes(), encrypt=False)
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _read_json_dict(path: Path) -> dict:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _default_ai_settings() -> dict:
    return {
        "active_provider": "gemini",
        "providers": {
            pid: {
                "api_key": "",
                "model": "",
                "base_url": meta["default_base_url"] if meta.get("custom_url") else "",
            }
            for pid, meta in AI_PROVIDERS.items()
        },
    }


def _merge_settings_source(target: dict, src: dict) -> None:
    if not isinstance(src, dict):
        return
    active = str(src.get("active_provider") or "").strip().lower()
    if active in AI_PROVIDERS:
        target["active_provider"] = active

    legacy_gemini = str(src.get("gemini_api_key") or "").strip()
    if legacy_gemini and not target["providers"]["gemini"]["api_key"]:
        target["providers"]["gemini"]["api_key"] = legacy_gemini

    raw_providers = src.get("providers")
    if isinstance(raw_providers, dict):
        for pid, entry in raw_providers.items():
            if pid not in AI_PROVIDERS or not isinstance(entry, dict):
                continue
            dst = target["providers"][pid]
            if str(entry.get("api_key") or "").strip():
                dst["api_key"] = str(entry["api_key"]).strip()
            if "model" in entry:
                dst["model"] = str(entry.get("model") or "").strip()
            if "base_url" in entry and str(entry.get("base_url") or "").strip():
                dst["base_url"] = str(entry["base_url"]).strip()


def load_ai_settings() -> dict:
    settings = _default_ai_settings()
    sources = [
        _read_json_dict(REPO_ROOT / "config.json"),
        _read_json_dict(_user_config_path()),
        _read_json_dict(_config_path()),
        _read_secret_dict(),
    ]
    for src in sources:
        _merge_settings_source(settings, src)
    return settings


def save_ai_settings(
    provider: str = "gemini",
    api_key: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    *,
    set_active: bool = True,
    clear_empty_key: bool = False,
) -> Path:
    pid = provider if provider in AI_PROVIDERS else "gemini"
    raw_store = _read_secret_dict()
    if not raw_store:
        raw_store = _read_json_dict(_user_config_path())
    if not isinstance(raw_store, dict):
        raw_store = {}

    providers_map = raw_store.get("providers")
    if not isinstance(providers_map, dict):
        providers_map = {}
    entry = providers_map.get(pid)
    if not isinstance(entry, dict):
        entry = {}

    if api_key is not None:
        clean_key = api_key.strip()
        if clean_key:
            entry["api_key"] = clean_key
        elif clear_empty_key:
            entry["api_key"] = ""
    if model is not None:
        entry["model"] = model.strip()
    if base_url is not None:
        entry["base_url"] = base_url.strip()

    providers_map[pid] = entry
    raw_store["providers"] = providers_map
    if set_active:
        raw_store["active_provider"] = pid

    gemini_entry_key = str((providers_map.get("gemini") or {}).get("api_key") or "").strip()
    if gemini_entry_key:
        raw_store["gemini_api_key"] = gemini_entry_key
    elif pid == "gemini" and clear_empty_key:
        raw_store.pop("gemini_api_key", None)

    if sys.platform == "win32":
        try:
            sec = _secret_path()
            sec.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(raw_store, ensure_ascii=False).encode("utf-8")
            sec.write_bytes(_dpapi_crypt(payload, encrypt=True))
            return sec
        except Exception:
            pass

    cfg_path = _user_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(raw_store, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg_path


def load_provider_api_key(provider: str = "gemini", cli_key: str | None = None) -> str | None:
    if cli_key and cli_key.strip():
        return cli_key.strip()
    pid = provider if provider in AI_PROVIDERS else "gemini"
    for env_name in AI_PROVIDERS[pid]["env_vars"]:
        env_val = os.environ.get(env_name, "").strip()
        if env_val:
            return env_val
    settings = load_ai_settings()
    saved_key = (settings["providers"][pid].get("api_key") or "").strip()
    return saved_key or None


def load_gemini_api_key(cli_key: str | None = None) -> str | None:
    return load_provider_api_key("gemini", cli_key=cli_key)


def save_gemini_api_key(api_key: str) -> Path | None:
    key = (api_key or "").strip()
    if not key:
        return None
    return save_ai_settings(provider="gemini", api_key=key, set_active=False)


def resolve_lang(lang_arg: str, url: str | None = None) -> str:
    if lang_arg and lang_arg != "auto":
        return lang_arg
    if url:
        low = url.lower()
        if "tw.manhuagui.com" in low:
            return "chi_tra"
        if "newtoki" in low or "manatoki" in low:
            return "kor"
        if "mangakatana" in low or "mangapark.pro" in low:
            return "eng"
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


def _resolve_auto_provider(
    cli_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> tuple[str, str | None]:
    settings = load_ai_settings()
    active = settings.get("active_provider", "gemini")
    if cli_key and cli_key.strip():
        pid = active if active in AI_PROVIDERS else "gemini"
        return pid, cli_key.strip()

    order = [active, "gemini", "openai", "claude", "xai", "openrouter", "custom"]
    seen: set[str] = set()
    for pid in order:
        if pid in seen or pid not in AI_PROVIDERS:
            continue
        seen.add(pid)
        key = load_provider_api_key(pid)
        if key:
            return pid, key
        if pid == "custom" and pid == active:
            saved = settings["providers"]["custom"]
            eff_url = (base_url or saved.get("base_url") or "").strip()
            eff_model = (model or saved.get("model") or "").strip()
            if eff_url and eff_model:
                return "custom", ""

    fallback_pid = active if active in AI_PROVIDERS else "gemini"
    return fallback_pid, None


def choose_engine(
    requested: str,
    lang: str,
    api_key: str | None,
    ocr_only: bool = False,
    *,
    base_url: str | None = None,
    model: str | None = None,
) -> str:
    if requested == "tesseract":
        if not has_tesseract(lang):
            raise RuntimeError(
                f"Đã chọn --engine tesseract nhưng chưa đủ gói ngôn ngữ '{lang}' "
                f"(trong tessdata/ hoặc tesseract PATH)."
            )
        return "tesseract"

    if requested in AI_PROVIDERS:
        meta = AI_PROVIDERS[requested]
        if meta["requires_key"] and not api_key:
            env_hint = ", ".join(meta["env_vars"])
            raise RuntimeError(
                f"Đã chọn AI Agent '{meta['label']}' nhưng chưa có API Key "
                f"(truyền --api-key, biến môi trường {env_hint}, hoặc nhập trên giao diện)."
            )
        if requested == "custom":
            settings = load_ai_settings()["providers"]["custom"]
            eff_url = (base_url or settings.get("base_url") or "").strip()
            eff_model = (model or settings.get("model") or "").strip()
            if not eff_url or not eff_model:
                raise RuntimeError(
                    "Đã chọn Custom API nhưng thiếu Base URL hoặc tên Model "
                    "(truyền --base-url và --model hoặc nhập trên giao diện)."
                )
        return requested

    if requested != "auto":
        raise RuntimeError(f"Engine không hợp lệ: {requested!r}")

    auto_pid, auto_key = _resolve_auto_provider(cli_key=api_key, base_url=base_url, model=model)
    custom_cfg = load_ai_settings()["providers"]["custom"]
    has_custom = (
        auto_pid == "custom"
        and bool((base_url or custom_cfg.get("base_url") or "").strip())
        and bool((model or custom_cfg.get("model") or "").strip())
    )
    has_provider = bool(auto_key) or has_custom

    if not ocr_only:
        if has_provider:
            return auto_pid
        raise RuntimeError(
            "Chưa có API Key để OCR và dịch sang tiếng Việt.\n"
            "- Chọn AI Agent (Gemini, OpenAI/Codex, Claude, Grok, OpenRouter hoặc Custom API) "
            "và nhập API Key trên giao diện, hoặc đặt biến môi trường (GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY…).\n"
            "- Nếu chỉ muốn OCR nguyên văn không dịch, dùng thêm cờ --ocr-only hoặc --engine tesseract."
        )
    if has_tesseract(lang):
        return "tesseract"
    if has_provider:
        return auto_pid
    raise RuntimeError(
        "Không tìm thấy Tesseract OCR cho ngôn ngữ này lẫn API Key.\n"
        "- Để OCR + dịch tự động: thiết lập API Key cho Gemini/OpenAI/Claude/OpenRouter.\n"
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
    timeout: int = 120,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    body = json.dumps(payload).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "VietHoaTruyen/1.0",
    }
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


def _sanitize_err_text(text: str, api_key: str | None = None) -> str:
    cleaned = re.sub(r"(key|api[_-]?key)=[^&\s]+", r"\1=***", text or "", flags=re.I)
    cleaned = re.sub(r"Bearer\s+\S+", "Bearer ***", cleaned, flags=re.I)
    if api_key and api_key.strip():
        cleaned = cleaned.replace(api_key.strip(), "***")
    return cleaned


def _encode_image_for_api(
    img_path: Path,
    max_bytes: int = 4_200_000,
    max_dim: int = 7680,
) -> tuple[str, str]:
    ext = img_path.suffix.lower()
    mime_map = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
    }
    raw_bytes = img_path.stat().st_size
    with Image.open(img_path) as im:
        w, h = im.size
        if raw_bytes <= max_bytes and max(w, h) <= max_dim and ext in mime_map:
            return mime_map[ext], base64.b64encode(img_path.read_bytes()).decode("utf-8")

        work = im
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            work = work.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        if work.mode in ("RGBA", "LA", "P"):
            rgba = work.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            work = bg
        elif work.mode != "RGB":
            work = work.convert("RGB")

        for quality in (92, 85, 76):
            buf = io.BytesIO()
            work.save(buf, format="JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            if len(data) <= max_bytes or quality == 76:
                return "image/jpeg", base64.b64encode(data).decode("utf-8")

    return mime_map.get(ext, "image/jpeg"), base64.b64encode(img_path.read_bytes()).decode("utf-8")


def _build_vision_instruction(lang: str, ocr_only: bool) -> str:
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
            "5. QUY TẮC XƯNG HÔ & GIỚI TÍNH (BẮT BUỘC):\n"
            "   - Quan sát trực tiếp hình vẽ nhân vật (nam hay nữ, tuổi tác, trang phục) và ĐUÔI BÓNG THOẠI để xác định đúng ai đang nói với ai trên từng khung tranh.\n"
            "   - TUYỆT ĐỐI không gọi nhân vật nữ là 'huynh', 'ca', 'anh', 'hắn', và không để nhân vật nam tự xưng 'muội' hay 'thiếp'.\n"
            "   - KHÔNG tự ý thêm 'huynh'/'muội'/'tỷ'/'đệ' khi bản gốc chỉ gọi bằng tôn hiệu/chức danh "
            "(vd: 세존 = Thế Tôn / người, 사존 = Sư tôn / người, 선자 = Tiên tử, 님 = ngài / người). "
            "Chỉ dùng 'huynh'/'ca' khi bản gốc rõ ràng có từ chỉ anh/huynh nam (오라버니, 형, 사형, 兄, 师兄) nói với nhân vật nam.\n"
            "   - Khi đệ tử/hậu bối nói với sư tôn/tiền bối thì xưng 'đệ tử'/'đồ nhi'/'ta' đúng giới tính người nói trên tranh; "
            "nếu đổi cặp nhân vật đối thoại so với trang trước, phải đổi lại xưng hô theo đúng giới tính mới.\n"
        )
    )

    return (
        f"Bạn là hệ thống OCR truyện tranh/webtoon chuyên nghiệp (ngôn ngữ gốc ưu tiên: {lang_label}).\n"
        "Nhiệm vụ cho từng ảnh được gửi theo thứ tự:\n"
        "1. CHỈ đọc lời thoại nằm trong bóng thoại (speech bubbles), hộp dẫn truyện (narration boxes) và bảng thông báo hệ thống/game.\n"
        "2. BỎ QUA hoàn toàn chữ hiệu ứng âm thanh vẽ tay (SFX như 轰, 啪, 吼, 砰, 嗡, 哔, 呼, 飒, 哈, 쾅, 퍽, 후, 쓱, 탁), "
        "logo tên truyện thư pháp lớn (ví dụ: 全职剑修), dòng credit (原著, 编剧, 分镜, 主笔, 助手, 制作方), "
        "watermark/cảnh báo bản quyền/banner quảng cáo tên miền web truyện "
        "(快看漫画, 未经许可，不能转载。一经发现，必追究法律责任。, 뉴토끼, 뉴엑스툰, 마나토끼, 툰코, 툰코웹툰, TOON, newtoki, newxtoon, "
        "câu quảng cáo kiểu '이 작품은 툰코에서 이어서 보실 수 있습니다' hoặc '주소창에 ... 검색하세요'), "
        "và chữ nền/môi trường (chữ trên lịch, tường, bảng hiệu, biển chỉ đường, màn hình điện thoại/ti vi, chữ nghiêng bối cảnh). "
        "Nếu trang chỉ có SFX, tiêu đề, banner web hoặc chữ nền mà không có bóng thoại/hộp thoại thì trả về 'ocr_lines': [], 'translated_vi': \"\".\n"
        "3. Sắp xếp các dòng chữ theo thứ tự đọc tự nhiên từ trên xuống dưới, trả về trong mảng 'ocr_lines'.\n"
        f"{translate_rule}"
        "BẮT BUỘC trả về JSON hợp lệ theo đúng schema sau (không kèm giải thích):\n"
        "{\n"
        "  \"items\": [\n"
        "    {\n"
        "      \"image_index\": 0,\n"
        "      \"ocr_lines\": [\"dòng 1\", \"dòng 2\"],\n"
        "      \"translated_vi\": \"bản dịch tiếng Việt\"\n"
        "    }\n"
        "  ]\n"
        "}"
    )


def _extract_json_payload(raw_text: str):
    content = (raw_text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", content, flags=re.I)
    if fence:
        content = fence.group(1).strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        for idx, ch in enumerate(content):
            if ch in "{[":
                try:
                    obj, _ = decoder.raw_decode(content[idx:])
                    return obj
                except json.JSONDecodeError:
                    continue
        raise


def _parse_ocr_items(raw_text: str, chunk_len: int) -> dict[int, dict]:
    parsed = _extract_json_payload(raw_text)
    if isinstance(parsed, dict):
        items = None
        for key in ("items", "results", "pages", "data"):
            if isinstance(parsed.get(key), list):
                items = parsed[key]
                break
        if items is None:
            if chunk_len == 1 and ("ocr_lines" in parsed or "translated_vi" in parsed):
                single = dict(parsed)
                single.setdefault("image_index", 0)
                items = [single]
            else:
                list_vals = [
                    v
                    for v in parsed.values()
                    if isinstance(v, list) and (not v or all(isinstance(el, dict) for el in v))
                ]
                if len(list_vals) == 1:
                    items = list_vals[0]
        parsed = items

    if not isinstance(parsed, list) or len(parsed) != chunk_len:
        raise ValueError("Số kết quả OCR không khớp với số ảnh")

    by_idx: dict[int, dict] = {}
    for pos, raw_item in enumerate(parsed):
        if not isinstance(raw_item, dict):
            raise ValueError("Phần tử kết quả OCR không phải object")
        idx = raw_item.get("image_index", pos if chunk_len == 1 else None)
        lines = raw_item.get("ocr_lines")
        if isinstance(lines, str):
            lines = [ln.strip() for ln in lines.splitlines() if ln.strip()]
        trans = raw_item.get("translated_vi")
        if isinstance(trans, list) and all(isinstance(x, str) for x in trans):
            trans = "\n".join(x.strip() for x in trans if x.strip())
        if (
            type(idx) is not int
            or idx not in range(chunk_len)
            or idx in by_idx
            or not isinstance(lines, list)
            or not all(isinstance(line, str) for line in lines)
            or not isinstance(trans, str)
        ):
            raise ValueError("Cấu trúc kết quả OCR không hợp lệ")
        by_idx[idx] = {
            "image_index": idx,
            "ocr_lines": lines,
            "translated_vi": trans,
        }
    return by_idx


def _build_openai_compat_endpoint(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if re.search(r"/v\d+(alpha|beta)?$", url):
        return url + "/chat/completions"
    return url + "/v1/chat/completions"


def _build_anthropic_endpoint(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if url.endswith("/messages"):
        return url
    if re.search(r"/v\d+$", url):
        return url + "/messages"
    return url + "/v1/messages"


def _extract_gemini_text(response_json: dict) -> str:
    candidate = response_json["candidates"][0]
    if candidate.get("finishReason", "STOP") != "STOP":
        raise ValueError(f"finishReason={candidate['finishReason']}")
    parts_out = candidate["content"]["parts"]
    text = "".join(
        part.get("text", "") for part in parts_out if not part.get("thought")
    ).strip()
    if not text:
        raise ValueError("Gemini trả về nội dung rỗng")
    return text


def _extract_openai_text(response_json: dict) -> str:
    choices = response_json.get("choices") or []
    if not choices:
        raise ValueError("API không trả về choices")
    choice = choices[0]
    finish = choice.get("finish_reason")
    if finish in ("length", "content_filter"):
        raise ValueError(f"finish_reason={finish}")
    msg = choice.get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        content = "".join(
            str(blk.get("text") or "")
            for blk in content
            if isinstance(blk, dict) and blk.get("type") in ("text", "output_text")
        )
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Phản hồi message.content rỗng")
    return content.strip()


def _extract_anthropic_text(response_json: dict) -> str:
    if response_json.get("stop_reason") == "max_tokens":
        raise ValueError("stop_reason=max_tokens")
    blocks = response_json.get("content") or []
    text = "".join(
        str(b.get("text") or "")
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    ).strip()
    if not text:
        raise ValueError("Claude trả về nội dung rỗng")
    return text


def _build_provider_request(
    provider: str,
    model_name: str,
    prompt_text: str,
    encoded_images: list[tuple[str, str, str]],
    api_key: str,
    base_url: str,
):
    meta = AI_PROVIDERS[provider]
    style = meta["api_style"]

    if style == "gemini":
        parts: list[dict] = [{"text": prompt_text}]
        for idx, (fname, mime_type, b64_data) in enumerate(encoded_images):
            parts.append({"text": f"--- Ảnh thứ {idx} ({fname}) ---"})
            parts.append({"inline_data": {"mime_type": mime_type, "data": b64_data}})
        root_url = (base_url or meta["default_base_url"]).strip().rstrip("/")
        api_url = f"{root_url}/v1beta/models/{model_name}:generateContent"
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.1,
                "responseMimeType": "application/json",
            },
        }
        headers = {"x-goog-api-key": api_key}
        return api_url, payload, headers, _extract_gemini_text

    if style == "anthropic":
        content_parts: list[dict] = [{"type": "text", "text": prompt_text}]
        for idx, (fname, mime_type, b64_data) in enumerate(encoded_images):
            content_parts.append({"type": "text", "text": f"--- Ảnh thứ {idx} ({fname}) ---"})
            content_parts.append(
                {
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime_type, "data": b64_data},
                }
            )
        api_url = _build_anthropic_endpoint(base_url or meta["default_base_url"])
        payload = {
            "model": model_name,
            "max_tokens": 4096,
            "temperature": 0.1,
            "messages": [{"role": "user", "content": content_parts}],
        }
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }
        return api_url, payload, headers, _extract_anthropic_text

    # openai_compat: openai, xai, openrouter, custom
    content_parts = [{"type": "text", "text": prompt_text}]
    for idx, (fname, mime_type, b64_data) in enumerate(encoded_images):
        content_parts.append({"type": "text", "text": f"--- Ảnh thứ {idx} ({fname}) ---"})
        img_obj: dict[str, str] = {"url": f"data:{mime_type};base64,{b64_data}"}
        if provider in ("openai", "xai", "openrouter"):
            img_obj["detail"] = "high"
        content_parts.append({"type": "image_url", "image_url": img_obj})

    api_url = _build_openai_compat_endpoint(base_url or meta["default_base_url"])
    payload: dict = {
        "model": model_name,
        "messages": [{"role": "user", "content": content_parts}],
    }
    if not re.match(r"^(?:.*/)?(gpt-5|o1|o3|o4)\b", model_name, flags=re.I):
        payload["temperature"] = 0.1
    if provider in ("openai", "openrouter", "xai"):
        payload["response_format"] = {"type": "json_object"}
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider == "openrouter":
        headers["HTTP-Referer"] = "https://github.com/kenzings-ng/VietHoaTruyen"
        headers["X-Title"] = "VietHoaTruyen"
    return api_url, payload, headers, _extract_openai_text


def _is_auth_fatal(status: int, resp_text: str) -> bool:
    if status == 401:
        return True
    low = (resp_text or "").lower()
    return any(
        tok in low
        for tok in (
            "api_key_invalid",
            "invalid_api_key",
            "incorrect api key",
            "authentication_error",
            "invalid x-api-key",
        )
    )


def _send_provider_chunk(
    provider: str,
    model_candidates: list[str],
    prompt_text: str,
    encoded_images: list[tuple[str, str, str]],
    api_key: str,
    base_url: str,
    timeout: int = 120,
) -> str:
    meta = AI_PROVIDERS[provider]
    last_err = ""
    for model_name in model_candidates:
        api_url, payload, headers, extractor = _build_provider_request(
            provider=provider,
            model_name=model_name,
            prompt_text=prompt_text,
            encoded_images=encoded_images,
            api_key=api_key,
            base_url=base_url,
        )
        cur_payload = dict(payload)
        for attempt in range(2):
            try:
                status, resp_text = _post_json(
                    api_url,
                    cur_payload,
                    timeout=timeout,
                    extra_headers=headers,
                )
                if status == 200:
                    response_json = json.loads(resp_text)
                    return extractor(response_json)

                safe_body = _sanitize_err_text(resp_text[:240], api_key)
                last_err = f"{model_name} ({status}): {safe_body}"

                if _is_auth_fatal(status, resp_text):
                    raise RuntimeError(
                        f"{meta['label']} từ chối API Key ({status}): {safe_body}"
                    )

                low_resp = resp_text.lower()
                if status == 413 or "too large" in low_resp or "request_too_large" in low_resp:
                    raise ValueError(f"Gói ảnh quá lớn ({status}): {safe_body}")

                if status == 400 and meta["api_style"] == "openai_compat":
                    stripped = False
                    if "temperature" in low_resp and "temperature" in cur_payload:
                        cur_payload.pop("temperature", None)
                        stripped = True
                    if ("response_format" in low_resp or "json_object" in low_resp) and "response_format" in cur_payload:
                        cur_payload.pop("response_format", None)
                        stripped = True
                    if stripped:
                        continue

                if status in (429, 503, 529):
                    time.sleep(2.0 * (attempt + 1))
                else:
                    break
            except RuntimeError:
                raise
            except Exception as exc:
                last_err = _sanitize_err_text(str(exc), api_key)
                time.sleep(1.0)

    raise RuntimeError(f"{meta['label']} OCR thất bại: {last_err}")


def vision_ocr_batch(
    image_paths: list[Path],
    provider: str = "gemini",
    api_key: str = "",
    lang: str = "chi_sim",
    ocr_only: bool = False,
    chunk_size: int = 5,
    model: str | None = None,
    base_url: str | None = None,
    progress=print,
) -> dict[str, dict]:
    """OCR (và dịch tiếng Việt nếu không bật --ocr-only) theo từng batch ảnh qua AI API đã chọn."""
    pid = provider if provider in AI_PROVIDERS else "gemini"
    meta = AI_PROVIDERS[pid]
    clean_model = (model or "").strip()
    if clean_model == "(Tự động)":
        clean_model = ""
    if clean_model:
        model_candidates = [clean_model]
    else:
        model_candidates = list(meta["default_models"])
    if not model_candidates:
        raise ValueError(f"Cần chỉ định tên Model cho {meta['label']}.")

    eff_base_url = (base_url or meta["default_base_url"]).strip()
    instruction = _build_vision_instruction(lang=lang, ocr_only=ocr_only)
    encoded_cache: dict[Path, tuple[str, str, str]] = {}

    def get_encoded(img_path: Path) -> tuple[str, str, str]:
        if img_path not in encoded_cache:
            mime_type, b64_data = _encode_image_for_api(img_path)
            encoded_cache[img_path] = (img_path.name, mime_type, b64_data)
        return encoded_cache[img_path]

    results: dict[str, dict] = {}
    prior_history: list[tuple[str, str]] = []
    total = len(image_paths)

    def process_chunk(chunk: list[Path], start: int, retry_single: bool = True) -> None:
        prompt_text = instruction
        if not ocr_only and prior_history:
            ctx_lines = "\n".join(f"- {src} => {dst}" for src, dst in prior_history[-10:])
            prompt_text += (
                "\nNGỮ CẢNH CÁC TRANG TRƯỚC (chỉ dùng để đồng nhất tên riêng, danh xưng, chiêu thức; "
                "khi sang cảnh/nhân vật mới phải đối chiếu lại hình vẽ & đuôi bóng thoại để chia đúng giới tính, "
                "TUYỆT ĐỐI không bê máy móc 'huynh'/'muội' sang nhân vật khác giới tính):\n"
                + ctx_lines
            )

        encoded_images = [get_encoded(p) for p in chunk]
        try:
            content = _send_provider_chunk(
                provider=pid,
                model_candidates=model_candidates,
                prompt_text=prompt_text,
                encoded_images=encoded_images,
                api_key=api_key,
                base_url=eff_base_url,
                timeout=120,
            )
            by_idx = _parse_ocr_items(content, len(chunk))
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
                f"{meta['label']} trả kết quả OCR lỗi cho trang {start + 1} ({chunk[0].name}): {exc}"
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
        progress(f"Đang gửi {meta['label']} OCR & dịch trang {start + 1}–{end}/{total}...")
        process_chunk(image_paths[start:end], start)
        if start + chunk_size < total:
            time.sleep(0.5)

    return results


def gemini_ocr_batch(
    image_paths: list[Path],
    api_key: str,
    lang: str = "chi_sim",
    ocr_only: bool = False,
    chunk_size: int = 5,
    progress=print,
) -> dict[str, dict]:
    """OCR (và dịch tiếng Việt nếu không bật --ocr-only) theo từng batch ảnh bằng Gemini Vision."""
    return vision_ocr_batch(
        image_paths=image_paths,
        provider="gemini",
        api_key=api_key,
        lang=lang,
        ocr_only=ocr_only,
        chunk_size=chunk_size,
        progress=progress,
    )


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
    model: str | None = None,
    base_url: str | None = None,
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
    settings = load_ai_settings()
    if engine in AI_PROVIDERS:
        resolved_key = load_provider_api_key(engine, cli_key=api_key)
    elif engine == "auto":
        _, resolved_key = _resolve_auto_provider(cli_key=api_key, base_url=base_url, model=model)
    else:
        resolved_key = api_key

    chosen_engine = choose_engine(
        engine,
        resolved_lang,
        resolved_key,
        ocr_only=ocr_only,
        base_url=base_url,
        model=model,
    )
    resolved_model = model
    resolved_base_url = base_url
    if chosen_engine in AI_PROVIDERS:
        resolved_key = load_provider_api_key(chosen_engine, cli_key=api_key)
        saved_provider_cfg = settings["providers"].get(chosen_engine, {})
        if not (resolved_model and resolved_model.strip()):
            resolved_model = saved_provider_cfg.get("model") or ""
        if not (resolved_base_url and resolved_base_url.strip()):
            resolved_base_url = saved_provider_cfg.get("base_url") or ""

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

    if chosen_engine in AI_PROVIDERS:
        ai_map = vision_ocr_batch(
            pages,
            provider=chosen_engine,
            api_key=resolved_key or "",
            lang=resolved_lang,
            ocr_only=ocr_only,
            chunk_size=5 if chosen_engine == "gemini" else 3,
            model=resolved_model,
            base_url=resolved_base_url,
            progress=progress,
        )
        for img_path in pages:
            item = ai_map.get(str(img_path), {})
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
        model=args.model,
        base_url=args.base_url,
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
        choices=["auto", "tesseract", *AI_PROVIDERS.keys()],
        default="auto",
        help="AI Agent / Engine OCR (mặc định: auto)",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="API Key cho AI Agent đã chọn (tùy chọn, mặc định đọc từ biến môi trường hoặc secrets.dat)",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="Tên model AI tùy chọn (vd: gemini-2.5-flash, gpt-4.1-mini, claude-sonnet-5-5)",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="Base URL tùy chọn cho OpenAI-Compatible / Proxy / Ollama",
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
