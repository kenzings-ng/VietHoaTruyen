"""Đọc, định vị và dàn chữ từ bảng dịch trên từng trang PDF."""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from difflib import SequenceMatcher
import hashlib
import io
import math
import os
import re
import sys
import tempfile
import unicodedata

import cv2
import numpy as np
import pymupdf
import tesserocr
from PIL import Image, ImageDraw, ImageFont
from rapidocr_onnxruntime import RapidOCR

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
CHAPTER_HASH = (
    "9d21fdc436af67f842a4e8c22dd9ac97a44cceb b23b27d12353979f0868d8632".replace(" ", "")
)
HAN = re.compile(r"[\u3400-\u9fff]")
HANGUL = re.compile(r"[\uac00-\ud7af]")
LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
LABEL = re.compile(r"^\s*[\[\(【]?\s*d[iịí]ch\s*[\]\)】:：]\s*", re.I)
HEADER = re.compile(r"^\s*(?:Trang\s+\d+\b|\[OCR\])", re.I)
WATERMARK = re.compile(
    r"(?:快看(?:快看)?漫画|快看快冒|未经许可|不能转载|一经发现|法律责任|原点格子|塔读文学|本漫画作品改编自|原著清酒半壶|编剧琬琰|分镜绵绵|主笔五条|助手社畜核子猫|拨号键盘|newtoki|newxtoon|manatoki|toonkor|뉴토끼|뉴엑스툰|마나토끼|툰코|저작권법|무단전재|무단복제|법적\s*책임)"
)
LATIN_WATERMARK = re.compile(
    r"(?:^|\b)(?:(?:new)?x?toon\d*|manatoki\d*|toonkor|toon)(?:\.[a-z]{2,})?(?:\b|$)|(?:newx?toon|xtoon\d*|manatoki|toonkor|noo[i1]x|1oon|to0n|t0on|[sty1￥¥美]toon)",
    re.I,
)
COPYRIGHT_VI = re.compile(
    r"(?:^|\s*)(?:không được(?: phép)? (?:sao chép|đăng tải|tái bản)[^.!?\n]*[.!?]?\s*(?:một khi|nếu) bị phát hiện[^.!?\n]*[.!?]?|một khi bị phát hiện[^.!?\n]*truy cứu trách nhiệm pháp lý[^.!?\n]*[.!?]?)\s*",
    re.I,
)
SENTENCE_SPLIT = re.compile(
    r'(?<=[!?~])\s+|(?<=[.…])\s+(?=[A-ZÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬĐÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴ“"(\[])'
)


@dataclass
class Region:
    box: tuple
    text: str = ""
    style: str = "Tự động"
    lines: list = field(default_factory=list)
    chinese: str = ""
    quad: tuple | None = None
    polys: list = field(default_factory=list)
    row_quads: list = field(default_factory=list)


def plain(text):
    return "".join(
        c
        for c in unicodedata.normalize("NFD", text.lower())
        if not unicodedata.combining(c)
    )


def _join_wrapped_caption(caption):
    """Nối lại các dòng dài bị ngắt mềm ở bảng [Dịch] trong PDF trung gian."""
    if len(caption) <= 1:
        return caption
    joined = [caption[0]]
    for nxt in caption[1:]:
        prev = joined[-1].rstrip()
        if len(prev) >= 44 and prev[-1].isalnum() and not prev.endswith(":"):
            joined[-1] = f"{prev} {nxt.lstrip()}"
        else:
            joined.append(nxt)
    return joined


def parse_caption(lines):
    for i, text in enumerate(lines):
        if LABEL.match(text):
            caption = [
                v for v in [LABEL.sub("", text).strip(), *lines[i + 1 :]] if v.strip()
            ]
            if caption:
                return _join_wrapped_caption(caption)
            raise ValueError("Mục [Dịch] trống.")
    if "khong co hoi thoai" in plain(" ".join(lines)):
        return []
    raise ValueError("Không đọc được mục [Dịch] hoặc ghi chú không có hội thoại.")


def page_image(page):
    images = page.get_image_info(xrefs=True)
    if (
        len(images) == 1
        and images[0]["xref"]
        and not page.rotation
        and not page.get_text().strip()
        and not page.get_drawings()
    ):
        info = images[0]
        rect = pymupdf.Rect(info["bbox"])
        a, b, c, d, *_ = info["transform"]
        if (
            max(abs(v - w) for v, w in zip(rect, page.rect)) < 1
            and a > 0
            and d > 0
            and abs(b) + abs(c) < 0.01
        ):
            content = page.parent.extract_image(info["xref"])
            if not content.get("smask"):
                return Image.open(io.BytesIO(content["image"])).convert("RGB")
    scale = min(3, max(1.5, 1250 / page.rect.width))
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False
    )
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def printed_lines(page):
    result = []
    for block in page.get_text(
        "dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    )["blocks"]:
        for line in block.get("lines", []):
            txt = (
                "".join(s["text"] for s in line["spans"])
                .replace("\xad", "")
                .replace("\x00", "")
                .replace("\xa0", " ")
                .strip()
            )
            result.append(
                (
                    line["bbox"][1],
                    line["bbox"][0],
                    txt,
                )
            )
    return sorted(result)


def _trim_footer_border(image, cut):
    """Cắt sát lên trên vạch phân cách và nền xám (247,248,250) của bảng [OCR]/[Dịch]."""
    a = np.asarray(image)
    y = min(cut, image.height)
    limit = max(1, y - max(20, round(image.height * 0.015)))
    while y > limit:
        row = a[y - 1].astype(np.float32)
        if row.std() > 14:
            break
        mean = row.mean(axis=0)
        is_card_bg = np.max(np.abs(mean - np.array([247.0, 248.0, 250.0]))) <= 5.5
        is_divider = np.max(np.abs(mean - np.array([210.0, 214.0, 220.0]))) <= 14.0
        is_blend = np.max(np.abs(mean - np.array([236.0, 238.0, 241.0]))) <= 7.0
        if not (is_card_bg or is_divider or is_blend):
            break
        y -= 1
    return max(1, y)


class Reader:
    def __init__(self):
        self._vie = None
        self._chi = None
        self._art_cache = (None, None)
        self._det_cache = (None, None)
        self.original = ""
        self.original_raw = ""
        self.is_non_han = False
        self.art = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    @property
    def vie(self):
        if self._vie is None:
            self._vie = tesserocr.PyTessBaseAPI(
                path=str(ROOT / "tessdata"), lang="vie", psm=tesserocr.PSM.SINGLE_BLOCK
            )
        return self._vie

    @property
    def chi(self):
        if self._chi is None:
            self._chi = tesserocr.PyTessBaseAPI(
                path=str(ROOT / "tessdata"), lang="chi_sim", psm=tesserocr.PSM.SINGLE_BLOCK
            )
        return self._chi

    def _run_art(self, image, cache=True):
        cached_im, cached_res = self._art_cache
        if cache and cached_im is image and cached_res is not None:
            return cached_res
        result, _ = self.art(np.ascontiguousarray(np.asarray(image)[:, :, ::-1]))
        if cache:
            self._art_cache = (image, result)
        return result

    def _run_det_art(self, image, cache=True):
        cached_im, cached_res = self._det_cache
        if cache and cached_im is image and cached_res is not None:
            return cached_res
        result, _ = self.art(
            np.ascontiguousarray(np.asarray(image)[:, :, ::-1]),
            use_det=True,
            use_cls=False,
            use_rec=False,
        )
        if cache:
            self._det_cache = (image, result)
        return result

    def close(self):
        self._art_cache = (None, None)
        self._det_cache = (None, None)
        if self._vie is not None:
            self._vie.End()
            self._vie = None
        if self._chi is not None:
            self._chi.End()
            self._chi = None

    def footer(self, page, image):
        self.original = ""
        self.original_raw = ""
        self.is_non_han = False
        rows = printed_lines(page)
        headers = [i for i, (_, _, s) in enumerate(rows) if HEADER.match(s)]
        if headers:
            i = headers[-1]
            if i and rows[i - 1][2].lower().startswith("trang "):
                i -= 1
            try:
                vi = parse_caption([s for _, _, s in rows[i:]])
                orig_lines = [
                    s
                    for _, _, s in rows[i:]
                    if not LABEL.match(s) and not s.lower().startswith("trang ")
                ]
                orig_text = " ".join(orig_lines)
                han_only = "".join(HAN.findall(orig_text))
                hangul_n = len(HANGUL.findall(orig_text))
                self.original = han_only if han_only and len(han_only) >= hangul_n else ""
                self.original_raw = orig_text
                clean_orig = re.sub(
                    r"\[OCR\]|\(Không có hội thoại\)|\([^)]*\.[a-z0-9]{2,5}\)",
                    "",
                    orig_text,
                    flags=re.I,
                )
                self.is_non_han = bool(
                    not self.original and (hangul_n > 0 or LATIN_WORD.search(clean_orig))
                )
                cut_y = max(
                    1, round(rows[i][0] / page.rect.height * image.height) - 3
                )
                return _trim_footer_border(image, cut_y), vi
            except ValueError:
                pass
        a = np.asarray(image)
        h, w = a.shape[:2]
        # Both margins of the caption band share its background colour.
        edges = a[:, [0, min(3, w - 1), max(0, w - 4), w - 1], :].astype(int)
        ref = np.median(edges[-min(h, 6) :], axis=(0, 1))
        outside = np.flatnonzero((abs(edges - ref).max(axis=2) > 15).sum(axis=1) >= 2)
        guess = int(outside[-1] + 1) if len(outside) else 0
        if h * 0.08 < guess < h - 25:
            part = image.crop((0, guess, w, h))
            self.vie.SetImage(
                part.resize((w * 2, part.height * 2), Image.Resampling.LANCZOS)
            )
            lines = [
                s.strip() for s in self.vie.GetUTF8Text().splitlines() if s.strip()
            ]
            if lines and HEADER.match(lines[0]):
                try:
                    vi = parse_caption(lines)
                    if vi:
                        self.read_original(part)
                    return guess, vi
                except ValueError:
                    pass
        # Locate the printed page label when white margins run across both panels.
        self.vie.SetPageSegMode(tesserocr.PSM.SPARSE_TEXT)
        self.vie.SetImage(image)
        try:
            self.vie.Recognize()
            it = self.vie.GetIterator()
            rows = []
            if it:
                for line in tesserocr.iterate_level(it, tesserocr.RIL.TEXTLINE):
                    try:
                        rows.append(
                            (
                                line.BoundingBox(tesserocr.RIL.TEXTLINE)[1],
                                line.GetUTF8Text(tesserocr.RIL.TEXTLINE).strip(),
                            )
                        )
                    except RuntimeError:
                        continue
        finally:
            self.vie.SetPageSegMode(tesserocr.PSM.SINGLE_BLOCK)
        for y, s in reversed(sorted(rows)):
            if re.match(r"^Trang\s+\d+", s, re.I):
                cut = max(1, y - max(3, round(w * 0.012)))
                part = image.crop((0, cut, w, h))
                self.vie.SetImage(part.resize((w * 2, part.height * 2)))
                self.read_original(part)
                return cut, parse_caption(
                    [
                        t.strip()
                        for t in self.vie.GetUTF8Text().splitlines()
                        if t.strip()
                    ]
                )
        raise ValueError("Không tìm được bảng dịch dưới tranh trên trang này.")

    def read_original(self, part):
        self.chi.SetImage(
            part.resize((part.width * 2, part.height * 2), Image.Resampling.LANCZOS)
        )
        text = self.chi.GetUTF8Text()
        source = re.split(r"(?im)^\s*\[D", text, maxsplit=1)[0]
        self.original = "".join(HAN.findall(source))

    SFX_CHARS = set("轰啪吼砰嗡哔呼飒哈哒嘶嘀嘟哇呃呵吟咻唰嘭咚咔嚓哗啦划")

    def _scan_dialogue_boxes(self, image, orig=None, collect_tilted=False, cache=True):
        """Chạy RapidOCR và lọc sơ bộ để giữ lại các dòng chữ thoại/nhãn hợp lệ."""
        result = self._run_art(image, cache=cache)
        boxes = []
        tilted = []
        dropped_non_bubble = False
        for points, s, conf in result or []:
            phrase = "".join(HAN.findall(s))
            if not phrase:
                continue
            if WATERMARK.search(phrase):
                dropped_non_bubble = True
                continue
            p0, p1, p2, p3 = points
            dx = p1[0] - p0[0]
            dy = p1[1] - p0[1]
            arr = np.array(points)
            x, y = arr.min(axis=0)
            r, b = arr.max(axis=0)
            bw, lh = r - x, b - y
            box = (
                max(0, int(x) - 2),
                max(0, int(y) - 2),
                min(image.width, int(r) + 3),
                min(image.height, int(b) + 3),
            )
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            is_tilted = dx <= 0 or abs(dy) > max(4.0, abs(dx) * 0.085)
            if is_tilted:
                if (
                    collect_tilted
                    and orig
                    and dx > 0
                    and (len(phrase) >= 2 or len(s.strip()) >= 3)
                    and lh <= image.width * 0.45
                    and self._matches_original(phrase, orig)
                ):
                    tilted.append((points, box, s, phrase, conf))
                else:
                    dropped_non_bubble = True
                continue
            is_vertical_col = lh > bw * 1.35 and len(phrase) >= 2
            if is_vertical_col:
                too_large = bw > image.width * 0.185
            else:
                # Nhãn địa danh / hộp thông tin khớp với OCR gốc cho phép lớn hơn thoại thường một chút
                is_matched_label = bool(
                    orig
                    and len(phrase) >= 2
                    and not all(c in self.SFX_CHARS for c in phrase)
                    and self._matches_original(phrase, orig)
                )
                max_h = image.width * (0.19 if is_matched_label else 0.105)
                too_large = lh > max_h or (
                    not is_matched_label and lh > image.width * 0.082 and len(phrase) <= 2
                )
            if too_large:
                dropped_non_bubble = True
                continue
            boxes.append((box, s, phrase, conf))
        if collect_tilted:
            return boxes, dropped_non_bubble, tilted
        return boxes, dropped_non_bubble

    @staticmethod
    def _build_tilted_panel(tilted_items, image_size):
        """Gom nhiều dòng chữ nghiêng song song (bảng trạng thái/UI) thành một vùng nghiêng thống nhất."""
        if len(tilted_items) < 4:
            return None
        angles = [
            math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])
            for pts, *_ in tilted_items
        ]
        theta = float(np.median(angles))
        cluster = [
            item
            for item, ang in zip(tilted_items, angles)
            if abs(ang - theta) <= 0.30
        ]
        if len(cluster) < 4:
            return None
        theta = float(
            np.median(
                [math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0]) for pts, *_ in cluster]
            )
        )
        c, sn = math.cos(theta), math.sin(theta)
        uv_items = []
        for pts, box, s, phrase, conf in cluster:
            uv = [(p[0] * c + p[1] * sn, -p[0] * sn + p[1] * c) for p in pts]
            us = [u for u, _ in uv]
            vs = [v for _, v in uv]
            uv_items.append(
                {
                    "pts": pts,
                    "box": box,
                    "s": s,
                    "u0": min(us),
                    "u1": max(us),
                    "v0": min(vs),
                    "v1": max(vs),
                    "vc": (min(vs) + max(vs)) / 2.0,
                    "vh": max(vs) - min(vs),
                }
            )
        # Gom dòng theo độ thẳng hàng dọc theo hướng từng dòng (để bắt đúng từng dòng khi bảng bị phối cảnh)
        by_pos = sorted(
            uv_items,
            key=lambda d: (
                sum(p[1] for p in d["pts"]) / 4.0
                + sum(p[0] for p in d["pts"]) / 4.0 * (-sn / max(abs(c), 0.2))
            ),
        )
        rows = []
        for item in by_pos:
            pts = item["pts"]
            cx = sum(p[0] for p in pts) / 4.0
            cy = sum(p[1] for p in pts) / 4.0
            h_box = math.hypot(pts[3][0] - pts[0][0], pts[3][1] - pts[0][1])
            for row in rows:
                rpts = row[0]["pts"]
                rang = math.atan2(rpts[1][1] - rpts[0][1], rpts[1][0] - rpts[0][0])
                rcx = sum(p[0] for p in rpts) / 4.0
                rcy = sum(p[1] for p in rpts) / 4.0
                perp = abs(-(cx - rcx) * math.sin(rang) + (cy - rcy) * math.cos(rang))
                if perp <= 0.55 * max(h_box, 30.0):
                    row.append(item)
                    break
            else:
                rows.append([item])
        for row in rows:
            row.sort(key=lambda x: x["pts"][0][0])
        max_row_span = max(max(x["u1"] for x in row) - row[0]["u0"] for row in rows)
        if max_row_span < 120:
            return None
        w_img, h_img = image_size
        polys = []
        for row in rows:
            row_span = max(x["u1"] for x in row) - row[0]["u0"]
            for idx_item, item in enumerate(row):
                pts = [list(p) for p in item["pts"]]
                p0, p1, p2, p3 = pts
                dx, dy = p1[0] - p0[0], p1[1] - p0[1]
                seg_len = math.hypot(dx, dy) or 1.0
                ux_i, uy_i = dx / seg_len, dy / seg_len
                if idx_item == 0:
                    p0 = [max(0, p0[0] - 28 * ux_i), max(0, min(h_img - 1, p0[1] - 28 * uy_i))]
                    p3 = [max(0, p3[0] - 28 * ux_i), max(0, min(h_img - 1, p3[1] - 28 * uy_i))]
                if idx_item == len(row) - 1:
                    extra = max(36.0, max_row_span * 0.65 - row_span) if row_span < max_row_span * 0.55 else 36.0
                    p1 = [max(0, min(w_img - 1, p1[0] + extra * ux_i)), max(0, min(h_img - 1, p1[1] + extra * uy_i))]
                    p2 = [max(0, min(w_img - 1, p2[0] + extra * ux_i)), max(0, min(h_img - 1, p2[1] + extra * uy_i))]
                polys.append([p0, p1, p2, p3])

        # Dùng trực tiếp điểm góc trái-trên cùng (p0 có x nhỏ nhất / trên cùng) và góc trái-dưới cùng (p3 thấp nhất)
        tl_item = min(uv_items, key=lambda d: (d["pts"][0][0] + d["pts"][0][1] * 0.25))
        bl_item = max(uv_items, key=lambda d: d["pts"][3][1])
        tl_pt = tl_item["pts"][0]
        bl_pt = bl_item["pts"][3]

        sorted_by_y = sorted(
            uv_items,
            key=lambda d: sum(p[1] for p in d["pts"]) / 4.0,
        )
        n_edge = max(1, len(sorted_by_y) // 4)
        top_angs = [
            math.atan2(d["pts"][1][1] - d["pts"][0][1], d["pts"][1][0] - d["pts"][0][0])
            for d in sorted_by_y[:n_edge]
        ]
        bot_angs = [
            math.atan2(d["pts"][1][1] - d["pts"][0][1], d["pts"][1][0] - d["pts"][0][0])
            for d in sorted_by_y[-n_edge:]
        ]
        top_a = float(np.median(top_angs))
        bot_a = float(np.median(bot_angs))
        top_ux, top_uy = math.cos(top_a), math.sin(top_a)
        bot_ux, bot_uy = math.cos(bot_a), math.sin(bot_a)

        def _clamp_len(pt, ux, uy, target_w):
            cands = [target_w]
            if ux > 1e-4:
                cands.append((w_img - 6 - pt[0]) / ux)
            elif ux < -1e-4:
                cands.append((6 - pt[0]) / ux)
            if uy > 1e-4:
                cands.append((h_img - 6 - pt[1]) / uy)
            elif uy < -1e-4:
                cands.append((6 - pt[1]) / uy)
            return max(120.0, min(cands))

        rightmost_span = max(
            math.hypot(item["pts"][1][0] - tl_pt[0], item["pts"][1][1] - tl_pt[1]) * 0.75
            if len(rows) == 1
            else max_row_span * 1.03,
            max_row_span * 1.03,
        )
        top_w = _clamp_len(tl_pt, top_ux, top_uy, rightmost_span)
        bot_w = _clamp_len(bl_pt, bot_ux, bot_uy, rightmost_span)
        tl = (float(tl_pt[0]), float(tl_pt[1]))
        bl = (float(bl_pt[0]), float(bl_pt[1]))
        tr = (tl[0] + top_w * top_ux, tl[1] + top_w * top_uy)
        br = (bl[0] + bot_w * bot_ux, bl[1] + bot_w * bot_uy)

        # Tạo khung riêng cho từng dòng để đặt bản dịch khớp đúng vị trí từng dòng chữ gốc
        lvx, lvy = bl[0] - tl[0], bl[1] - tl[1]
        row_quads = []
        for row in rows:
            angs_r = [
                math.atan2(x["pts"][1][1] - x["pts"][0][1], x["pts"][1][0] - x["pts"][0][0])
                for x in row
            ]
            ang_r = float(np.median(angs_r))
            rux, ruy = math.cos(ang_r), math.sin(ang_r)
            rpx, rpy = -ruy, rux
            r0 = row[0]["pts"][0]
            # Giao điểm tia lùi từ r0 với cạnh trái (tl -> bl) để bổ sung đầu dòng bị che khuất (vd hàng 7-8)
            det = rux * (-lvy) - ruy * (-lvx)
            start_pt = (float(r0[0]), float(r0[1]))
            if abs(det) > 1e-3:
                dx0, dy0 = tl[0] - r0[0], tl[1] - r0[1]
                s_ray = (dx0 * (-lvy) - dy0 * (-lvx)) / det
                if s_ray < -60.0 and s_ray > -650.0:
                    start_pt = (r0[0] + s_ray * rux, r0[1] + s_ray * ruy)
            r_h = max(
                max(
                    math.hypot(x["pts"][3][0] - x["pts"][0][0], x["pts"][3][1] - x["pts"][0][1])
                    for x in row
                ),
                42.0,
            )
            r_w = _clamp_len(start_pt, rux, ruy, rightmost_span)
            r_tl = start_pt
            r_tr = (r_tl[0] + r_w * rux, r_tl[1] + r_w * ruy)
            r_bl = (r_tl[0] + r_h * rpx, r_tl[1] + r_h * rpy)
            r_br = (r_tr[0] + r_h * rpx, r_tr[1] + r_h * rpy)
            row_quads.append((r_tl, r_tr, r_br, r_bl))

        all_pts = [p for poly in polys for p in poly] + [tl, tr, br, bl] + [
            p for rq in row_quads for p in rq
        ]
        bbox = (
            max(0, int(min(p[0] for p in all_pts)) - 4),
            max(0, int(min(p[1] for p in all_pts)) - 4),
            min(w_img, int(max(p[0] for p in all_pts)) + 5),
            min(h_img, int(max(p[1] for p in all_pts)) + 5),
        )
        chinese = "".join("".join(x["s"] for x in row) for row in rows)
        return Region(
            bbox,
            style="Hiệu ứng",
            lines=[x["box"] for x in uv_items],
            chinese=chinese,
            quad=(tl, tr, br, bl),
            polys=polys,
            row_quads=row_quads,
        )

    @staticmethod
    def _merge_boxes(groups):
        # Gộp trước các mảnh nằm trên cùng một hàng ngang (vd dấu "..." tách khỏi chữ cuối dòng)
        row_sorted = sorted(groups, key=lambda g: (g[0][1], g[0][0]))
        row_merged = []
        for box, s in row_sorted:
            x, y, r, b = box
            bw, bh = r - x, b - y
            if bh > bw * 1.35:
                row_merged.append((box, s))
                continue
            for idx in range(len(row_merged) - 1, -1, -1):
                px, py, pr, pb = row_merged[idx][0]
                pw, ph = pr - px, pb - py
                if ph > pw * 1.35:
                    continue
                v_overlap = min(b, pb) - max(y, py)
                h_gap = max(x, px) - min(r, pr)
                if v_overlap > 0.45 * min(bh, ph) and (
                    h_gap <= 14
                    or (h_gap <= 0.65 * max(bh, ph) and min(bw, pw) <= 1.6 * max(bh, ph))
                ):
                    nbox = (min(x, px), min(y, py), max(r, pr), max(b, pb))
                    ns = (row_merged[idx][1] + s) if px <= x else (s + row_merged[idx][1])
                    row_merged[idx] = (nbox, ns)
                    break
            else:
                row_merged.append((box, s))

        groups = sorted(row_merged, key=lambda g: (g[0][1], g[0][0]))
        merged = []
        for box, s in groups:
            x, y, r, b = box
            cur_is_vert = (b - y) > (r - x) * 1.35
            cur_lh = (r - x) if cur_is_vert else (b - y)
            for group in reversed(merged):
                l, t, u, v = group.box
                pl, pt, pr, pb = group.lines[-1]
                prev_is_vert = (pb - pt) > (pr - pl) * 1.35
                # Không gộp cột chữ dọc (biển hiệu) với dòng thoại ngang bên dưới
                if cur_is_vert != prev_is_vert:
                    continue
                prev_lh = (pr - pl) if prev_is_vert else (pb - pt)
                lh = max(cur_lh, prev_lh)
                if max(cur_lh, prev_lh) > 2.4 * max(min(cur_lh, prev_lh), 1):
                    continue
                overlap = min(r, u) - max(x, l)
                if (
                    -0.35 * lh <= y - v < 1.12 * lh
                    and overlap > 0.45 * min(r - x, u - l)
                    and abs((x + r - l - u) / 2)
                    < max(1.8 * lh, 0.42 * max(r - x, u - l))
                ):
                    group.box = (min(l, x), min(t, y), max(u, r), max(b, v))
                    group.lines.append(box)
                    group.chinese += s
                    break
            else:
                merged.append(Region(box, lines=[box], chinese=s))
        return merged

    def _matches_original(self, phrase, orig):
        if not orig:
            return True
        match = SequenceMatcher(None, phrase, orig, autojunk=False).find_longest_match()
        if match.size == 0:
            return False
        if len(phrase) > 4 and match.size < 0.25 * len(phrase):
            return False
        return True

    def _recover_low_conf_boxes(self, image, orig, accepted_boxes):
        """Thử crop phóng 2x các khung chữ ngang có độ tin cậy thấp bị RapidOCR đọc nhầm (vd: 哇啊啊)."""
        if not orig:
            return []
        result = self._run_art(image, cache=True)
        recovered = []
        for points, s, conf in result or []:
            if WATERMARK.search(s):
                continue
            p0, p1 = points[0], points[1]
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            if dx <= 0 or abs(dy) > max(4.0, abs(dx) * 0.085):
                continue
            arr = np.array(points)
            x, y = arr.min(axis=0)
            r, b = arr.max(axis=0)
            bw, lh = r - x, b - y
            if bw < 30 or lh > image.width * 0.14:
                continue
            box = (
                max(0, int(x) - 2),
                max(0, int(y) - 2),
                min(image.width, int(r) + 3),
                min(image.height, int(b) + 3),
            )
            if any(
                min(box[2], ax1) > max(box[0], ax0) and min(box[3], ay1) > max(box[1], ay0)
                for ax0, ay0, ax1, ay1 in accepted_boxes
            ):
                continue
            phrase = "".join(HAN.findall(s))
            if phrase and conf >= 0.80 and self._matches_original(phrase, orig):
                continue
            pad_x, pad_y = 40, 28
            cx0, cy0 = max(0, int(x) - pad_x), max(0, int(y) - pad_y)
            cx1, cy1 = min(image.width, int(r) + pad_x), min(image.height, int(b) + pad_y)
            crop = image.crop((cx0, cy0, cx1, cy1))
            crop2x = crop.resize((crop.width * 2, crop.height * 2), Image.Resampling.LANCZOS)
            res2 = self._run_art(crop2x, cache=False)
            crop.close()
            crop2x.close()
            for pts2, s2, conf2 in res2 or []:
                ph2 = "".join(HAN.findall(s2))
                if not ph2 or WATERMARK.search(ph2):
                    continue
                if not self._matches_original(ph2, orig):
                    continue
                arr2 = np.array(pts2) / 2.0
                rx0 = max(0, int(cx0 + arr2[:, 0].min()) - 2)
                ry0 = max(0, int(cy0 + arr2[:, 1].min()) - 2)
                rx1 = min(image.width, int(cx0 + arr2[:, 0].max()) + 3)
                ry1 = min(image.height, int(cy0 + arr2[:, 1].max()) + 3)
                if rx1 > rx0 and ry1 > ry0:
                    recovered.append(((rx0, ry0, rx1, ry1), s2, ph2, conf2))
        return recovered

    def _scan_non_han_dialogue_boxes(self, image, cache=True):
        """Phát hiện khung chữ cho truyện tiếng Hàn/Anh bằng text detector của RapidOCR."""
        rgb = np.asarray(image)
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        det_polys = self._run_det_art(image, cache=cache) or []
        pill_boxes = []
        for pts in det_polys:
            arr = np.array(pts)
            px0, py0 = int(arr[:, 0].min()), int(arr[:, 1].min())
            px1, py1 = int(arr[:, 0].max()), int(arr[:, 1].max())
            if px1 - px0 <= 165 and py1 - py0 <= 46:
                pill_boxes.append((px0, py0, px1, py1))

        rec_res = self._run_art(image, cache=cache) or []
        wm_zones = []
        toon_frag = re.compile(
            r"^(?:[A-Z0-9]{0,2}[T1I]?[O0]{2,}N?|[STYV1I]?T+O+N?|N[O0]{2,}[I1]?X?|ON|TO)$",
            re.I,
        )
        domain_re = re.compile(
            r"(?:^|[^.])[a-z0-9-]{2,}\.(?:com|net|org|top|xyz|info|kr|jp|cn|tv|me|gg|io|cc|co|biz|app|site|club|live)$",
            re.I,
        )
        for pts, s, _ in rec_res:
            txt = (s or "").strip()
            is_domain = bool(domain_re.search(txt))
            is_wm = bool(WATERMARK.search(txt) or LATIN_WATERMARK.search(txt) or is_domain)
            arr = np.array(pts)
            x0, y0 = max(0, int(arr[:, 0].min())), max(0, int(arr[:, 1].min()))
            x1, y1 = min(image.width, int(arr[:, 0].max())), min(image.height, int(arr[:, 1].max()))
            if not is_wm and re.search(r"[A-Za-z]", txt) and toon_frag.fullmatch(txt) and x1 > x0 and y1 > y0:
                pill = rgb[max(0, y1 - 8) : min(image.height, y1 + 48), x0 : min(image.width, x1 + 12)].astype(np.int16)
                rose_cnt = int(
                    ((pill[:, :, 0] > pill[:, :, 1] + 15) & (pill[:, :, 0] > 140) & (pill[:, :, 2] >= pill[:, :, 1] - 5)).sum()
                ) if pill.size else 0
                if rose_cnt >= 150:
                    is_wm = True
                else:
                    bg65 = float(np.percentile(gray[y0:y1, x0:x1], 65))
                    if not _is_enclosed_bubble(rgb, (x0, y0, x1, y1), bg65):
                        is_wm = any(
                            min(px1, x1 + 25) > max(px0, x0 - 10) and (y1 - 24) <= py0 <= (y1 + 16)
                            for px0, py0, px1, py1 in pill_boxes
                        )
            if is_wm:
                is_top_banner = is_domain and y0 < image.height * 0.22
                pad_up = 160 if is_top_banner else 6
                pad_side = 120 if is_top_banner else 14
                pad_down = 48 if is_top_banner else 8
                wm_zones.append(
                    (x0 - pad_side, max(0, y0 - pad_up), x1 + pad_side, y1 + pad_down, 0.01 if is_top_banner else 0.40)
                )
                if not is_top_banner:
                    for px0, py0, px1, py1 in pill_boxes:
                        if min(px1, x1 + 25) > max(px0, x0 - 10) and (y1 - 24) <= py0 <= (y1 + 16):
                            wm_zones.append((px0 - 4, max(0, py0 - 4), px1 + 4, py1 + 4, 0.40))
                    if "toon" in txt.lower() or toon_frag.fullmatch(txt):
                        wm_zones.append((max(0, x0 - 78), max(0, y0 - 8), x0 + 10, min(image.height, y1 + 12), 0.35))
            elif re.fullmatch(r"[0Oo.·]+", txt) and x1 > x0 and y1 > y0 and (y1 - y0) > (x1 - x0) * 1.4:
                if float(np.percentile(gray[y0:y1, x0:x1], 65)) < 165:
                    wm_zones.append((x0 - 2, max(0, y0 - 2), x1 + 2, y1 + 2, 0.40))

        groups = []
        for pts in det_polys:
            p0, p1 = pts[0], pts[1]
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            if dx <= 0:
                continue
            arr = np.array(pts)
            x, y = arr.min(axis=0)
            r, b = arr.max(axis=0)
            bw, lh = r - x, b - y
            if abs(dy) > max(4.0, abs(dx) * 0.085):
                if abs(dy) > max(4.0, abs(dx) * 0.16):
                    continue
                bx0, by0, bx1, by1 = max(0, int(x)), max(0, int(y)), min(image.width, int(r)), min(image.height, int(b))
                bg65 = float(np.percentile(gray[by0:by1, bx0:bx1], 65)) if bx1 > bx0 and by1 > by0 else 0.0
                if not _is_enclosed_bubble(rgb, (bx0, by0, bx1, by1), bg65):
                    continue
            if lh > bw * 1.35:
                if bw > image.width * 0.185:
                    continue
            elif lh > image.width * 0.135:
                is_wide_title = (bw >= lh * 2.2) and (lh <= image.width * 0.165)
                if not is_wide_title:
                    if lh > image.width * 0.30:
                        continue
                    bx0, by0, bx1, by1 = max(0, int(x)), max(0, int(y)), min(image.width, int(r)), min(image.height, int(b))
                    bg65 = float(np.percentile(gray[by0:by1, bx0:bx1], 65)) if bx1 > bx0 and by1 > by0 else 0.0
                    if not _is_enclosed_bubble(rgb, (bx0, by0, bx1, by1), bg65):
                        continue
            box = (
                max(0, int(x) - 2),
                max(0, int(y) - 2),
                min(image.width, int(r) + 3),
                min(image.height, int(b) + 3),
            )
            b_area = (box[2] - box[0]) * (box[3] - box[1])
            if b_area <= 0:
                continue
            if any(
                max(0, min(box[2], wx1) - max(box[0], wx0))
                * max(0, min(box[3], wy1) - max(box[1], wy0))
                >= b_area * min_frac
                for wx0, wy0, wx1, wy1, min_frac in wm_zones
            ):
                continue
            groups.append((box, ""))
        return groups

    def _regions_non_han(self, image, vi):
        det_groups = self._scan_non_han_dialogue_boxes(image, cache=True)
        merged = self._merge_boxes(det_groups)
        if not merged:
            return [], True

        if len(merged) > 1 and not any(re.fullmatch(r"[!?.…！？~—\s]+", s) for s in vi):
            rgb_chk = np.asarray(image)
            gray_chk = cv2.cvtColor(rgb_chk, cv2.COLOR_RGB2GRAY)
            filtered = []
            for reg in merged:
                rx0, ry0, rx1, ry1 = reg.box
                rw, rh = rx1 - rx0, ry1 - ry0
                if len(reg.lines) == 1 and rw <= 170 and (rh > rw * 1.15 or rw <= 120):
                    bg_c = float(np.percentile(gray_chk[ry0:ry1, rx0:rx1], 65))
                    found_c = (
                        _find_bubble_contour(rgb_chk, reg.box, bg_c, pad_mul=(1.8, 1.6), max_area_ratio=None)
                        if bg_c >= 205
                        else None
                    )
                    if found_c is not None:
                        cnt_c, _, _, _, cx1_c, cy1_c = found_c
                        bm_c = np.zeros(rgb_chk.shape[:2], np.uint8)
                        cv2.drawContours(bm_c, [cnt_c + np.array([[[cx1_c, cy1_c]]])], -1, 1, -1)
                        bm_c = cv2.erode(bm_c, np.ones((11, 11), np.uint8))
                        ink_c = (gray_chk[ry0:ry1, rx0:rx1] < 135) & (bm_c[ry0:ry1, rx0:rx1] > 0)
                    else:
                        ink_c = gray_chk[ry0 + 6 : max(ry0 + 7, ry1 - 6), rx0 + 6 : max(rx0 + 7, rx1 - 6)] < 135
                    n_cc_raw, _, st_c, _ = cv2.connectedComponentsWithStats(np.uint8(ink_c))
                    n_cc = sum(1 for ci in range(1, n_cc_raw) if st_c[ci, cv2.CC_STAT_AREA] >= 12)
                    ys_c, xs_c = np.where(ink_c)
                    iw_c = int(xs_c.max() - xs_c.min() + 1) if len(xs_c) else 0
                    ih_c = int(ys_c.max() - ys_c.min() + 1) if len(ys_c) else 0
                    if n_cc <= 3 and iw_c <= 68 and ih_c <= 150 and (ih_c >= iw_c * 1.5 or rh > rw * 1.15):
                        continue
                    if found_c is None and n_cc <= 2 and bg_c < 232 and iw_c <= 80:
                        continue
                    if rh > rw * 1.15 and n_cc <= 4:
                        cx0, cy0 = max(0, rx0 - 20), max(0, ry0 - 20)
                        cx1, cy1 = min(image.width, rx1 + 20), min(image.height, ry1 + 20)
                        crop2x = image.crop((cx0, cy0, cx1, cy1)).resize(
                            ((cx1 - cx0) * 2, (cy1 - cy0) * 2), Image.Resampling.LANCZOS
                        )
                        res2 = self._run_art(crop2x, cache=False) or []
                        crop2x.close()
                        txt2 = "".join((s or "").strip() for _, s, _ in res2)
                        if txt2 and re.fullmatch(r"[!！?？.…·~|lI1]+", txt2):
                            continue
                filtered.append(reg)
            if filtered:
                merged = filtered

        if len(vi) > len(merged):
            no_dots = [s for s in vi if s.strip(".…·~—- ")]
            if no_dots:
                vi = no_dots

        if len(merged) > len(vi):
            rgb = np.asarray(image)
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            word_cap = len(" ".join(vi).split())
            candidates = []
            for idx, reg in enumerate(merged):
                rx0, ry0, rx1, ry1 = reg.box
                rw, rh = rx1 - rx0, ry1 - ry0
                patch = gray[ry0:ry1, rx0:rx1]
                bg65 = float(np.percentile(patch, 65)) if patch.size else 0.0
                is_bubble = _is_enclosed_bubble(rgb, reg.box, bg65)
                is_multi_bright = len(reg.lines) >= 2 and bg65 >= 180
                is_white_bubble_col = bg65 >= 232 and rw >= 60 and rh >= 35
                tier = (
                    2
                    if is_bubble
                    else 1
                    if (is_multi_bright or is_white_bubble_col)
                    else 0
                )
                non_edge = 0 if (rx1 >= image.width - 10 or ry1 >= image.height - 60) else 1
                candidates.append((tier, non_edge, bg65, rw * rh, idx))
            candidates.sort()
            bubble_cnt = sum(1 for t, *_ in candidates if t == 2)
            drop_indices = set()
            for tier, _, _, _, idx in candidates:
                rem = len(merged) - len(drop_indices)
                if rem <= len(vi):
                    break
                if tier == 0 or bubble_cnt >= len(vi) or rem > word_cap or (tier == 1 and len(vi) > 1):
                    drop_indices.add(idx)
            if drop_indices:
                merged = [reg for i, reg in enumerate(merged) if i not in drop_indices]

        if len(merged) == 1:
            merged[0].text = " ".join(vi)
            return merged, False
        if len(merged) == len(vi):
            for reg, txt in zip(merged, vi):
                reg.text = txt
            return merged, False
        sentences = SENTENCE_SPLIT.split(" ".join(vi))
        if len(sentences) == len(merged):
            for reg, txt in zip(merged, sentences):
                reg.text = txt
            return merged, False
        assign_automatically(merged, vi)
        return merged, False

    def regions(self, image, vi):
        if not vi:
            return [], False
        if self.is_non_han:
            return self._regions_non_han(image, vi)
        scanned, dropped_non_bubble, tilted = self._scan_dialogue_boxes(
            image, orig=self.original, collect_tilted=True
        )
        groups = []
        ambiguous = False
        accepted_boxes = []
        for box, s, phrase, conf in scanned:
            if not self._matches_original(phrase, self.original):
                continue
            ambiguous |= conf < 0.68
            groups.append((box, s))
            accepted_boxes.append(box)
        if self.original:
            rec_so_far = "".join(HAN.findall("".join(s for _, s in groups)))
            cov_so_far = sum(
                m.size
                for m in SequenceMatcher(
                    None, self.original, rec_so_far, autojunk=False
                ).get_matching_blocks()
            )
            if cov_so_far < len(self.original) * 0.75:
                for rbox, rs, _rph, rconf in self._recover_low_conf_boxes(
                    image, self.original, accepted_boxes
                ):
                    ambiguous |= rconf < 0.68
                    groups.append((rbox, rs))
                    accepted_boxes.append(rbox)
        has_dropped_sfx = dropped_non_bubble or any(
            c in self.SFX_CHARS for c in (self.original or "")
        )
        has_copyright = dropped_non_bubble or bool(WATERMARK.search(self.original or ""))
        if (has_dropped_sfx or has_copyright) and vi:
            cleaned_vi = []
            for line in vi:
                s_clean = line.strip()
                if has_copyright:
                    s_clean = COPYRIGHT_VI.sub("", s_clean).strip()
                if has_dropped_sfx and s_clean:
                    s_clean = re.sub(r"\s*\([^)]{8,}\)\.?\s*$", "", s_clean).strip()
                    s_clean = re.sub(
                        r"^(?:(?:ha\s*ha|hừ|khụ|phụt|rầm|ầm|gào|bốp|vù|rừm\s*rừm|tút\s*tút|vút|vèo)[.!?…\s]*)+",
                        "",
                        s_clean,
                        flags=re.I,
                    ).strip()
                if s_clean:
                    cleaned_vi.append(s_clean)
            if cleaned_vi:
                vi = cleaned_vi
        merged = self._merge_boxes(groups)
        if not merged and tilted:
            panel = self._build_tilted_panel(tilted, image.size)
            if panel is not None:
                panel.text = "\n".join(vi)
                return [panel], False
        if not merged:
            return [], True
        if len(vi) > len(merged):
            no_dots = [s for s in vi if s.strip(".…·~—- ")]
            if no_dots:
                vi = no_dots
        if self.original:
            recognized = "".join(
                HAN.findall("".join(group.chinese for group in merged))
            )
            covered = sum(
                m.size
                for m in SequenceMatcher(
                    None, self.original, recognized, autojunk=False
                ).get_matching_blocks()
            )
            ambiguous |= covered < len(self.original) * 0.70
        sentences = SENTENCE_SPLIT.split(" ".join(vi))
        counts = [max(1, len(re.findall(r"[。？！!?~]+", g.chinese))) for g in merged]
        if len(sentences) == sum(counts):
            segments = []
            offset = 0
            for count in counts:
                segments.append(" ".join(sentences[offset : offset + count]))
                offset += count
        elif len(vi) == len(merged) and all(
            s.rstrip('”’"').endswith((".", "!", "?", "…", ":", "~", "—"))
            or len(s) < 42
            for s in vi[:-1]
        ):
            segments = vi
        else:
            segments = sentences
        if len(merged) == 1:
            segments = [" ".join(vi)]
        if len(segments) != len(merged):
            return merged, True
        for region, txt in zip(merged, segments):
            region.text = txt
        return merged, ambiguous

    def regions_unfiltered(self, image):
        """Phát hiện khung chữ thoại không lọc theo self.original (fallback khi OCR gốc sai khác ký tự)."""
        if self.is_non_han:
            return self._merge_boxes(self._scan_non_han_dialogue_boxes(image, cache=True))
        scanned, _ = self._scan_dialogue_boxes(image)
        return self._merge_boxes([(box, s) for box, s, _, _ in scanned])

    @staticmethod
    def _edges_overlap(edge_bot, edge_top):
        return any(
            min(bx1, tx1) - max(bx0, tx0) > 0.35 * min(bx1 - bx0, tx1 - tx0)
            for bx0, _, bx1, _ in edge_bot
            for tx0, _, tx1, _ in edge_top
        )

    def has_seam_split(
        self, cur_art, cur_orig, nxt_art, nxt_orig, cur_non_han=False, nxt_non_han=False
    ):
        """Kiểm tra có bóng thoại bị cắt ngang qua ranh giới giữa hai trang liên tiếp không."""
        if cur_art.width != nxt_art.width:
            return False
        scanned, _ = self._scan_dialogue_boxes(cur_art, orig=cur_orig)
        # Trường hợp A: mép dưới trang hiện tại có chữ thoại không thuộc cur_orig nhưng khớp đầu nxt_orig
        bottom_cutoff = cur_art.height - max(280, round(cur_art.height * 0.22))
        unmatched_bottom = "".join(
            phrase
            for box, _, phrase, _ in scanned
            if box[3] >= bottom_cutoff and not self._matches_original(phrase, cur_orig)
        )
        if not unmatched_bottom:
            # Bao gồm chữ bị lọc khỏi cur_orig (ví dụ chữ dọc "慕仙洲新" khớp đầu nxt_orig "新手村")
            all_bottom, _ = self._scan_dialogue_boxes(cur_art, orig=nxt_orig)
            unmatched_bottom = "".join(
                phrase
                for box, _, phrase, _ in all_bottom
                if box[3] >= bottom_cutoff and not self._matches_original(phrase, cur_orig)
            )
        if unmatched_bottom and nxt_orig:
            m = SequenceMatcher(
                None, unmatched_bottom, nxt_orig, autojunk=False
            ).find_longest_match().size
            if m >= min(2, len(unmatched_bottom)) and (
                len(unmatched_bottom) <= 3 or m >= 0.45 * len(unmatched_bottom)
            ):
                return True
        # Trường hợp B: cur_orig mới phủ được một phần trên cur_art, phần còn thiếu nằm ở đầu nxt_art
        if cur_orig:
            matched_cur = "".join(
                phrase for _, _, phrase, _ in scanned if self._matches_original(phrase, cur_orig)
            )
            covered = sum(
                blk.size
                for blk in SequenceMatcher(
                    None, cur_orig, matched_cur, autojunk=False
                ).get_matching_blocks()
            )
            if covered < len(cur_orig) * 0.80 and len(cur_orig) - covered >= 4:
                top_h = min(nxt_art.height, max(850, round(nxt_art.height * 0.55)))
                top_boxes, _ = self._scan_dialogue_boxes(
                    nxt_art.crop((0, 0, nxt_art.width, top_h)), orig=cur_orig, cache=False
                )
                top_zh = "".join(phrase for _, _, phrase, _ in top_boxes)
                if top_zh:
                    m_cur = SequenceMatcher(
                        None, top_zh, cur_orig, autojunk=False
                    ).find_longest_match().size
                    m_nxt = (
                        SequenceMatcher(
                            None, top_zh, nxt_orig, autojunk=False
                        ).find_longest_match().size
                        if nxt_orig
                        else 0
                    )
                    if m_cur >= 2 and (m_cur > m_nxt or top_zh in cur_orig):
                        return True
        # Trường hợp C: có hộp chữ dọc/ngang bị cắt sát mép dưới cur_art và mép trên nxt_art
        if cur_non_han or nxt_non_han:
            cur_det = self._scan_non_han_dialogue_boxes(cur_art, cache=True)
            edge_bot = [b for b, _ in cur_det if b[3] >= cur_art.height - 15]
            if edge_bot:
                nxt_crop = nxt_art.crop((0, 0, nxt_art.width, min(nxt_art.height, 450)))
                nxt_det = self._scan_non_han_dialogue_boxes(nxt_crop, cache=False)
                edge_top = [b for b, _ in nxt_det if b[1] <= 15]
                if self._edges_overlap(edge_bot, edge_top):
                    return True
        edge_bot = [b for b, *_ in scanned if b[3] >= cur_art.height - 15]
        if edge_bot:
            top_boxes, _ = self._scan_dialogue_boxes(
                nxt_art.crop((0, 0, nxt_art.width, min(nxt_art.height, 450))),
                orig=nxt_orig or cur_orig,
                cache=False,
            )
            edge_top = [b for b, *_ in top_boxes if b[1] <= 15]
            if self._edges_overlap(edge_bot, edge_top):
                return True
        return False


def _supports_vietnamese(font):
    nd = font.getmask("\uE000")
    nd_sig = (nd.size, bytes(nd))
    return all(
        (m := font.getmask(c)).size != (0, 0) and (m.size, bytes(m)) != nd_sig
        for c in "ảộđĐưỡiệằữ"
    )


@lru_cache(256)
def typeface(size, effect, kind="speech"):
    local_fonts = ROOT / "fonts"
    win_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if effect or kind in ("narration", "free", "sfx", "narrow"):
        candidates = [
            local_fonts / "BeVietnamPro-Bold.ttf",
            local_fonts / "PlaypenSans-Bold.ttf",
            win_fonts / "arialbd.ttf",
            win_fonts / "tahomabd.ttf",
            win_fonts / "segoeuib.ttf",
        ]
    else:
        candidates = [
            local_fonts / "PlaypenSans-Bold.ttf",
            local_fonts / "BeVietnamPro-Bold.ttf",
            local_fonts / "FuzzyBubbles-Bold.ttf",
            win_fonts / "arial.ttf",
            win_fonts / "tahoma.ttf",
        ]
    for path in candidates:
        if path.exists():
            font = ImageFont.truetype(str(path), size)
            if _supports_vietnamese(font):
                return font
    return ImageFont.truetype(str(win_fonts / "arial.ttf"), size)


def _paint_tilted_panel(image, region):
    """Xóa chữ lẫn quầng sáng quanh chữ nghiêng và đặt từng dòng Việt đúng hàng chữ gốc."""
    x, y, r, b = region.box
    tl, tr, br, bl = region.quad
    original = np.array(image)
    wpatch = original[y:b, x:r].copy()
    wg = cv2.cvtColor(wpatch, cv2.COLOR_RGB2GRAY)

    # Bảo vệ vùng tóc/nhân vật chạm mép trái
    bright_blobs = np.uint8(wg > 165)
    n_lbl, labels, stats, _ = cv2.connectedComponentsWithStats(bright_blobs)
    char_mask = np.zeros_like(wg)
    for lbl in range(1, n_lbl):
        lx, ly, lw, lh, area = stats[lbl]
        if lx <= 3 and area > 5000:
            char_mask[labels == lbl] = 1
    protect_char = cv2.dilate(char_mask, np.ones((3, 3), np.uint8))

    quad_mask = np.zeros_like(wg)
    q_erase = [
        [max(0, round(tl[0] - x - 90)), round(tl[1] - y)],
        [round(tr[0] - x), round(tr[1] - y)],
        [round(br[0] - x), round(br[1] - y)],
        [max(0, round(bl[0] - x - 90)), round(bl[1] - y)],
    ]
    cv2.fillPoly(quad_mask, [np.array(q_erase, dtype=np.int32)], 1)
    for poly in region.polys:
        pts_roi = np.array(
            [[round(pt[0] - x), round(pt[1] - y)] for pt in poly], dtype=np.int32
        )
        cv2.fillPoly(quad_mask, [pts_roi], 1)
    quad_mask = cv2.dilate(quad_mask, np.ones((31, 31), np.uint8))

    # Ước lượng nền tối sạch của màn hình bằng MORPH_OPEN lớn để nuốt cả chữ lẫn quầng sáng mờ
    bg_open = cv2.morphologyEx(
        wg, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (95, 95))
    )
    glow_diff = wg.astype(np.int16) - bg_open.astype(np.int16)
    strokes = np.uint8(glow_diff > 9) & quad_mask & (1 - protect_char)
    mask = cv2.dilate(strokes, np.ones((15, 15), np.uint8)) & (1 - protect_char)
    wpatch = cv2.inpaint(wpatch, mask, 7, cv2.INPAINT_TELEA)

    clean_text = region.text.replace("【", "[").replace("】", "]")
    raw_lines = [ln.strip() for ln in clean_text.splitlines() if ln.strip()]

    def _warp_overlay(overlay_im, dst_quad):
        nonlocal wpatch
        ow, oh = overlay_im.size
        src_pts = np.float32([[0, 0], [ow, 0], [ow, oh], [0, oh]])
        dst_pts = np.float32([[p[0] - x, p[1] - y] for p in dst_quad])
        mat = cv2.getPerspectiveTransform(src_pts, dst_pts)
        warped = cv2.warpPerspective(
            np.asarray(overlay_im),
            mat,
            (r - x, b - y),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )
        alpha = warped[:, :, 3:4].astype(np.float32) / 255.0
        blended = (
            wpatch.astype(np.float32) * (1.0 - alpha)
            + warped[:, :, :3].astype(np.float32) * alpha
        )
        wpatch = np.clip(blended, 0, 255).astype(np.uint8)

    if region.row_quads and len(region.row_quads) == len(raw_lines):
        # Đặt từng dòng tiếng Việt đè chính xác lên từng hàng chữ gốc
        for ln, rquad in zip(raw_lines, region.row_quads):
            rtl, rtr, rbr, rbl = rquad
            rw = max(80, round(math.hypot(rtr[0] - rtl[0], rtr[1] - rtl[1])))
            rh = max(24, round(math.hypot(rbl[0] - rtl[0], rbl[1] - rtl[1])))
            f = typeface(14, True)
            for size in range(min(48, max(16, round(rh * 0.72))), 12, -1):
                cand = typeface(size, True)
                if cand.getlength(ln) <= rw - 24:
                    f = cand
                    break
            ov = Image.new("RGBA", (rw, rh), (0, 0, 0, 0))
            od = ImageDraw.Draw(ov)
            bbox_t = f.getbbox(ln, anchor="ls")
            ty = max(f.size, min(rh - 4, (rh + (bbox_t[3] - bbox_t[1])) // 2))
            od.text(
                (4, ty),
                ln,
                font=f,
                anchor="ls",
                fill=(248, 251, 255, 255),
                stroke_width=2,
                stroke_fill=(22, 30, 62, 230),
            )
            _warp_overlay(ov, rquad)
        image.paste(Image.fromarray(wpatch), (x, y))
        return

    panel_w = max(80, round(math.hypot(tr[0] - tl[0], tr[1] - tl[1])))
    panel_h = max(80, round(math.hypot(bl[0] - tl[0], bl[1] - tl[1])))
    chosen_font = None
    chosen_lines = raw_lines
    chosen_step = 24
    for size in range(min(54, max(14, round(panel_h / max(len(raw_lines), 1) * 0.72))), 10, -1):
        f = typeface(size, True)
        wrapped = []
        for para in raw_lines:
            words = para.split()
            cur_line = ""
            for word in words:
                nxt = (cur_line + " " + word).strip()
                if cur_line and f.getlength(nxt) > panel_w - 12:
                    wrapped.append(cur_line)
                    cur_line = word
                else:
                    cur_line = nxt
            if cur_line:
                wrapped.append(cur_line)
        step = max(1, round(size * 1.24))
        total_h = len(wrapped) * step
        max_w = max((f.getlength(s) for s in wrapped), default=0)
        if total_h <= panel_h - 6 and max_w <= panel_w - 6:
            chosen_font = f
            chosen_lines = wrapped
            chosen_step = step
            break
    if chosen_font is None:
        chosen_font = typeface(11, True)
        chosen_step = 14

    overlay = Image.new("RGBA", (panel_w, panel_h), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    y_cursor = max(4, (panel_h - len(chosen_lines) * chosen_step) // 2)
    for ln in chosen_lines:
        odraw.text(
            (4, y_cursor),
            ln,
            font=chosen_font,
            fill=(248, 251, 255, 255),
            stroke_width=2,
            stroke_fill=(22, 30, 62, 230),
        )
        y_cursor += chosen_step

    _warp_overlay(overlay, (tl, tr, br, bl))
    image.paste(Image.fromarray(wpatch), (x, y))


def _find_bubble_contour(original_rgb, box, bg_est, pad_mul=(1.6, 0.85), max_area_ratio=4.8):
    """Flood-fill vùng nền đồng nhất quanh khung chữ và kiểm tra biên tương phản kín."""
    x1, y1, x2, y2 = [int(v) for v in box]
    bw, bh = x2 - x1, y2 - y1
    H, W = original_rgb.shape[:2]
    mx = max(int(bw * pad_mul[0]), int(bh * 0.55) if bh > bw * 1.35 else 0) + 40
    my = int(bh * pad_mul[1]) + 40
    cx1, cy1 = max(0, x1 - mx), max(0, y1 - my)
    cx2, cy2 = min(W, x2 + mx), min(H, y2 + my)
    crop = original_rgb[cy1:cy2, cx1:cx2]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    lb = (x1 - cx1, y1 - cy1, x2 - cx1, y2 - cy1)

    same = (np.abs(gray.astype(np.int16) - bg_est) <= 28).astype(np.uint8) * 255
    same = cv2.morphologyEx(same, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    pw, ph = int(bw * 0.22), int(bh * 0.22)
    same[lb[1] + ph : max(lb[1] + ph + 1, lb[3] - ph), lb[0] + pw : max(lb[0] + pw + 1, lb[2] - pw)] = 255
    _, lab = cv2.connectedComponents(same)
    seed = lab[(lb[1] + lb[3]) // 2, (lb[0] + lb[2]) // 2]
    if seed == 0:
        return None

    region = (lab == seed).astype(np.uint8) * 255
    cnts, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cnts:
        return None
    region.fill(0)
    cv2.drawContours(region, [max(cnts, key=cv2.contourArea)], -1, 255, -1)
    k = min(45, max(9, int(min(bw, bh) * 0.35))) | 1
    region = cv2.morphologyEx(
        region, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    )
    _, lab2 = cv2.connectedComponents(region)
    s2 = lab2[(lb[1] + lb[3]) // 2, (lb[0] + lb[2]) // 2]
    if s2 == 0:
        return None
    region = (lab2 == s2).astype(np.uint8) * 255
    cnts, _ = cv2.findContours(region, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cnt = max(cnts, key=cv2.contourArea)
    area = cv2.contourArea(cnt)
    box_area = max(1, bw * bh)
    bx, by, bbw, bbh = cv2.boundingRect(cnt)
    touches = bx <= 1 or by <= 1 or bx + bbw >= region.shape[1] - 1 or by + bbh >= region.shape[0] - 1
    if touches and (cx1 > 0 and cy1 > 0 and cx2 < W and cy2 < H):
        return None
    if max_area_ratio is not None and (area > box_area * max_area_ratio or area < box_area * 1.05):
        return None

    # Chỉ tin bóng thoại khi có viền tương phản bao quanh
    fillm = np.zeros_like(region)
    cv2.drawContours(fillm, [cnt], -1, 255, -1)
    band = cv2.dilate(fillm, np.ones((9, 9), np.uint8)) & ~cv2.dilate(fillm, np.ones((3, 3), np.uint8))
    bvals = gray[band > 0]
    if bvals.size and np.mean(np.abs(bvals.astype(np.int16) - bg_est) > 42) < 0.42:
        return None
    return cnt, area, bbw, bbh, cx1, cy1


def _is_enclosed_bubble(original_rgb, box, bg_est):
    """Kiểm tra nhanh khung chữ có nằm gọn trong bóng thoại trắng viền kín (kể cả bóng tròn to/dọc)."""
    x1, y1, x2, y2 = [int(v) for v in box]
    if x2 - x1 < 20 or y2 - y1 < 18 or bg_est < 205:
        return False
    sub = original_rgb[y1:y2, x1:x2]
    sat = sub.max(axis=2).astype(np.int16) - sub.min(axis=2).astype(np.int16)
    if float(np.median(sat)) > 26.0:
        return False
    return _find_bubble_contour(
        original_rgb, box, bg_est, pad_mul=(1.8, 1.6), max_area_ratio=None
    ) is not None


def _analyze_bubble(original_rgb, box, bg_est):
    """Phân tích hình học bóng thoại bằng flood-fill biên kín để chèn chữ khít hình thật."""
    x1, y1, x2, y2 = [int(v) for v in box]
    bw, bh = x2 - x1, y2 - y1
    if bw < 20 or bh < 18 or bg_est < 165:
        return "speech", None, box
    is_tall = bh > bw * 1.35
    found = _find_bubble_contour(
        original_rgb, box, bg_est, max_area_ratio=(6.5 if is_tall else 4.8)
    )
    if found is None:
        return "speech", None, box
    cnt, area, bbw, bbh, cx1, cy1 = found
    box_area = max(1, bw * bh)

    poly = (cv2.approxPolyDP(cnt, 0.008 * cv2.arcLength(cnt, True), True).reshape(-1, 2)) + np.array([cx1, cy1])
    px1, py1 = int(poly[:, 0].min()), int(poly[:, 1].min())
    px2, py2 = int(poly[:, 0].max()), int(poly[:, 1].max())
    ix = max(0, min(x2, px2) - max(x1, px1)) * max(0, min(y2, py2) - max(y1, py1))
    off_x = abs((x1 + x2) / 2 - (px1 + px2) / 2) / max(1, px2 - px1)
    off_y = abs((y1 + y2) / 2 - (py1 + py2) / 2) / max(1, py2 - py1)
    max_w_mul = 4.5 if is_tall else 2.2
    if (
        ix < 0.72 * box_area
        or (not is_tall and (px2 - px1) * (py2 - py1) > 4.2 * box_area)
        or (px2 - px1) > bw * max_w_mul
        or (py2 - py1) > bh * 2.2
        or off_x >= 0.14
        or off_y >= 0.14
    ):
        return "speech", None, box

    hull = cv2.convexHull(cnt)
    solidity = area / max(cv2.contourArea(hull), 1.0)
    rect_ratio = area / max(bbw * bbh, 1.0)
    circ = 4 * np.pi * area / max(cv2.arcLength(cnt, True) ** 2, 1.0)
    kind = "speech"
    if circ < 0.30:
        return "speech", None, box
    if rect_ratio > 0.90 and solidity > 0.95:
        kind = "narration"
    elif solidity < 0.90:
        try:
            d = cv2.convexityDefects(cnt, cv2.convexHull(cnt, returnPoints=False))
            depth_thr = 0.035 * np.sqrt(area)
            defects = (
                [v / 256.0 for v in d.reshape(-1, 4)[:, 3] if v / 256.0 > depth_thr]
                if d is not None
                else []
            )
            if len(defects) >= 5:
                approx = cv2.approxPolyDP(cnt, 0.012 * cv2.arcLength(cnt, True), True)
                kind = "shout" if len(approx) / len(defects) < 2.6 else "thought"
        except cv2.error:
            pass
    return kind, poly.astype(np.int32), (px1, py1, px2, py2)


def _polygon_profile(poly, bbox):
    """Tính hồ sơ bề rộng theo từng dải dọc y và tâm vùng rộng nhất của đa giác bóng thoại."""
    x1, y1, x2, y2 = bbox
    W, H = max(1, x2 - x1), max(1, y2 - y1)
    m = np.zeros((H, W), np.uint8)
    cv2.fillPoly(m, [(poly - np.array([x1, y1])).astype(np.int32)], 1)

    widths = np.zeros(H, dtype=np.float32)
    mids = np.full(H, W * 0.5, dtype=np.float32)
    for row_idx in range(H):
        xs = np.flatnonzero(m[row_idx])
        if xs.size:
            widths[row_idx] = float(xs[-1] - xs[0] + 1)
            mids[row_idx] = float(xs[0] + xs[-1]) * 0.5

    w2 = widths * widths
    w2_sum = float(w2.sum())
    if w2_sum > 0:
        cy_pref = float((np.arange(H, dtype=np.float32) * w2).sum() / w2_sum)
        cx_pref = float((mids * w2).sum() / w2_sum)
    else:
        cy_pref = H * 0.5
        cx_pref = W * 0.5

    cx_i = max(0, min(W - 1, int(round(cx_pref))))
    half = np.zeros(H, dtype=np.float32)
    for row_idx in range(H):
        row = m[row_idx]
        if not row[cx_i]:
            continue
        left = cx_i
        while left > 0 and row[left - 1]:
            left -= 1
        right = cx_i
        while right < W - 1 and row[right + 1]:
            right += 1
        half[row_idx] = min(cx_i - left, right - cx_i)

    def chord(ya, yb):
        a, b_idx = max(0, int(ya)), min(H, int(yb) + 1)
        if b_idx <= a:
            return 0.0
        return float(half[a:b_idx].min()) * 2.0

    return chord, cx_pref, cy_pref


def _chord_width_fn(poly, bbox):
    """Tính bề rộng khả dụng theo từng dải dọc y bên trong đa giác bóng thoại."""
    return _polygon_profile(poly, bbox)[0]


def _balanced_wrap(text, font, max_w):
    """Ngắt dòng cân bằng độ rộng thay vì dồn hết về dòng đầu và để sót 1 từ ở dòng cuối."""
    para_lines = []
    cache = {}
    space = font.getlength(" ")

    def word_w(w):
        v = cache.get(w)
        if v is None:
            v = cache[w] = font.getlength(w)
        return v

    def greedy(words, limit):
        lines, cur, cw = [], [], 0.0
        for w in words:
            ww = word_w(w)
            nw = ww if not cur else cw + space + ww
            if nw <= limit or not cur:
                cur.append(w)
                cw = nw
            else:
                lines.append(cur)
                cur, cw = [w], ww
        if cur:
            lines.append(cur)
        return lines

    for para in text.splitlines():
        words = para.split()
        if not words:
            continue
        base = greedy(words, max_w)
        n_lines = len(base)
        if n_lines > 1:
            lo, hi = max(word_w(w) for w in words), max_w
            best = base
            for _ in range(8):
                mid = (lo + hi) / 2.0
                cand = greedy(words, mid)
                if len(cand) <= n_lines:
                    best, hi = cand, mid
                else:
                    lo = mid
            base = best
        para_lines.extend(" ".join(ln) for ln in base)
    return para_lines


def _contour_greedy_wrap(text, font, step, chord, fill, H, yc, longest_w):
    """Ngắt dòng theo độ rộng thực của từng tầng đa giác khi bóng thoại thuôn nhọn lệch tâm."""
    words = text.split()
    if not words:
        return None
    asc, desc = font.getmetrics()
    max_lines = max(1, int((H * fill - 2.0) / max(1, step)))
    for n_est in range(1, min(max_lines, len(words)) + 1):
        span_h = (n_est - 1) * step + asc + desc
        top0 = max(4.0 + asc, min(H - 4.0 - span_h + asc, yc - (span_h * 0.5) + asc))
        lines, cur = [], []
        wi = 0
        failed = False
        for li in range(max_lines):
            yb = top0 + li * step
            if yb + desc > H - 4:
                failed = True
                break
            lim = chord(yb - asc, yb + desc) * fill - 2.0
            if lim < longest_w and wi < len(words):
                if not cur:
                    continue
            cur = []
            while wi < len(words):
                cand = words[wi] if not cur else f"{' '.join(cur)} {words[wi]}"
                if font.getlength(cand) <= lim:
                    cur.append(words[wi])
                    wi += 1
                else:
                    break
            if cur:
                lines.append(" ".join(cur))
            if wi >= len(words):
                break
        if not failed and wi >= len(words) and lines:
            return lines
    return None


def _fit_balanced_layout(text, box, effect, kind="speech", poly=None, return_anchor=False):
    """Tìm nhị phân cỡ chữ lớn nhất vừa khít khung/đa giác bóng thoại với các dòng cân bằng."""
    x, y, r, b = box
    W, H = max(8, r - x), max(8, b - y)
    if poly is not None:
        chord, cx_pref, cy_pref = _polygon_profile(poly, box)
    else:
        chord, cx_pref, cy_pref = None, W * 0.5, H * 0.5
    fill = 0.94 if kind == "narration" else (0.82 if kind in ("thought", "shout") else 0.89)
    if poly is None:
        fill = 0.95
    font_kind = "narrow" if (W < 165 or b - y > W * 1.35) else kind

    def _check_poly_lines(f, lines, step, bounds, low, high):
        if (high - low) > H * fill - 2:
            return None
        y_centers = []
        for yc in (cy_pref, H * 0.5, (cy_pref + H * 0.5) * 0.5):
            if all(abs(yc - prev) > 2.0 for prev in y_centers):
                y_centers.append(yc)
        for yc in y_centers:
            top0 = yc - (low + high) * 0.5
            lo_bound = 4.0 - low
            hi_bound = H - 4.0 - high
            if lo_bound <= hi_bound:
                top0 = max(lo_bound, min(hi_bound, top0))
            if all(
                f.getlength(s) <= chord(top0 + i * step + bounds[i][1], top0 + i * step + bounds[i][3]) * fill - 2.0
                for i, s in enumerate(lines)
            ):
                return top0
        return None

    def try_size(size, strict=True):
        f = typeface(size, effect, font_kind)
        step = max(1, round(size * 1.24))
        max_w = max(12.0, W * fill - 2.0)

        if poly is None or not strict:
            lines = _balanced_wrap(text, f, max_w)
            if not lines:
                return False, None
            bounds = [f.getbbox(s, anchor="ms") for s in lines]
            low = min(i * step + k[1] for i, k in enumerate(bounds))
            high = max(i * step + k[3] for i, k in enumerate(bounds))
            max_line_w = max(f.getlength(s) for s in lines)
            lay = (f, lines, step, low, high)
            top0 = (H - low - high) * 0.5
            if not strict:
                return True, (lay, W * 0.5, top0)
            if (high - low) > H * fill - 2 or max_line_w > max_w:
                return False, (lay, W * 0.5, top0)
            return True, (lay, W * 0.5, top0)

        words = text.split()
        if not words:
            return False, None
        longest_w = max(f.getlength(w) for w in words)
        tried_lims = []
        last_lay = None
        for frac in (0.90, 0.78, 0.66, 0.54, 0.42, 0.32, 1.0):
            lim = max(longest_w, max_w * frac)
            if any(abs(lim - prev) < 1.5 for prev in tried_lims):
                continue
            tried_lims.append(lim)
            lines = _balanced_wrap(text, f, lim)
            if not lines:
                continue
            bounds = [f.getbbox(s, anchor="ms") for s in lines]
            low = min(i * step + k[1] for i, k in enumerate(bounds))
            high = max(i * step + k[3] for i, k in enumerate(bounds))
            lay = (f, lines, step, low, high)
            last_lay = (lay, cx_pref, (H - low - high) * 0.5)
            top0 = _check_poly_lines(f, lines, step, bounds, low, high)
            if top0 is not None:
                return True, (lay, cx_pref, top0)

        if "\n" not in text.strip():
            c_lines = _contour_greedy_wrap(text, f, step, chord, fill, H, cy_pref, longest_w)
            if c_lines:
                bounds = [f.getbbox(s, anchor="ms") for s in c_lines]
                low = min(i * step + k[1] for i, k in enumerate(bounds))
                high = max(i * step + k[3] for i, k in enumerate(bounds))
                top0 = _check_poly_lines(f, c_lines, step, bounds, low, high)
                if top0 is not None:
                    return True, ((f, c_lines, step, low, high), cx_pref, top0)
        return False, last_lay

    lo, hi = 5, min(96, max(12, H))
    best = None
    while lo <= hi:
        mid = (lo + hi) // 2
        ok, res = try_size(mid, strict=True)
        if ok:
            best, lo = res, mid + 1
        else:
            hi = mid - 1
    if best is None or (poly is not None and best[0][0].size < 10):
        if poly is not None:
            return (None, 0.0, 0.0) if return_anchor else None
        fb = try_size(4, strict=False)[1]
        return fb if return_anchor else fb[0]
    return best if return_anchor else best[0]


def _sample_styled_colors(wpatch, stroke_mask):
    """Lấy mẫu màu chữ gốc (vd chữ hồng/xanh nổi trên nền tranh) và phát hiện viền hào quang trắng."""
    if not stroke_mask.any():
        return None, None
    px = wpatch[stroke_mask]
    if len(px) < 20:
        return None, None
    sat = px.max(axis=1).astype(np.int16) - px.min(axis=1).astype(np.int16)
    vivid = px[sat >= 36]
    if len(vivid) < max(20, int(len(px) * 0.14)):
        return None, None
    vsat = vivid.max(axis=1).astype(np.int16) - vivid.min(axis=1).astype(np.int16)
    top_vivid = vivid[vsat >= np.percentile(vsat, 40)]
    ink_rgb = tuple(int(v) for v in np.median(top_vivid, axis=0))

    su8 = np.uint8(stroke_mask)
    halo_ring = (cv2.dilate(su8, np.ones((11, 11), np.uint8)) > 0) & (~stroke_mask)
    has_white_halo = False
    if halo_ring.any():
        halo_px = wpatch[halo_ring]
        has_white_halo = float((halo_px.min(axis=1) > 234).mean()) >= 0.20
    stroke_rgb = (255, 255, 255) if (has_white_halo or np.mean(ink_rgb) < 175) else (25, 23, 28)
    return ink_rgb, stroke_rgb


def paint(image, region):
    x, y, r, b = region.box
    if not region.text.strip() or r <= x or b <= y:
        raise ValueError("Khung thoại trống.")
    if region.quad is not None:
        _paint_tilted_panel(image, region)
        return
    original = np.array(image)
    patch = original[y:b, x:r].copy()
    g = cv2.cvtColor(patch, cv2.COLOR_RGB2GRAY)
    bg = float(np.percentile(g, 65))
    effect = region.style == "Hiệu ứng" or (region.style == "Tự động" and bg < 95)
    light_ink = bg < 105

    # Với nhãn địa danh/bản đồ trên nền màu (bg < 225) hoặc một dòng quá lớn, giữ pad nhỏ để tránh lem họa tiết
    line_boxes = region.lines or [region.box]
    min_line_h = min(
        min(lr - lx, lb - ly) if (lb - ly) > (lr - lx) * 1.35 else (lb - ly)
        for lx, ly, lr, lb in line_boxes
    )
    _, pre_poly, _ = _analyze_bubble(original, region.box, bg)
    flat14 = float((np.abs(g.astype(np.int16) - bg) <= 14).mean())
    open_nonbubble = (pre_poly is None) and (not light_ink) and (flat14 < 0.48)
    is_colored_or_large = (bg < 225) or (min_line_h > image.width * 0.085)
    pad_x = max(12, round(min_line_h * 0.20)) if light_ink else (max(22, round(min_line_h * 0.24)) if open_nonbubble else (4 if is_colored_or_large else max(28, min(240, round(min_line_h * 2.4)))))
    pad_y = max(8, round(min_line_h * 0.12)) if light_ink else (max(12, round(min_line_h * 0.12)) if open_nonbubble else (0 if is_colored_or_large else max(4, min(14, round(min_line_h * 0.14)))))
    wy = max(0, y - pad_y)
    wb = min(image.height, b + pad_y)
    wx = max(0, x - pad_x)
    wr = min(image.width, r + pad_x)
    wpatch = original[wy:wb, wx:wr].copy()
    wg = cv2.cvtColor(wpatch, cv2.COLOR_RGB2GRAY)

    has_closed_bubble = bool(pre_poly is not None)
    safe_zone = np.ones_like(wg, dtype=np.uint8)
    if light_ink:
        core_x0, core_x1 = x - wx, r - wx
        core_y0, core_y1 = y - wy, b - wy
        dark_int = np.uint8(wg < max(bg + 50, 125))
        contours, _ = cv2.findContours(dark_int, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            filled = np.zeros_like(wg, dtype=np.uint8)
            for cnt in contours:
                cx, cy, cw, ch = cv2.boundingRect(cnt)
                if cx < core_x1 and cx + cw > core_x0 and cy < core_y1 and cy + ch > core_y0:
                    cv2.drawContours(filled, [cnt], -1, 1, -1)
            if filled.any():
                safe_zone = cv2.erode(filled, np.ones((5, 5), np.uint8))
                safe_zone[core_y0:core_y1, core_x0:core_x1] = 1
    elif not open_nonbubble and (pad_x > 0 or pad_y > 0):
        core_x0, core_x1 = x - wx, r - wx
        core_y0, core_y1 = y - wy, b - wy
        interior = np.uint8(wg > max(150, bg - 48))
        contours, _ = cv2.findContours(
            interior, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )
        if contours:
            filled = np.zeros_like(wg, dtype=np.uint8)
            for cnt in contours:
                cx, cy, cw, ch = cv2.boundingRect(cnt)
                if (
                    cx < core_x1
                    and cx + cw > core_x0
                    and cy < core_y1
                    and cy + ch > core_y0
                ):
                    cv2.drawContours(filled, [cnt], -1, 1, -1)
            if filled.any():
                side_touch = float(
                    np.concatenate([filled[:, 0], filled[:, -1]]).mean()
                )
                if pre_poly is None and side_touch > 0.35 and not is_colored_or_large:
                    # Vùng sáng tràn viền (chữ nổi đặt trên nền tường/tranh sáng, không có bóng thoại kín)
                    pad_x, pad_y = 4, 3
                    wy = max(0, y - pad_y)
                    wb = min(image.height, b + pad_y)
                    wx = max(0, x - pad_x)
                    wr = min(image.width, r + pad_x)
                    wpatch = original[wy:wb, wx:wr].copy()
                    wg = cv2.cvtColor(wpatch, cv2.COLOR_RGB2GRAY)
                    safe_zone = np.ones_like(wg, dtype=np.uint8)
                    has_closed_bubble = False
                else:
                    has_closed_bubble = True
                    safe_zone = cv2.erode(filled, np.ones((5, 5), np.uint8))
                    safe_zone[core_y0:core_y1, core_x0:core_x1] = 1
    mask = np.zeros_like(wg)
    raw_ink_mask = np.zeros_like(wg, dtype=bool)

    open_bright_art = (not light_ink) and (not has_closed_bubble) and (open_nonbubble or not is_colored_or_large)
    for lx, ly, lr, lb in line_boxes:
        extra_x = min(pad_x, 12) if light_ink else (pad_x if open_nonbubble else (4 if (is_colored_or_large or open_bright_art) else pad_x))
        extra_y = min(pad_y, 8) if light_ink else (pad_y if open_nonbubble else (0 if (is_colored_or_large or open_bright_art) else max(3, min(pad_y, round((lb - ly) * 0.15)))))
        left = max(lx - extra_x - wx, 0)
        top = max(ly - extra_y - wy, 0)
        right = min(lr + extra_x - wx, wr - wx)
        bottom = min(lb + extra_y - wy, wb - wy)
        if right <= left or bottom <= top:
            continue
        part = wg[top:bottom, left:right]
        char_span = min(part.shape[0], part.shape[1]) if part.shape[0] > part.shape[1] * 1.35 else part.shape[0]
        size_scale = 0.45 if open_bright_art else 0.75
        size = max(7, min(55, round(char_span * size_scale))) | 1
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        diff = cv2.morphologyEx(
            part, cv2.MORPH_TOPHAT if light_ink else cv2.MORPH_BLACKHAT, kernel
        )
        bh_thresh = 20 if light_ink else (22 if open_bright_art else (14 if bg < 210 else 22))
        morph_strokes = np.uint8(diff > bh_thresh)
        if open_bright_art:
            # Dùng lọc trung vị cục bộ (giữ nguyên đường cột/khung nền, chỉ tách nét chữ màu & hào quang trắng sát chữ)
            part_rgb = wpatch[top:bottom, left:right]
            k_med = max(17, min(35, round(char_span * 0.38))) | 1
            bg_local = cv2.medianBlur(part_rgb, k_med)
            color_dist = np.max(
                np.abs(part_rgb.astype(np.int16) - bg_local.astype(np.int16)), axis=2
            )
            core_s = np.uint8(diff > bh_thresh) | np.uint8(color_dist > 28)
            raw_ink_mask[top:bottom, left:right] |= core_s > 0
            halo = np.uint8(
                (part_rgb.min(axis=2) > 236)
                & (cv2.dilate(core_s, np.ones((9, 9), np.uint8)) > 0)
            )
            morph_strokes = core_s | halo
        elif not light_ink and bg > 170:
            local_bg = float(np.percentile(part, 80))
            if local_bg > 180:
                morph_strokes |= np.uint8(part < max(local_bg - 75, 110))
        elif light_ink:
            local_bg = float(np.percentile(part, 20))
            if local_bg < 80:
                morph_strokes |= np.uint8(part > min(local_bg + 65, 130))
        sz_part = (
            safe_zone[top:bottom, left:right]
            if safe_zone.shape == wg.shape
            else np.ones_like(part, dtype=np.uint8)
        )
        strokes = morph_strokes & sz_part
        if extra_x > 16 and strokes.shape[1] > 0:
            ink_cols = strokes.any(axis=0)
            core_l = max(0, (lx - wx) - left - 12)
            core_r = min(strokes.shape[1], (lr - wx) - left + 12)
            gap = max(20, round(char_span * 0.7))
            keep_l, miss = core_l, 0
            for c_idx in range(core_l - 1, -1, -1):
                if ink_cols[c_idx]:
                    keep_l, miss = c_idx, 0
                else:
                    miss += 1
                    if miss > gap:
                        break
            keep_r, miss = core_r, 0
            for c_idx in range(core_r, strokes.shape[1]):
                if ink_cols[c_idx]:
                    keep_r, miss = c_idx + 1, 0
                else:
                    miss += 1
                    if miss > gap:
                        break
            if keep_l > 0:
                strokes[:, :keep_l] = 0
            if keep_r < strokes.shape[1]:
                strokes[:, keep_r:] = 0
        rad = 3 if open_bright_art else (5 if light_ink else (max(5, min(11, round(size * 0.25))) | 1))
        mask[top:bottom, left:right] |= cv2.dilate(
            strokes, np.ones((rad, rad), np.uint8)
        )

    styled_fill, styled_stroke = (
        _sample_styled_colors(wpatch, raw_ink_mask) if open_bright_art else (None, None)
    )
    styled_stroke_ratio = 0.18
    if open_bright_art and styled_fill is not None and raw_ink_mask.any():
        dark_frac = float((wg[raw_ink_mask] < 72).mean())
        ink_vec = np.array(styled_fill, dtype=np.float32)
        if dark_frac < 0.12:
            ink_c = ink_vec - ink_vec.mean()
            ink_norm = float(np.linalg.norm(ink_c))
            if ink_norm >= 12.0:
                ink_u = ink_c / ink_norm
                color_mask = np.zeros_like(wg)
                for lx, ly, lr, lb in line_boxes:
                    left = max(lx - pad_x - wx, 0)
                    top = max(ly - pad_y - wy, 0)
                    right = min(lr + pad_x - wx, wr - wx)
                    bottom = min(lb + pad_y - wy, wb - wy)
                    if right <= left or bottom <= top:
                        continue
                    prgb_u8 = wpatch[top:bottom, left:right]
                    prgb = prgb_u8.astype(np.float32)
                    pc = prgb - prgb.mean(axis=2, keepdims=True)
                    proj = np.sum(pc * ink_u, axis=2)
                    sat = prgb.max(axis=2) - prgb.min(axis=2)
                    orth = np.linalg.norm(pc - proj[..., None] * ink_u, axis=2)
                    is_ink = (
                        (proj >= 6.0)
                        & (orth <= 28.0)
                        & (sat >= 10.0)
                        & (np.linalg.norm(prgb - ink_vec, axis=2) <= 135.0)
                    )
                    halo_zone = cv2.dilate(np.uint8(is_ink), np.ones((11, 11), np.uint8)) > 0
                    is_halo = (prgb_u8.max(axis=2) > 226) & (sat < 36.0) & halo_zone
                    closed = cv2.morphologyEx(
                        np.uint8(is_ink | is_halo), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8)
                    )
                    color_mask[top:bottom, left:right] |= cv2.dilate(closed, np.ones((3, 3), np.uint8)) * 255
                if color_mask.any():
                    mask = color_mask
        elif open_nonbubble and bg < 225:
            # Chữ sáng có viền đậm + hào quang màu (vd [9위계...] / [정화] / 소울 링크): bảo toàn sọc nền bằng hạt giống lõi-viền
            outline_mask = np.zeros_like(wg)
            for lx, ly, lr, lb in line_boxes:
                left = max(lx - max(pad_x, 22) - wx, 0)
                top = max(ly - max(pad_y, 14) - wy, 0)
                right = min(lr + max(pad_x, 22) - wx, wr - wx)
                bottom = min(lb + max(pad_y, 14) - wy, wb - wy)
                if right <= left or bottom <= top:
                    continue
                prgb = wpatch[top:bottom, left:right]
                pg = wg[top:bottom, left:right]
                maxc = prgb.max(axis=2)
                sat = maxc.astype(np.int16) - prgb.min(axis=2).astype(np.int16)
                near_dark = cv2.dilate(np.uint8(pg < 95), np.ones((19, 19), np.uint8)) > 0
                near_bright = cv2.dilate(np.uint8(maxc > 170), np.ones((19, 19), np.uint8)) > 0
                white_core = (maxc > 185) & (sat < 55)
                seed = ((maxc > 150) & near_dark) | ((pg < 88) & near_bright) | white_core
                zone = cv2.dilate(np.uint8(seed), np.ones((15, 15), np.uint8)) > 0
                glow = zone & ((maxc > 145) | (pg < 88) | (sat >= 16))
                m_loc = cv2.morphologyEx(
                    np.uint8(seed | glow), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)
                )
                cnts, hier = cv2.findContours(m_loc, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
                if hier is not None:
                    for ci, cnt_i in enumerate(cnts):
                        if hier[0][ci][3] != -1 and cv2.contourArea(cnt_i) <= 1400:
                            cv2.drawContours(m_loc, [cnt_i], -1, 1, -1)
                outline_mask[top:bottom, left:right] |= cv2.dilate(m_loc, np.ones((9, 9), np.uint8)) * 255
            if outline_mask.any() and float((outline_mask == 0).mean()) >= 0.12:
                mask = outline_mask
            styled_fill = (255, 255, 255)
            styled_stroke = tuple(int(v * 0.28) for v in ink_vec)
            styled_stroke_ratio = 0.15

    # Tô thẳng màu nền phẳng bên trong bóng thoại trắng, chỉ dùng inpaint cho phần rìa/họa tiết
    def _clean_patch(src_patch, m_mask):
        out_p = src_patch.copy()
        flat_done = np.zeros_like(m_mask, dtype=np.uint8)
        if has_closed_bubble and not light_ink and bg >= 195 and pad_x > 4:
            bg_mask = (safe_zone > 0) & (cv2.dilate(m_mask, np.ones((5, 5), np.uint8)) == 0)
            if bg_mask.sum() >= 60:
                bg_gray = cv2.cvtColor(src_patch, cv2.COLOR_RGB2GRAY)[bg_mask]
                if float(np.std(bg_gray)) <= 14.0:
                    fill_col = np.median(src_patch[bg_mask], axis=0).astype(np.uint8)
                    fill_region = (safe_zone > 0) & (m_mask > 0)
                    out_p[fill_region] = fill_col
                    flat_done[fill_region] = 1
        rem = cv2.bitwise_and(m_mask, np.uint8((flat_done == 0) * 255))
        if rem.any():
            algo = cv2.INPAINT_TELEA
            inpainted = cv2.inpaint(out_p, rem, 5, algo)
            if flat_done.any():
                out_p[rem > 0] = inpainted[rem > 0]
            else:
                out_p = inpainted
        return out_p

    cleaned = _clean_patch(wpatch, mask)
    # Quét kiểm tra lần 2 quanh vùng đã xóa nếu vẫn sót nét mực nhỏ
    if has_closed_bubble and not light_ink and bg >= 185 and mask.any():
        near_zone = cv2.dilate(mask, np.ones((15, 15), np.uint8)) & safe_zone
        for _ in range(1):
            cg = cv2.cvtColor(cleaned, cv2.COLOR_RGB2GRAY)
            remnant = np.uint8((cg < max(bg - 70, 115)) & (near_zone > 0))
            n_cc, lab_cc, stats_cc, _ = cv2.connectedComponentsWithStats(remnant)
            extra_m = np.zeros_like(mask)
            for cc_i in range(1, n_cc):
                if 12 <= stats_cc[cc_i, cv2.CC_STAT_AREA] <= (r - x) * (b - y) * 0.25:
                    extra_m[lab_cc == cc_i] = 255
            if not extra_m.any():
                break
            mask |= cv2.dilate(extra_m, np.ones((5, 5), np.uint8))
            cleaned = _clean_patch(wpatch, mask)

    image.paste(Image.fromarray(cleaned), (wx, wy))

    # Phân tích hình dáng bóng thoại thật để căn chữ cân bằng vừa khít đường cong
    clean_rgb = np.array(image)
    kind, poly, fit_box = _analyze_bubble(clean_rgb, region.box, bg)
    layout, cx_off, top_off = _fit_balanced_layout(
        region.text, fit_box, effect, kind=kind, poly=poly, return_anchor=True
    )
    if layout is None:
        fit_box = region.box
        layout, cx_off, top_off = _fit_balanced_layout(
            region.text, fit_box, effect, kind="speech", poly=None, return_anchor=True
        )
    fx, fy, fr, fb = fit_box
    if layout is None:
        raise ValueError("Vùng chữ quá hẹp. Vẽ khung lớn hơn để đủ chỗ cho bản dịch.")
    f, lines, step, low, high = layout

    busy_bg = (float(np.std(g)) > 38 and not light_ink and bg < 210) or open_bright_art
    text_fill = styled_fill if styled_fill is not None else ("white" if light_ink else "#19171c")
    stroke_col = styled_stroke if styled_stroke is not None else ("#243b63" if light_ink else "white")
    stroke_w = (
        max(4, round(f.size * styled_stroke_ratio))
        if styled_fill is not None
        else (max(2, f.size // 10) if (effect or busy_bg) else 0)
    )

    draw = ImageDraw.Draw(image)
    for i, s in enumerate(lines):
        draw.text(
            (fx + cx_off, fy + top_off + i * step),
            s,
            font=f,
            anchor="ms",
            fill=text_fill,
            stroke_width=stroke_w,
            stroke_fill=stroke_col,
        )


def assign_automatically(regions, vi):
    """Keep word order and prefer sentence or clause boundaries nearest each balloon's share."""
    if not regions or all(region.text for region in regions):
        return
    words = " ".join(vi).split()
    if len(words) < len(regions):
        raise ValueError("Số vùng nhận diện nhiều hơn số từ dịch.")
    # Đánh dấu các vị trí kết thúc dòng trong `vi` để ưu tiên ngắt đúng ranh giới bóng thoại
    line_breaks = set()
    pos = 0
    for line in vi[:-1]:
        pos += len(line.split())
        if pos > 0:
            line_breaks.add(pos)
    def _region_weight(region):
        han_n = len(HAN.findall(region.chinese))
        if han_n > 0:
            return han_n
        line_list = region.lines or [region.box]
        return max(
            1,
            round(sum((lr - lx) / max(12.0, lb - ly) for lx, ly, lr, lb in line_list)),
        )

    weights = [_region_weight(region) for region in regions]
    start = 0
    cumulative = 0
    for i, (region, weight) in enumerate(zip(regions, weights)):
        cumulative += weight
        if i == len(regions) - 1:
            end = len(words)
        else:
            target = len(words) * cumulative / sum(weights)

            def cost(j):
                word = words[j - 1].rstrip('”’"')
                nxt_char = words[j][0] if j < len(words) and words[j] else ""
                is_sentence_end = word.endswith(("!", "?", "~", "—")) or (
                    word.endswith((".", "…")) and not nxt_char.islower()
                )
                reward = (
                    (
                        8.0
                        if j in line_breaks
                        else 6.0
                        if is_sentence_end
                        else 2.5
                        if word.endswith((",", ";", ":"))
                        else 0
                    )
                    if abs(j - target) <= 6.5
                    else 0
                )
                return abs(j - target) - reward

            end = min(
                range(start + 1, len(words) - (len(regions) - i - 1) + 1), key=cost
            )
        txt = " ".join(words[start:end])
        if (
            region.chinese.strip()
            and len(HAN.findall(region.chinese)) <= 4
            and not region.chinese.rstrip().endswith(("，", ",", "。", "."))
            and txt.endswith((",", "."))
        ):
            txt = txt[:-1].rstrip()
        region.text = txt
        start = end


def next_output(src, number=1):
    suffix = "" if number == 1 else f" ({number})"
    return src.with_name(f"{src.stem} - Việt hóa{suffix}.pdf")


def _is_sfx_only(original_zh, vi_lines):
    zh = HAN.findall(original_zh or "")
    joined = " ".join(vi_lines).strip()
    words = joined.split()
    return len(zh) <= 4 and (
        len(words) <= 4
        or joined.startswith("*")
        or all(len(w.rstrip(".!?,…~*")) <= 6 for w in words)
    )


def _encode_pdf_image(im, compact=True):
    """Nén JPEG chất lượng cao (mặc định) để PDF nhẹ hơn ~5-7 lần, hoặc PNG không mất dữ liệu."""
    buf = io.BytesIO()
    if compact and max(im.width, im.height) <= 65000:
        im.save(buf, "JPEG", quality=90, optimize=True, subsampling=0)
    else:
        im.save(buf, "PNG", compress_level=6)
    return buf.getvalue()


def _flush_stitched(output, pending, max_height=14000, compact=True):
    """Nối liền theo chiều dọc các ảnh cùng chiều rộng để không còn khoảng hở giữa các trang."""
    if not pending:
        return
    chunks = []
    cur = []
    cur_h = 0
    cur_w = None
    for art, pt_per_px in pending:
        if (
            cur
            and (art.width != cur_w or cur_h + art.height > max_height)
        ):
            chunks.append(cur)
            cur = []
            cur_h = 0
        cur.append((art, pt_per_px))
        cur_w = art.width
        cur_h += art.height
    if cur:
        chunks.append(cur)
    for group in chunks:
        if len(group) == 1:
            combined, pt_per_px = group[0]
        else:
            w = group[0][0].width
            total_h = sum(im.height for im, _ in group)
            pt_per_px = group[0][1]
            combined = Image.new("RGB", (w, total_h))
            y = 0
            for im, _ in group:
                combined.paste(im, (0, y))
                y += im.height
                im.close()
        raw_bytes = _encode_pdf_image(combined, compact=compact)
        new = output.new_page(
            width=combined.width * pt_per_px,
            height=combined.height * pt_per_px,
        )
        new.insert_image(new.rect, stream=raw_bytes)
        combined.close()
    pending.clear()


def _concat_images(top_im, bottom_im):
    joined = Image.new("RGB", (top_im.width, top_im.height + bottom_im.height))
    joined.paste(top_im, (0, 0))
    joined.paste(bottom_im, (0, top_im.height))
    top_im.close()
    bottom_im.close()
    return joined


def _render_regions(reader, art, vi, page_idx, review=None, review_all=False, stitch=False):
    regions, uncertain = reader.regions(art, vi)
    if review_all and vi and review:
        regions = review(art, vi, regions, page_idx)
    elif uncertain:
        if vi and not regions:
            if _is_sfx_only(reader.original, vi):
                regions = []
            elif stitch:
                regions = reader.regions_unfiltered(art)
                if regions:
                    assign_automatically(regions, vi)
            else:
                raise ValueError("Không định vị được chữ gốc.")
        else:
            assign_automatically(regions, vi)
    for region in regions:
        paint(art, region)


def convert(
    src,
    dst=None,
    progress=print,
    review=None,
    automatic=False,
    review_all=False,
    stitch=False,
    compact=True,
):
    src = Path(src).resolve()
    autoname = dst is None
    dst = next_output(src) if autoname else Path(dst).resolve()
    preserved = []
    if dst == src or (not autoname and dst.exists()):
        raise FileExistsError("Hãy chọn tên PDF đầu ra mới để giữ bản hiện có.")
    with src.open("rb") as f:
        profile = (
            hashlib.file_digest(f, "sha256").hexdigest() == CHAPTER_HASH
            and not automatic
            and not review_all
        )
    reader = None
    try:
        with pymupdf.open(src) as doc, pymupdf.open() as output:
            if doc.needs_pass:
                raise ValueError("PDF đang khóa bằng mật khẩu.")
            if profile:
                import chuong_mau
            else:
                reader = Reader()
            pending = []
            total = len(doc)

            def fetch_entry(idx):
                if idx > total:
                    return None
                page = doc[idx - 1]
                im = page_image(page)
                try:
                    cut, vi = reader.footer(page, im)
                    art = im.crop((0, 0, im.width, cut))
                    return {
                        "indices": [idx],
                        "art": art,
                        "vi": vi,
                        "orig": reader.original,
                        "non_han": reader.is_non_han,
                        "pt": page.rect.width / art.width,
                        "error": None,
                    }
                except (ValueError, RuntimeError) as exc:
                    return {"indices": [idx], "error": exc}
                finally:
                    im.close()

            if stitch and not profile:
                next_idx = 1
                cur = fetch_entry(next_idx)
                next_idx += 1
                nxt = fetch_entry(next_idx)
                next_idx += 1
                while cur is not None:
                    i = cur["indices"][0]
                    progress(f"Trang {i}/{total}")
                    if cur["error"] is not None:
                        if review_all:
                            raise ValueError(f"Trang {i}: {cur['error']}") from cur["error"]
                        _flush_stitched(output, pending, compact=compact)
                        output.insert_pdf(doc, from_page=i - 1, to_page=i - 1)
                        preserved.append(len(output))
                        progress(
                            f"Trang {i}: giữ nguyên trang và bảng dịch ({cur['error']})"
                        )
                        cur = nxt
                        nxt = fetch_entry(next_idx)
                        next_idx += 1
                        continue
                    merges = 0
                    while (
                        merges < 3
                        and nxt is not None
                        and nxt["error"] is None
                        and reader.has_seam_split(
                            cur["art"],
                            cur["orig"],
                            nxt["art"],
                            nxt["orig"],
                            cur_non_han=cur["non_han"],
                            nxt_non_han=nxt["non_han"],
                        )
                    ):
                        progress(
                            f"Gộp ranh giới trang {cur['indices'][-1]}-{nxt['indices'][0]} để giữ nguyên bóng thoại..."
                        )
                        cur["art"] = _concat_images(cur["art"], nxt["art"])
                        cur["orig"] = cur["orig"] + nxt["orig"]
                        cur["non_han"] = cur["non_han"] or nxt["non_han"]
                        cur["vi"] = cur["vi"] + nxt["vi"]
                        cur["indices"].extend(nxt["indices"])
                        merges += 1
                        nxt = fetch_entry(next_idx)
                        next_idx += 1
                    try:
                        reader.original = cur["orig"]
                        reader.is_non_han = cur["non_han"]
                        _render_regions(
                            reader,
                            cur["art"],
                            cur["vi"],
                            i,
                            review=review,
                            review_all=review_all,
                            stitch=True,
                        )
                        pending.append((cur["art"], cur["pt"]))
                        if sum(x[0].height for x in pending) >= 14000:
                            _flush_stitched(output, pending, compact=compact)
                    except (ValueError, RuntimeError) as exc:
                        cur["art"].close()
                        if review_all:
                            raise ValueError(f"Trang {i}: {exc}") from exc
                        _flush_stitched(output, pending, compact=compact)
                        for p_idx in cur["indices"]:
                            output.insert_pdf(doc, from_page=p_idx - 1, to_page=p_idx - 1)
                            preserved.append(len(output))
                        progress(
                            f"Trang {i}: giữ nguyên trang và bảng dịch ({exc})"
                        )
                    cur = nxt
                    nxt = fetch_entry(next_idx)
                    next_idx += 1
            else:
                for i, page in enumerate(doc, 1):
                    progress(f"Trang {i}/{total}")
                    try:
                        im = page_image(page)
                        if profile:
                            art = chuong_mau.render_page(im, i)
                        else:
                            try:
                                cut, vi = reader.footer(page, im)
                                art = im.crop((0, 0, im.width, cut))
                                _render_regions(
                                    reader,
                                    art,
                                    vi,
                                    i,
                                    review=review,
                                    review_all=review_all,
                                    stitch=False,
                                )
                            except (ValueError, RuntimeError) as exc:
                                if review_all:
                                    raise
                                _flush_stitched(output, pending, compact=compact)
                                output.insert_pdf(doc, from_page=i - 1, to_page=i - 1)
                                preserved.append(len(output))
                                progress(
                                    f"Trang {i}: giữ nguyên trang và bảng dịch ({exc})"
                                )
                                continue
                        raw_bytes = _encode_pdf_image(art, compact=compact)
                        new = output.new_page(
                            width=page.rect.width,
                            height=page.rect.height * art.height / im.height,
                        )
                        new.insert_image(new.rect, stream=raw_bytes)
                    except (ValueError, RuntimeError) as exc:
                        raise ValueError(f"Trang {i}: {exc}") from exc
            _flush_stitched(output, pending, compact=compact)
            if preserved:
                output.set_toc([[1, f"Trang {n} · giữ nguyên bản gốc", n] for n in preserved])
            fd, tmp = tempfile.mkstemp(dir=dst.parent, suffix=".pdf")
            os.close(fd)
            try:
                output.save(tmp, deflate=True)
                with pymupdf.open(tmp) as check:
                    if not stitch and len(check) != len(doc):
                        raise RuntimeError("PDF xuất bị thiếu trang.")
                # Windows rename refuses to overwrite a concurrently created destination.
                if autoname:
                    number = 1
                    while True:
                        dst = next_output(src, number)
                        try:
                            os.rename(tmp, dst)
                            break
                        except FileExistsError:
                            number += 1
                else:
                    os.rename(tmp, dst)
            finally:
                Path(tmp).unlink(missing_ok=True)
    finally:
        if reader:
            reader.close()
    if preserved:
        progress("Các trang giữ nguyên: " + ", ".join(map(str, preserved)))
    return dst
