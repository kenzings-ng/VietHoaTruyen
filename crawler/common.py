"""Các hàm HTTP, lọc URL và lưu ảnh dùng chung cho mọi crawler nguồn truyện."""

from __future__ import annotations

import html
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


def origin_referer(url: str, fallback: str = "") -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/"
    return fallback


def safe_url(url: str) -> str:
    """Escape ký tự Unicode trong path/query để urllib gửi request an toàn."""
    parsed = urllib.parse.urlsplit(url.strip())
    path = urllib.parse.quote(parsed.path, safe="/%:@&=+$,;!?~*'()-._")
    query = urllib.parse.quote(parsed.query, safe="=&%:@+$,;/?!*~'()-._")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, query, parsed.fragment))


def fetch_bytes(
    url: str,
    timeout: int = 20,
    referer: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[bytes, str]:
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer
    if extra_headers:
        headers.update(extra_headers)
    for attempt in range(3):
        req = urllib.request.Request(safe_url(url), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read(), (resp.headers.get("Content-Type") or "")
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt == 2:
                raise
            time.sleep(0.35 * (attempt + 1))


def fetch_text(
    url: str,
    timeout: int = 25,
    referer: str | None = None,
    encoding: str = "utf-8",
) -> str:
    raw, _ = fetch_bytes(url, timeout=timeout, referer=referer)
    return raw.decode(encoding, errors="replace")


def clean_html_title(raw_html: str, strip_suffixes: tuple[str, ...] = ()) -> str | None:
    m = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
    if not m:
        return None
    title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
    for suffix in strip_suffixes:
        title = re.sub(suffix, "", title, flags=re.I).strip()
    return title or None


def guess_extension(url: str, content_type: str = "") -> str:
    ct = content_type.lower()
    if "webp" in ct:
        return ".webp"
    if "png" in ct:
        return ".png"
    if "jpeg" in ct or "jpg" in ct:
        return ".jpg"
    path = urllib.parse.urlparse(url).path.lower()
    if path.endswith(".webp"):
        return ".webp"
    if path.endswith(".png") or ".png." in path:
        return ".png"
    if path.endswith(".jpeg") or ".jpeg." in path:
        return ".jpeg"
    if path.endswith(".jpg") or ".jpg." in path:
        return ".jpg"
    return ".jpg"


def download_candidates(
    candidate_urls: list[str],
    referers: list[str | None],
    timeout: int = 15,
) -> tuple[bytes, str, str]:
    """Thử tải ảnh qua danh sách URL ưu tiên và Referer; tự thử lại 1 lần khi mạng lỗi tạm thời."""
    last_exc: Exception | None = None
    refs = referers or [None]
    attempts = candidate_urls if len(candidate_urls) > 1 else [candidate_urls[0], candidate_urls[0]]
    for attempt_idx, img_url in enumerate(attempts):
        if attempt_idx > 0 and len(candidate_urls) == 1:
            time.sleep(0.4)
        url_refs = refs if (attempt_idx == 0 and img_url == attempts[0]) else [refs[0]]
        for ref in url_refs:
            try:
                content, ctype = fetch_bytes(img_url, timeout=timeout, referer=ref)
                if content:
                    return content, ctype, img_url
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code == 403 and ref != refs[-1]:
                    continue
                if exc.code not in (403, 404, 429, 500, 502, 503, 504):
                    raise
                break
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                break
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Không có URL ảnh hợp lệ để tải.")


def save_chapter_images(
    image_specs: list[list[str]],
    output_dir: str | Path,
    referers: list[str | None],
    max_images: int | None = None,
    progress=None,
    filename_prefix: str = "slice",
    max_workers: int = 4,
    timeout: int = 15,
) -> tuple[list[dict], int]:
    """Tải song song danh sách ảnh chương truyện và lưu theo đúng thứ tự trang."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_prefix in ("slice_*", "page_*"):
        for old_file in out_dir.glob(old_prefix):
            if old_file.is_file():
                old_file.unlink(missing_ok=True)

    total_images = len(image_specs)
    selected = image_specs[:max_images] if (max_images and max_images > 0) else image_specs
    if not selected:
        raise RuntimeError("Danh sách ảnh chương truyện rỗng.")

    results_by_idx: dict[int, dict] = {}
    state_lock = threading.Lock()
    done_count = 0
    preferred_host: str | None = None

    def prioritized(urls: list[str]) -> list[str]:
        with state_lock:
            pref = preferred_host
        if not pref or len(urls) <= 1:
            return urls
        matched = [u for u in urls if urllib.parse.urlparse(u).netloc == pref]
        others = [u for u in urls if urllib.parse.urlparse(u).netloc != pref]
        return matched + others

    def worker(idx: int, urls: list[str]) -> None:
        nonlocal done_count, preferred_host
        try:
            content, content_type, used_url = download_candidates(
                prioritized(urls), referers=referers, timeout=timeout
            )
            ext = guess_extension(used_url, content_type)
            local_path = out_dir / f"{filename_prefix}_{idx:03d}{ext}"
            local_path.write_bytes(content)
            used_host = urllib.parse.urlparse(used_url).netloc
            with state_lock:
                if used_host and not preferred_host:
                    preferred_host = used_host
                done_count += 1
                cur = done_count
                results_by_idx[idx] = {
                    "index": idx,
                    "url": used_url,
                    "local_path": str(local_path),
                }
            if progress:
                progress(f"Đang tải ảnh {cur}/{len(selected)}...")
        except Exception as exc:
            with state_lock:
                done_count += 1
            print(f"Cảnh báo: không tải được ảnh {idx}/{len(selected)} ({exc})")

    # Tải trang đầu tiên để chốt host/CDN ổn định trước khi mở đa luồng
    worker(1, selected[0])
    if len(selected) > 1:
        workers = min(max_workers, len(selected) - 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(worker, idx, urls) for idx, urls in enumerate(selected[1:], 2)]
            for fut in as_completed(futs):
                fut.result()

    saved = [results_by_idx[idx] for idx in sorted(results_by_idx)]
    if not saved:
        raise RuntimeError("Không tải được ảnh nào từ danh sách URL trích xuất.")
    return saved, total_images
