"""Tải ảnh chương truyện từ MangaDex qua API công khai."""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from crawler.common import fetch_bytes, save_chapter_images

_UUID_RE = re.compile(
    r"/chapter/([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


def can_handle(url: str) -> bool:
    return "mangadex.org" in urllib.parse.urlparse(url).netloc.lower()


def extract_mangadex_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    m = _UUID_RE.search(url)
    if not m:
        raise ValueError(
            "Link MangaDex cần trỏ tới trang chapter (dạng https://mangadex.org/chapter/<id>)."
        )
    chapter_id = m.group(1)

    meta_raw, _ = fetch_bytes(
        f"https://api.mangadex.org/chapter/{chapter_id}?includes[]=manga",
        timeout=20,
    )
    meta = json.loads(meta_raw.decode("utf-8", errors="replace")).get("data") or {}
    attrs = meta.get("attributes") or {}
    chap_num = (attrs.get("chapter") or "").strip()
    chap_title = (attrs.get("title") or "").strip()
    translated_lang = (attrs.get("translatedLanguage") or "").strip().lower()

    manga_title = ""
    for rel in meta.get("relationships") or []:
        if rel.get("type") == "manga":
            tmap = ((rel.get("attributes") or {}).get("title") or {})
            manga_title = next(iter(tmap.values()), "").strip()
            break

    srv_raw, _ = fetch_bytes(f"https://api.mangadex.org/at-home/server/{chapter_id}", timeout=20)
    srv = json.loads(srv_raw.decode("utf-8", errors="replace"))
    base_url = (srv.get("baseUrl") or "").rstrip("/")
    ch = srv.get("chapter") or {}
    hash_val = ch.get("hash") or ""
    filenames = ch.get("data") or ch.get("dataSaver") or []
    mode = "data" if ch.get("data") else "data-saver"
    if not base_url or not hash_val or not filenames:
        raise RuntimeError("MangaDex không trả về danh sách ảnh cho chapter này.")

    specs = [[f"{base_url}/{mode}/{hash_val}/{fname}"] for fname in filenames]
    saved_items, total_images = save_chapter_images(
        specs,
        output_dir=output_dir,
        referers=["https://mangadex.org/", None],
        max_images=max_images,
        progress=progress,
        filename_prefix="page",
    )

    title_parts = [p for p in (manga_title, f"Ch.{chap_num}" if chap_num else "", chap_title) if p]
    return {
        "site": "mangadex",
        "comic_id": chapter_id,
        "title": " - ".join(title_parts) or f"mangadex_{chapter_id}",
        "lang_hint": translated_lang,
        "total_images": total_images,
        "images": saved_items,
    }
