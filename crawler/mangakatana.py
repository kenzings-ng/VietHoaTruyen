"""Tải toàn bộ ảnh chương truyện từ MangaKatana (đọc mảng JS `thzq` / `ytaw`)."""

from __future__ import annotations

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

_CHAPTER_PATH_RE = re.compile(r"/manga/[^/]+/c[^/?#]+", re.I)
_JS_ARRAY_PATTERNS = (
    re.compile(r"\bvar\s+thzq\s*=\s*\[(.*?)\]", re.I | re.S),
    re.compile(r"\bvar\s+ytaw\s*=\s*\[(.*?)\]", re.I | re.S),
)
_QUOTED_URL_RE = re.compile(r"""['"](https?://[^'"\s<>]+)['"]""", re.I)


def can_handle(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return "mangakatana.com" in host


def _extract_js_urls(page_html: str) -> list[str]:
    best: list[str] = []
    for pat in _JS_ARRAY_PATTERNS:
        m = pat.search(page_html)
        if not m:
            continue
        urls: list[str] = []
        seen: set[str] = set()
        for raw in _QUOTED_URL_RE.findall(m.group(1)):
            clean = html.unescape(raw.replace("\\/", "/").strip())
            if clean and clean not in seen and "/static/img/" not in clean.lower():
                seen.add(clean)
                urls.append(clean)
        if len(urls) > len(best):
            best = urls
    return best


def extract_mangakatana_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    if not _CHAPTER_PATH_RE.search(urllib.parse.urlparse(url).path):
        raise ValueError(
            "Link MangaKatana cần trỏ tới trang chapter cụ thể (dạng https://mangakatana.com/manga/.../c137)."
        )

    referer = origin_referer(url)
    page_html = fetch_text(url, timeout=25, referer=referer)
    img_urls = _extract_js_urls(page_html)

    if not img_urls:
        raise RuntimeError(
            "Không tìm thấy danh sách ảnh chương truyện trong HTML MangaKatana "
            "(trang có thể đang bật xác minh chống bot hoặc thay đổi cấu trúc)."
        )

    saved_items, total_images = save_chapter_images(
        [[u] for u in img_urls],
        output_dir=output_dir,
        referers=[url, referer, None],
        max_images=max_images,
        progress=progress,
        filename_prefix="page",
        max_workers=4,
        timeout=20,
    )

    title = clean_html_title(
        page_html,
        strip_suffixes=(
            r"\s*[-|｜]\s*MangaKatana.*$",
            r"\s*Read\s+Online.*$",
        ),
    )
    m_id = re.search(r"\.(\d+)/c([^/?#]+)", url, re.I)
    comic_id = f"{m_id.group(1)}_c{m_id.group(2)}" if m_id else "unknown"
    return {
        "site": "mangakatana",
        "comic_id": comic_id,
        "title": title or f"mangakatana_{comic_id}",
        "lang_hint": "en",
        "total_images": total_images,
        "images": saved_items,
    }
