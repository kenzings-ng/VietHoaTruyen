"""Tải toàn bộ ảnh chương truyện từ Newtoki / Manatoki (giải mã viewer Base64/HTML)."""

from __future__ import annotations

import base64
import html
import re
import urllib.parse
from pathlib import Path

from crawler.common import (
    clean_html_title,
    fetch_text,
    origin_referer,
    save_chapter_images,
)

_HOST_RE = re.compile(r"(?:^|\.)(?:newtoki\d*|manatoki\d*)\.", re.I)
_B64_VIEWER_RE = re.compile(r"var\s+s\s*=\s*['\"]([A-Za-z0-9+/=]{32,})['\"]")
_HTML_DATA_CHUNK_RE = re.compile(r"html_data\s*\+=\s*['\"]([^'\"]*)['\"]")
_IMG_SRC_RE = re.compile(
    r"""<img\b[^>]*\b(?:data-original|data-src|src)=["']([^"']+)["']""",
    re.I,
)
_SKIP_TOKENS = ("/bann/", "/theme/", "ntk-logo", "favicon", "avatar", ".gif", ".svg")


def can_handle(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return bool(_HOST_RE.search(host))


def _decode_viewer_html(page_html: str) -> str:
    # Kiểu mới (n15.newtoki.top): chuỗi HTML chứa các thẻ <img> được mã hóa Base64 trong `var s='...'`
    for m in _B64_VIEWER_RE.finditer(page_html):
        try:
            decoded = base64.b64decode(m.group(1)).decode("utf-8", errors="replace")
            if "<img" in decoded.lower():
                return decoded
        except Exception:
            continue

    # Kiểu cổ điển trên một số mirror Newtoki: cộng chuỗi `html_data+='...'` dạng %XX / hex
    chunks = _HTML_DATA_CHUNK_RE.findall(page_html)
    if chunks:
        joined = "".join(chunks)
        if "%" in joined:
            return urllib.parse.unquote(joined)
        if re.fullmatch(r"(?:[0-9a-fA-F]{2}\.?)+", joined):
            raw_hex = joined.replace(".", "")
            try:
                return bytes.fromhex(raw_hex).decode("utf-8", errors="replace")
            except Exception:
                pass
        return joined

    # Fallback: lấy trực tiếp phần viewer nếu HTML đã render sẵn
    viewer_match = re.search(
        r'id=["\']ntk-viewer-images["\'][^>]*>(.*?)<div[^>]+class=["\'][^"\']*view-',
        page_html,
        re.I | re.S,
    )
    return viewer_match.group(1) if viewer_match else ""


def extract_newtoki_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    referer = origin_referer(url)
    page_html = fetch_text(url, timeout=25, referer=referer)
    viewer_html = _decode_viewer_html(page_html)

    img_urls: list[str] = []
    seen: set[str] = set()
    for raw_src in _IMG_SRC_RE.findall(viewer_html):
        cand = urllib.parse.urljoin(url, html.unescape(raw_src.strip()))
        low = cand.lower()
        if not low.startswith(("http://", "https://")):
            continue
        if any(tok in low for tok in _SKIP_TOKENS):
            continue
        if cand not in seen:
            seen.add(cand)
            img_urls.append(cand)

    if not img_urls:
        raise RuntimeError(
            "Không trích xuất được danh sách ảnh từ Newtoki "
            "(trang có thể bật xác minh chống bot hoặc thay đổi cấu trúc viewer)."
        )

    saved_items, total_images = save_chapter_images(
        [[u] for u in img_urls],
        output_dir=output_dir,
        referers=[url, referer, None],
        max_images=max_images,
        progress=progress,
        filename_prefix="slice",
        max_workers=4,
        timeout=15,
    )

    title = clean_html_title(
        page_html,
        strip_suffixes=(r"\s*[-|｜]\s*(?:뉴토끼|마나토끼|북토끼).*$",),
    )
    m_id = re.search(r"/(\d+)(?:[/?#]|$)", url)
    comic_id = m_id.group(1) if m_id else "unknown"
    return {
        "site": "newtoki",
        "comic_id": comic_id,
        "title": title or f"newtoki_{comic_id}",
        "lang_hint": "kor",
        "total_images": total_images,
        "images": saved_items,
    }
