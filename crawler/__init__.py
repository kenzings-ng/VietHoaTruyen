"""Bộ tải ảnh chương truyện đa nguồn (Kuaikan, Manhuagui, Newtoki, MangaDex, MangaKatana, MangaPark, HTML/phân trang)."""

from __future__ import annotations

import urllib.parse
from pathlib import Path
from typing import Callable

from crawler import common, generic, kuaikan, mangadex, mangakatana, mangapark, manhuagui, newtoki

ExtractorFn = Callable[..., dict]

_EXTRACTORS: list[tuple[str, Callable[[str], bool], ExtractorFn]] = [
    ("Kuaikan Manhua", kuaikan.can_handle, kuaikan.extract_kuaikan_chapter),
    ("Manhuagui (gồm trang phân trang)", manhuagui.can_handle, manhuagui.extract_manhuagui_chapter),
    ("Newtoki / Manatoki", newtoki.can_handle, newtoki.extract_newtoki_chapter),
    ("MangaDex", mangadex.can_handle, mangadex.extract_mangadex_chapter),
    ("MangaKatana", mangakatana.can_handle, mangakatana.extract_mangakatana_chapter),
    ("MangaPark", mangapark.can_handle, mangapark.extract_mangapark_chapter),
]


def supported_sites() -> list[str]:
    return [name for name, _, _ in _EXTRACTORS] + ["Trang đọc truyện HTML/phân trang tổng quát"]


def download_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    """Tự động chọn crawler phù hợp theo domain URL và tải toàn bộ ảnh chương truyện."""
    clean_url = (url or "").strip()
    parsed = urllib.parse.urlparse(clean_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"URL không hợp lệ: {url!r}")

    for site_name, matcher, extractor in _EXTRACTORS:
        if matcher(clean_url):
            if progress:
                progress(f"Nguồn nhận diện: {site_name}")
            return extractor(
                clean_url, output_dir=output_dir, max_images=max_images, progress=progress
            )

    if progress:
        progress(f"Nguồn tổng quát ({parsed.netloc}): đang quét ảnh/phân trang...")
    return generic.extract_generic_chapter(
        clean_url, output_dir=output_dir, max_images=max_images, progress=progress
    )


__all__ = [
    "common",
    "download_chapter",
    "generic",
    "kuaikan",
    "mangadex",
    "mangakatana",
    "mangapark",
    "manhuagui",
    "newtoki",
    "supported_sites",
]
