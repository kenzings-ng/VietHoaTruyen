"""Tải danh sách ảnh và tiêu đề chương từ link Kuaikan Manhua."""

from __future__ import annotations

import html
import json
import re
import urllib.parse
from pathlib import Path

from crawler.common import (
    clean_html_title,
    fetch_bytes,
    fetch_text,
    origin_referer,
    save_chapter_images,
)


def can_handle(url: str) -> bool:
    return "kuaikanmanhua.com" in urllib.parse.urlparse(url).netloc.lower()


def _extract_comic_id(url: str) -> str | None:
    patterns = [
        r"/webs/comic-next/(\d+)",
        r"/web/comic/(\d+)",
        r"/v2/pweb/comic/(\d+)",
        r"/mobile/comics?/(\d+)",
        r"/comics?/(\d+)",
    ]
    for pat in patterns:
        m = re.search(pat, url)
        if m:
            return m.group(1)
    return None


def _clean_img_url(raw_url: str) -> str:
    url = (
        raw_url.replace("\\u002F", "/")
        .replace("\\u0026", "&")
        .replace("\\/", "/")
        .strip()
    )
    url = html.unescape(url)
    if url.startswith("//"):
        url = "https:" + url
    return url


def _is_comic_panel_url(url: str) -> bool:
    low = url.lower()
    if not low.startswith(("http://", "https://")):
        return False
    if any(
        skip in low
        for skip in (
            "/_nuxt/",
            "/kk-static/",
            "avatar",
            "logo",
            "icon",
            "cover",
            "banner",
            "favicon",
            "-w180",
            ".js",
            ".css",
        )
    ):
        return False
    return "/image/" in low or (
        ("kkmh.com" in low or "kuaikanmanhua.com" in low)
        and any(ext in low for ext in (".jpg", ".jpeg", ".png", ".webp"))
    )


def _resolution_score(url: str) -> int:
    m = re.search(r"-t\.w(\d+)", url)
    if m:
        return int(m.group(1))
    if "sign=" in url:
        return 500
    return 0


def _dedupe_best_resolution(urls: list[str]) -> list[str]:
    """Giữ thứ tự xuất hiện đầu tiên nhưng ưu tiên biến thể độ phân giải cao nhất (vd w1280)."""
    order: list[str] = []
    best_by_base: dict[str, str] = {}
    for u in urls:
        base = re.sub(r"-t\.w\d+.*$", "", u.split("?", 1)[0])
        if base not in best_by_base:
            order.append(base)
            best_by_base[base] = u
        elif _resolution_score(u) > _resolution_score(best_by_base[base]):
            best_by_base[base] = u
    return [best_by_base[b] for b in order]


def _extract_from_api(comic_id: str) -> tuple[str | None, list[str]]:
    api_url = f"https://www.kuaikanmanhua.com/v2/pweb/comic/{comic_id}"
    try:
        raw, _ = fetch_bytes(api_url, timeout=20, referer="https://www.kuaikanmanhua.com/")
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception:
        return None, []
    info = (data.get("data") or {}).get("comic_info") or {}
    title = (info.get("title") or "").strip() or None
    urls: list[str] = []
    for item in info.get("comic_images") or []:
        if isinstance(item, dict) and item.get("url"):
            u = _clean_img_url(str(item["url"]))
            if _is_comic_panel_url(u) and u not in urls:
                urls.append(u)
    return title, _dedupe_best_resolution(urls)


def _extract_from_html(page_url: str) -> tuple[str | None, list[str]]:
    referer = origin_referer(page_url, "https://www.kuaikanmanhua.com/")
    page_html = fetch_text(page_url, timeout=30, referer=referer)
    title = clean_html_title(page_html, strip_suffixes=(r"[-_|｜]\s*快看漫画.*$",))
    normalized = _clean_img_url(page_html)

    signed_urls = [
        u
        for u in re.findall(r'https?://[^"\'\s<>]+?\?sign=[^"\'\s<>]+', normalized)
        if _is_comic_panel_url(u)
    ]
    if signed_urls:
        return title, _dedupe_best_resolution(signed_urls)

    urls: list[str] = []
    for candidate in re.findall(
        r'https?://[^"\'\s<>]+?(?:\.jpg|\.jpeg|\.png|\.webp)(?:\.[^"\'\s<>]*)?(?:\?[^"\'\s<>]*)?',
        normalized,
        re.I,
    ):
        if _is_comic_panel_url(candidate):
            urls.append(candidate)

    return title, _dedupe_best_resolution(urls)


def extract_kuaikan_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    """Tải toàn bộ ảnh của một chương Kuaikan về `output_dir` và trả về metadata."""
    comic_id = _extract_comic_id(url)
    title = None
    img_urls: list[str] = []

    if comic_id:
        title, img_urls = _extract_from_api(comic_id)

    if not img_urls:
        html_title, img_urls = _extract_from_html(url)
        title = title or html_title

    if not img_urls:
        raise RuntimeError(
            "Không trích xuất được danh sách ảnh từ link Kuaikan "
            "(trang có thể yêu cầu đăng nhập/mua chương hoặc cấu trúc HTML đã thay đổi)."
        )

    referers = [url, origin_referer(url), "https://www.kuaikanmanhua.com/", None]
    saved_items, total_images = save_chapter_images(
        [[u] for u in img_urls],
        output_dir=output_dir,
        referers=referers,
        max_images=max_images,
        progress=progress,
        filename_prefix="slice",
    )

    return {
        "site": "kuaikan",
        "comic_id": comic_id or "unknown",
        "title": title or f"chapter_{comic_id or 'unknown'}",
        "total_images": total_images,
        "images": saved_items,
    }
