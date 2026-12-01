"""Ghép các lát cắt webtoon dọc và cắt lại tại đường rãnh giữa các khung tranh."""

from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image


def _find_runs(mask: np.ndarray, min_gap: int) -> list[int]:
    gutters: list[int] = []
    in_run = False
    start = 0
    for y, is_quiet in enumerate(mask):
        if is_quiet and not in_run:
            start = y
            in_run = True
        elif not is_quiet and in_run:
            if y - start >= min_gap:
                gutters.append((start + y) // 2)
            in_run = False
    if in_run and len(mask) - start >= min_gap:
        gutters.append((start + len(mask)) // 2)
    return gutters


def _find_gutters(strip: np.ndarray, min_gap: int = 20) -> list[int]:
    """Tìm tọa độ y ở giữa các khoảng trống đồng màu hoàn toàn (tránh cắt ngang bóng thoại)."""
    gray = strip.mean(axis=2)
    # Kiểm tra độ chênh lệch min-max trên toàn hàng để không cắt nhầm khoảng trắng giữa 2 dòng trong bóng thoại
    row_ptp = gray.max(axis=1) - gray.min(axis=1)
    quiet = row_ptp < 18.0

    for gap in (min_gap, max(8, min_gap // 2)):
        gutters = _find_runs(quiet, gap)
        if gutters:
            return gutters
    return []


def _row_metrics(strip: np.ndarray, chunk_rows: int = 4096) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Tính thông số từng hàng theo từng khối nhỏ để tiết kiệm RAM trên chương rất dài."""
    total_h = strip.shape[0]
    row_ptp = np.empty(total_h, dtype=np.float32)
    row_energy = np.empty(total_h, dtype=np.float32)
    bright_frac = np.empty(total_h, dtype=np.float32)
    for y0 in range(0, total_h, chunk_rows):
        y1 = min(total_h, y0 + chunk_rows)
        chunk = strip[y0:y1].mean(axis=2, dtype=np.float32)
        row_ptp[y0:y1] = chunk.max(axis=1) - chunk.min(axis=1)
        row_energy[y0:y1] = chunk.std(axis=1)
        bright_frac[y0:y1] = (chunk > 240.0).mean(axis=1)
    return row_ptp, row_energy, bright_frac


def detect_natural_comic_scenes(
    image_paths: list[str],
    target_scenes: int = -1,
    output_dir: str | Path = "./scenes",
    max_panel_h: int = 2600,
) -> list[str]:
    """Ghép danh sách lát cắt thành dải dọc rồi tách tại rãnh trống gần `max_panel_h`."""
    if not image_paths:
        return []

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    dims: list[tuple[int, int]] = []
    for p in image_paths:
        with Image.open(p) as im:
            dims.append(im.size)

    target_w = max(w for w, _ in dims)
    scaled_heights = [
        h if w == target_w else max(1, round(h * target_w / w))
        for w, h in dims
    ]
    total_h = sum(scaled_heights)
    strip = np.empty((total_h, target_w, 3), dtype=np.uint8)

    y_cursor = 0
    for p, (w, _), new_h in zip(image_paths, dims, scaled_heights):
        with Image.open(p) as raw_im:
            im = raw_im.convert("RGB")
            if w != target_w:
                im = im.resize((target_w, new_h), Image.Resampling.LANCZOS)
            strip[y_cursor : y_cursor + new_h] = np.asarray(im)
        y_cursor += new_h

    row_ptp, row_energy, bright_frac = _row_metrics(strip)
    gutters = _find_runs(row_ptp < 18.0, 20) or _find_runs(row_ptp < 18.0, 10)
    soft_gutters = _find_runs((row_ptp < 32.0) & (row_energy < 5.5), 10)
    smooth_energy = np.convolve(row_energy, np.ones(15) / 15.0, mode="same")

    min_panel_h = max(400, max_panel_h // 3)
    lookahead_h = int(max_panel_h * 1.55)
    cuts = [0]
    cur = 0
    while cur + max_panel_h < total_h:
        limit = cur + max_panel_h
        candidates = [g for g in gutters if cur + min_panel_h <= g <= limit]
        if candidates:
            nxt = candidates[-1]
        else:
            # Mở rộng tầm tìm rãnh trống thật để không cắt ngang qua bóng thoại nằm sát ngưỡng
            ahead = [g for g in gutters if limit < g <= cur + lookahead_h]
            if ahead:
                nxt = ahead[0]
            else:
                soft = [g for g in soft_gutters if cur + min_panel_h <= g <= cur + lookahead_h]
                if soft:
                    in_lim = [g for g in soft if g <= limit]
                    nxt = in_lim[-1] if in_lim else soft[0]
                else:
                    lo = min(total_h - 1, cur + int(max_panel_h * 0.6))
                    hi = min(total_h, limit)
                    if hi > lo:
                        # Phạt nặng các hàng có nền trắng kẹp viền đen (dấu hiệu cắt ngang bóng thoại)
                        penalty = np.where(
                            (row_ptp[lo:hi] > 90) & (bright_frac[lo:hi] > 0.15),
                            500.0,
                            0.0,
                        )
                        nxt = lo + int(np.argmin(smooth_energy[lo:hi] + penalty))
                    else:
                        nxt = limit
        if nxt <= cur:
            nxt = min(total_h, limit)
        cuts.append(nxt)
        cur = nxt

    if cuts[-1] < total_h:
        cuts.append(total_h)

    # Nếu mục tiêu số cảnh được chỉ định rõ và ít hơn số đoạn, gộp bớt ranh giới
    if target_scenes and target_scenes > 0 and len(cuts) - 1 > target_scenes:
        step = max(1, (len(cuts) - 1) // target_scenes)
        merged = [cuts[0]]
        for idx in range(step, len(cuts) - 1, step):
            merged.append(cuts[idx])
        merged.append(total_h)
        cuts = merged

    input_resolved = {Path(p).resolve() for p in image_paths}
    for old_file in out_dir.glob("scene_*.png"):
        if old_file.resolve() not in input_resolved:
            old_file.unlink(missing_ok=True)

    scene_paths: list[str] = []
    for idx, (y0, y1) in enumerate(zip(cuts[:-1], cuts[1:]), 1):
        if y1 - y0 < 20:
            continue
        out_path = out_dir / f"scene_{idx:03d}.png"
        Image.fromarray(strip[y0:y1]).save(out_path)
        scene_paths.append(str(out_path))

    return scene_paths
