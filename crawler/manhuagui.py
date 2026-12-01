"""Tải toàn bộ ảnh phân trang của một chương truyện từ Manhuagui /看漫画."""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path

from crawler.common import fetch_text, origin_referer, save_chapter_images

_LZ_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/="
_LZ_B64_REV = {ch: idx for idx, ch in enumerate(_LZ_B64)}
_DIGITS_62 = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

CDN_HOSTS = ("i", "eu", "us", "eu1", "us1")

_PACKED_RE = re.compile(
    r"window\[['\"]\\x65\\x76\\x61\\x6c['\"]\]\("
    r"function\(p,a,c,k,e,d\)\{.*?\}\("
    r"'(.*?)',(\d+),(\d+),'(.*?)'\[['\"]\\x73\\x70\\x6c\\x69\\x63['\"]\]\(['\"]\\x7c['\"]\)",
    re.S,
)


def can_handle(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return "manhuagui.com" in host or "mhgui.com" in host


def lz_decompress_from_base64(input_str: str) -> str:
    """Giải nén chuỗi base64 của LZString (tương đương String.prototype.splic trên Manhuagui)."""
    if not input_str:
        return ""
    length = len(input_str)
    dictionary: dict[int, int | str] = {0: 0, 1: 1, 2: 2}
    enlarge_in = 4
    dict_size = 4
    num_bits = 3
    result: list[str] = []

    data_val = _LZ_B64_REV[input_str[0]]
    data_pos = 32
    data_idx = 1

    def read_bits(n_bits: int) -> int:
        nonlocal data_val, data_pos, data_idx
        bits = 0
        maxpower = 1 << n_bits
        power = 1
        while power != maxpower:
            resb = data_val & data_pos
            data_pos >>= 1
            if data_pos == 0:
                data_pos = 32
                data_val = _LZ_B64_REV[input_str[data_idx]] if data_idx < length else 0
                data_idx += 1
            if resb > 0:
                bits |= power
            power <<= 1
        return bits

    first = read_bits(2)
    if first == 0:
        char0 = chr(read_bits(8))
    elif first == 1:
        char0 = chr(read_bits(16))
    else:
        return ""

    dictionary[3] = char0
    w = char0
    result.append(char0)

    while data_idx <= length:
        code = read_bits(num_bits)
        if code == 0:
            dictionary[dict_size] = chr(read_bits(8))
            dict_size += 1
            code = dict_size - 1
            enlarge_in -= 1
        elif code == 1:
            dictionary[dict_size] = chr(read_bits(16))
            dict_size += 1
            code = dict_size - 1
            enlarge_in -= 1
        elif code == 2:
            return "".join(result)

        if enlarge_in == 0:
            enlarge_in = 1 << num_bits
            num_bits += 1

        if code in dictionary:
            entry = str(dictionary[code])
        elif code == dict_size:
            entry = w + w[0]
        else:
            return ""

        result.append(entry)
        dictionary[dict_size] = w + entry[0]
        dict_size += 1
        enlarge_in -= 1
        w = entry
        if enlarge_in == 0:
            enlarge_in = 1 << num_bits
            num_bits += 1

    return "".join(result)


def _unpack_packed(payload: str, radix: int, count: int, symbols: list[str]) -> str:
    def encode(n: int) -> str:
        if n == 0:
            return "0"
        out: list[str] = []
        while n:
            n, rem = divmod(n, radix)
            out.append(_DIGITS_62[rem])
        return "".join(reversed(out))

    table = {
        encode(idx): (symbols[idx] if idx < len(symbols) and symbols[idx] else encode(idx))
        for idx in range(count)
    }
    return re.sub(r"\b\w+\b", lambda m: table.get(m.group(0), m.group(0)), payload)


def parse_manhuagui_img_data(page_html: str) -> dict:
    """Giải mã block `SMH.imgData({...})` từ HTML trang chương Manhuagui."""
    match = _PACKED_RE.search(page_html)
    if not match:
        raise RuntimeError(
            "Không tìm thấy dữ liệu chương được mã hóa trên trang Manhuagui "
            "(chương có thể bị ẩn theo khu vực hoặc HTML đã thay đổi)."
        )
    p_str, radix_s, count_s, dict_b64 = match.groups()
    symbols = lz_decompress_from_base64(dict_b64).split("|")
    decoded_js = _unpack_packed(p_str, int(radix_s), int(count_s), symbols)
    json_match = re.search(r"SMH\.imgData\((\{.*?\})\)", decoded_js, re.S)
    if not json_match:
        raise RuntimeError("Không đọc được JSON danh sách trang từ script Manhuagui.")
    return json.loads(json_match.group(1))


def _build_page_candidates(img_path: str, file_name: str, qs: str) -> list[str]:
    full_path = f"{img_path.rstrip('/')}/{file_name.lstrip('/')}"
    path_variants = [full_path]
    if full_path.lower().endswith(".webp") and "." in full_path[:-5]:
        path_variants.append(full_path[:-5])

    candidates: list[str] = []
    suffix = f"?{qs}" if qs else ""
    for variant in path_variants:
        for host in CDN_HOSTS:
            candidates.append(f"https://{host}.hamreus.com{variant}{suffix}")
    return candidates


def extract_manhuagui_chapter(
    url: str,
    output_dir: str | Path = "./raw_pages",
    max_images: int | None = None,
    progress=None,
) -> dict:
    """Tải toàn bộ các trang của một chương Manhuagui (gộp tự động dù web phân trang)."""
    referer = origin_referer(url, "https://www.manhuagui.com/")
    page_html = fetch_text(url, timeout=25, referer=referer)

    try:
        data = parse_manhuagui_img_data(page_html)
    except RuntimeError:
        parsed = urllib.parse.urlparse(url)
        if parsed.netloc.lower() != "www.manhuagui.com":
            desktop_url = urllib.parse.urlunparse(parsed._replace(netloc="www.manhuagui.com"))
            page_html = fetch_text(desktop_url, timeout=25, referer="https://www.manhuagui.com/")
            referer = "https://www.manhuagui.com/"
            data = parse_manhuagui_img_data(page_html)
        else:
            raise

    files = data.get("files") or []
    img_path = data.get("path") or ""
    if not files or not img_path:
        raise RuntimeError("Manhuagui trả về danh sách trang rỗng cho chương này.")

    sl = data.get("sl") or {}
    qs = urllib.parse.urlencode(sl) if isinstance(sl, dict) and sl else ""
    specs = [_build_page_candidates(img_path, str(fname), qs) for fname in files]

    saved_items, total_images = save_chapter_images(
        specs,
        output_dir=output_dir,
        referers=[url, referer, "https://www.manhuagui.com/", None],
        max_images=max_images,
        progress=progress,
        filename_prefix="page",
        max_workers=4,
        timeout=15,
    )

    bname = (data.get("bname") or "").strip()
    cname = (data.get("cname") or "").strip()
    title = " - ".join(part for part in (bname, cname) if part) or f"manhuagui_{data.get('cid', 'chapter')}"
    return {
        "site": "manhuagui",
        "comic_id": str(data.get("cid") or data.get("bid") or "unknown"),
        "title": title,
        "total_images": total_images,
        "images": saved_items,
    }
