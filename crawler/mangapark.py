"""Tải ảnh chương truyện từ MangaPark (`mangapark.pro`) qua API / link nguồn nhúng."""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from crawler import mangakatana
from crawler.common import fetch_bytes, save_chapter_images

_CHAPTER_PATH_RE = re.compile(r"/chapter/([^/?#]+)", re.I)


def can_handle(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return host == "mangapark.pro" or host.endswith(".mangapark.pro")


def _extract_chapter_id(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    m = _CHAPTER_PATH_RE.search(parsed.path)
    if not m:
        raise ValueError(
            "Link MangaPark cần trỏ tới trang chapter (dạng https://mangapark.pro/chapter/<id>)."
        )
    return m.group(1)


def _fetch_json(url: str, referer: str) -> dict:
    raw, _ = fetch_bytes(url, timeout=25, referer=referer)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError(f"Phản hồi API không hợp lệ từ {url}")
    return data


def _extract_via_api(origin: str, url: str, chapter_id: str, output_dir, max_images, progress) -> dict:
    title = ""
    lang_hint = "en"
    if chapter_id.startswith("mk_"):
        inner_url = urllib.parse.unquote(chapter_id[3:])
        api_url = f"{origin}/api/mk/pages?url={urllib.parse.quote(inner_url, safe='')}"
        pages_json = _fetch_json(api_url, referer=url)
        raw_pages = pages_json.get("pages") or []
        m_title = re.search(r"/manga/([^/]+)/c([^/?#]+)", inner_url, re.I)
        if m_title:
            slug = m_title.group(1).rsplit(".", 1)[0].replace("-", " ").title()
            title = f"{slug} - Ch.{m_title.group(2)}"
    else:
        meta = _fetch_json(f"{origin}/api/chapter/{chapter_id}", referer=url)
        pages_json = _fetch_json(f"{origin}/api/chapter/{chapter_id}/pages", referer=url)
        raw_pages = pages_json.get("pages") or pages_json.get("dataSaver") or []

        data = meta.get("data") or {}
        attrs = data.get("attributes") or {}
        chap_num = str(attrs.get("chapter") or "").strip()
        chap_title = str(attrs.get("title") or "").strip()
        lang_hint = str(attrs.get("translatedLanguage") or "en").strip().lower() or "en"
        manga_title = ""
        for rel in data.get("relationships") or []:
            if rel.get("type") == "manga":
                manga_id = rel.get("id")
                if manga_id:
                    try:
                        m_json = _fetch_json(f"{origin}/api/manga/{manga_id}", referer=url)
                        m_attrs = (m_json.get("data") or {}).get("attributes") or {}
                        tmap = m_attrs.get("title") or {}
                        if isinstance(tmap, dict) and tmap:
                            manga_title = str(tmap.get("en") or next(iter(tmap.values()))).strip()
                    except Exception:
                        pass
                break
        parts = [p for p in (manga_title, f"Ch.{chap_num}" if chap_num else "", chap_title) if p]
        title = " - ".join(parts)

    if not raw_pages:
        raise RuntimeError("MangaPark không trả về danh sách ảnh cho chapter này.")

    specs: list[list[str]] = []
    for raw_u in raw_pages:
        u = str(raw_u).strip()
        if not u:
            continue
        if u.startswith("/"):
            specs.append([f"{origin}{u}"])
        else:
            proxy_u = f"{origin}/api/proxy?url={urllib.parse.quote(u, safe='')}"
            specs.append([u, proxy_u])

    saved_items, total_images = save_chapter_images(
        specs,
        output_dir=output_dir,
        referers=[url, f"{origin}/", None],
        max_images=max_images,
        progress=progress,
        filename_prefix="page",
        max_workers=4,
        timeout=20,
    )
    return {
        "site": "mangapark",
        "comic_id": chapter_id[:80],
        "title": title or f"mangapark_{chapter_id[:24]}",
        "lang_hint": lang_hint,
        "total_images": total_images,
        "images": saved_items,
    }


def extract_mangapark_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    chapter_id = _extract_chapter_id(url)

    if chapter_id.startswith("mk_"):
        inner_url = urllib.parse.unquote(chapter_id[3:])
        if mangakatana.can_handle(inner_url):
            try:
                res = mangakatana.extract_mangakatana_chapter(
                    inner_url,
                    output_dir=output_dir,
                    max_images=max_images,
                    progress=progress,
                )
                res["site"] = "mangapark (mangakatana)"
                return res
            except Exception:
                pass

    return _extract_via_api(origin, url, chapter_id, output_dir, max_images, progress)
