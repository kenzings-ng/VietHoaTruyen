"""Trình trích xuất dự phòng cho các trang web đọc truyện HTML/SSR và trang phân trang."""

from __future__ import annotations

import html
import re
import urllib.parse
from pathlib import Path

from crawler.common import clean_html_title, fetch_text, origin_referer, save_chapter_images

_SKIP_URL_TOKENS = (
    "avatar",
    "logo",
    "icon",
    "favicon",
    "banner",
    "emoji",
    "badge",
    "sponsor",
    "advert",
    "ads/",
    "/ad/",
    "loading",
    "placeholder",
    "cover",
    "thumb",
    "qrcode",
    "button",
    "/_nuxt/",
    "/_next/static/",
    "/static/js/",
    "/static/css/",
    "/static/img/",
    "/s.png",
    "/spacer.",
    "/blank.",
    "/pixel.",
    ".svg",
    ".gif",
)

_IMG_TAG_RE = re.compile(r"<img\b([^>]+)>", re.I)
_ATTR_RE = re.compile(r"""([a-zA-Z0-9_-]+)\s*=\s*(?:["']([^"']*)["']|([^\s>]+))""")
_ANCHOR_RE = re.compile(r"""<a\b[^>]*href=["']([^"']+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_LINK_NEXT_RE = re.compile(r"""<link\b[^>]*rel=["']next["'][^>]*href=["']([^"']+)["']""", re.I)
_NEXT_PAGE_TEXT_RE = re.compile(
    r"^\s*(?:下一页|下一頁|下页|next(?:\s*page)?|›+|»+)\s*$", re.I
)
_IMG_EXT_RE = re.compile(
    r"""https?://[^"'\s<>\\]+?\.(?:jpg|jpeg|png|webp)(?:\.[^"'\s<>\\]*)?(?:\?[^"'\s<>\\]*)?""",
    re.I,
)


def _normalize_candidate(raw_url: str, base_url: str) -> str:
    cleaned = (
        raw_url.replace("\\u002F", "/")
        .replace("\\u0026", "&")
        .replace("\\/", "/")
        .strip()
    )
    cleaned = html.unescape(cleaned)
    if not cleaned or cleaned == "#" or cleaned.startswith(("data:", "javascript:", "#")):
        return ""
    return urllib.parse.urljoin(base_url, cleaned)


def _is_usable_comic_image(url: str) -> bool:
    low = url.lower()
    if not low.startswith(("http://", "https://")):
        return False
    if any(tok in low for tok in _SKIP_URL_TOKENS):
        return False
    return bool(
        re.search(r"\.(?:jpg|jpeg|png|webp)(?:[.?&]|$)", low)
        or "/image/" in low
        or "/chapter" in low
    )


def _extract_images_from_html(page_html: str, page_url: str) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def add(candidate: str) -> None:
        u = _normalize_candidate(candidate, page_url)
        if u and u not in seen and _is_usable_comic_image(u):
            seen.add(u)
            ordered.append(u)

    # Ưu tiên thẻ <img> và các thuộc tính lazy-load
    for match in _IMG_TAG_RE.finditer(page_html):
        attrs = {
            k.lower(): (v1 if v1 else v2)
            for k, v1, v2 in _ATTR_RE.findall(match.group(1))
        }
        for key in (
            "data-original",
            "data-src",
            "data-lazy-src",
            "data-url",
            "data-echo",
            "data-img",
            "src",
        ):
            val = (attrs.get(key) or "").strip()
            if val:
                add(val)
                break

    if ordered:
        return ordered

    # Fallback cho trang SSR nhúng URL ảnh trong JSON / script
    normalized_html = html.unescape(
        page_html.replace("\\u002F", "/").replace("\\/", "/")
    )
    for match in _IMG_EXT_RE.findall(normalized_html):
        add(match)
    return ordered


def _chapter_base_stem(url: str) -> str:
    path = urllib.parse.urlparse(url).path
    stem = path.rsplit(".", 1)[0]
    return re.sub(r"(?:_p?\d+|/\d+)$", "", stem)


def _find_next_subpage(page_html: str, current_url: str, root_url: str) -> str | None:
    """Tìm URL trang kế tiếp thuộc CÙNG một chương (tránh nhảy sang chương tiếp theo)."""
    root_parsed = urllib.parse.urlparse(root_url)
    root_stem = _chapter_base_stem(root_url)

    def _same_chapter_subpage(candidate_url: str) -> bool:
        p = urllib.parse.urlparse(candidate_url)
        if p.netloc.lower() != root_parsed.netloc.lower():
            return False
        if candidate_url == current_url:
            return False
        # Nếu query thay đổi page/p -> cùng chương
        if p.path == root_parsed.path and re.search(r"(?:^|&)(?:p|page|pg)=\d+", p.query):
            return True
        cand_stem = _chapter_base_stem(candidate_url)
        return bool(root_stem) and (cand_stem == root_stem or cand_stem.startswith(root_stem + "_"))

    m_link = _LINK_NEXT_RE.search(page_html)
    if m_link:
        cand = urllib.parse.urljoin(current_url, html.unescape(m_link.group(1).strip()))
        if _same_chapter_subpage(cand):
            return cand

    for href, inner_html in _ANCHOR_RE.findall(page_html):
        label = re.sub(r"<[^>]+>", "", html.unescape(inner_html)).strip()
        if _NEXT_PAGE_TEXT_RE.match(label):
            cand = urllib.parse.urljoin(current_url, html.unescape(href.strip()))
            if _same_chapter_subpage(cand):
                return cand
    return None


def extract_generic_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
    max_subpages: int = 120,
) -> dict:
    """Trích xuất ảnh chương truyện từ các trang HTML thông dụng (hỗ trợ cả trang phân trang)."""
    referer = origin_referer(url)
    visited: set[str] = set()
    all_img_urls: list[str] = []
    seen_imgs: set[str] = set()
    title: str | None = None

    cur_url: str | None = url
    subpage_idx = 0
    while cur_url and cur_url not in visited and subpage_idx < max_subpages:
        visited.add(cur_url)
        subpage_idx += 1
        if subpage_idx > 1 and progress:
            progress(f"Đang đọc trang phân trang {subpage_idx}...")

        page_html = fetch_text(cur_url, timeout=30, referer=referer)
        if title is None:
            title = clean_html_title(page_html)

        page_imgs = _extract_images_from_html(page_html, cur_url)
        for u in page_imgs:
            if u not in seen_imgs:
                seen_imgs.add(u)
                all_img_urls.append(u)

        if max_images and max_images > 0 and len(all_img_urls) >= max_images:
            break

        nxt = _find_next_subpage(page_html, cur_url, url)
        # Chỉ đi tiếp nếu không bị lặp
        cur_url = nxt if (nxt and nxt not in visited) else None

    if not all_img_urls:
        raise RuntimeError(
            f"Không tìm thấy ảnh truyện trong trang HTML ({url}). "
            "Trang web có thể dùng cơ chế tải JS động riêng hoặc chặn truy cập tự động."
        )

    specs = [[u] for u in all_img_urls]
    saved_items, total_images = save_chapter_images(
        specs,
        output_dir=output_dir,
        referers=[url, referer, None],
        max_images=max_images,
        progress=progress,
        filename_prefix="page",
    )
    host_name = urllib.parse.urlparse(url).netloc.split(":")[0] or "web"
    return {
        "site": host_name,
        "comic_id": "unknown",
        "title": title or f"chapter_{host_name}",
        "total_images": total_images,
        "images": saved_items,
    }
