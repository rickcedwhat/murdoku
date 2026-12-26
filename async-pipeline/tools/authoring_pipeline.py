#!/usr/bin/env python3
"""Local authoring pipeline: uploaded case images → companion puzzle JSON."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import traceback
import uuid
from datetime import datetime, timezone
from threading import Lock
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
PIPE = Path(__file__).resolve().parents[1]
CV = PIPE / "cv"
sys.path.insert(0, str(PIPE))
sys.path.insert(0, str(CV))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import board_geometry  # noqa: E402
import step1_warp  # noqa: E402
import step2_rooms  # noqa: E402
import step2_walls  # noqa: E402
from object_assets import attach_assets  # noqa: E402
from solve.areas import PIRATE_OBJECTS, scan_areas  # noqa: E402
from solve.companion import solve_puzzle  # noqa: E402

RUNS = ROOT / "authoring" / "runs"
LIBRARY = ROOT / "authoring" / "library"

KIND_META = {
    "chair": {"canOccupy": True, "art": "chair"},
    "bed": {"canOccupy": True, "art": "bed"},
    "carpet": {"canOccupy": True, "art": "carpet"},
    "table": {"canOccupy": False, "art": "table"},
    "plant": {"canOccupy": False, "art": "plant"},
    "bush": {"canOccupy": False, "art": "plant"},
    "shrub": {"canOccupy": False, "art": "plant"},
    "desk": {"canOccupy": False, "art": "desk"},
    "shelf": {"canOccupy": False, "art": "bookcase"},
    "bookcase": {"canOccupy": False, "art": "bookcase"},
    "horse": {"canOccupy": True, "art": "custom"},
    "ox": {"canOccupy": False, "art": "custom"},
    "carriage": {"canOccupy": True, "art": "custom"},
    "door": {"canOccupy": True, "art": "bar", "onWall": True},
    "window": {"canOccupy": True, "art": "bar", "onWall": True, "outsideOnly": True},
}

OCCUPYABLE = {"chair", "bed", "carpet", "horse", "carriage"} | {k for k, v in PIRATE_OBJECTS.items() if v}
JOINED = {"table", "carpet"}
THR_OPTIONS = (5.1, 5.5, 6.0, 7.0)
WALL_PAD = 48
ROOM_VIZ_COLORS = [
    (111, 159, 127),
    (196, 154, 90),
    (111, 145, 181),
    (154, 121, 173),
    (192, 122, 108),
    (154, 164, 106),
    (138, 122, 168),
    (95, 154, 144),
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n")


def case_dir(case_id: str) -> Path:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", case_id):
        raise ValueError("invalid case id")
    return RUNS / case_id


def update_status(case_id: str, **fields) -> dict:
    path = case_dir(case_id) / "status.json"
    status = read_json(path, {})
    if status.get("status") == "cancelled" and fields.get("status") not in {"queued", "running", "cancelled"}:
        return status
    if status.get("status") == "cancelled" and "status" not in fields:
        return status
    status.update(fields)
    status["updatedAt"] = now()
    write_json(path, status)
    return status


def is_cancelled(case_id: str) -> bool:
    return read_json(case_dir(case_id) / "status.json", {}).get("status") == "cancelled"


def crop_color_map(page: np.ndarray) -> tuple[np.ndarray, list[int]]:
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    best = None
    search_h = int(height * 0.68)
    for thr in (75, 80, 85, 90, 95):
        dark = (gray[:search_h] < thr).astype(np.uint8) * 255
        dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if w < width * 0.42 or h < height * 0.22 or h > height * 0.62:
                continue
            if y < height * 0.03 or y > height * 0.35:
                continue
            aspect = w / max(h, 1)
            if aspect < 0.55 or aspect > 1.9:
                continue
            edge_penalty = 0.45 if x <= 2 else 1.0
            score = w * h * edge_penalty
            if best is None or score > best[0]:
                best = (score, x, y, w, h)
    if best is None:
        lab = cv2.cvtColor(page, cv2.COLOR_BGR2LAB)
        chroma = np.sqrt((lab[:, :, 1].astype(np.float32) - 128) ** 2 + (lab[:, :, 2].astype(np.float32) - 128) ** 2)
        color = (chroma > 11).astype(np.uint8) * 255
        color = cv2.morphologyEx(color, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
        n, _labels, stats, _ = cv2.connectedComponentsWithStats(color, 8)
        for i in range(1, n):
            x, y, w, h, area = [int(v) for v in stats[i]]
            if area < 0.04 * height * width or w < 80 or h < 80:
                continue
            if y + h / 2 > height * 0.7:
                continue
            if best is None or area > best[0]:
                best = (area, x, y, w, h)
    if best is None:
        cut = max(80, int(height * 0.48))
        return page[:cut].copy(), [0, 0, width, cut]
    _score, x, y, w, h = best
    pad = 12
    x0, y0 = max(0, x - pad), max(0, y - pad)
    x1, y1 = min(width, x + w + pad), min(height, y + h + pad)
    return page[y0:y1, x0:x1].copy(), [x0, y0, x1 - x0, y1 - y0]


def order_corners(points: np.ndarray) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    sums = pts.sum(axis=1)
    diffs = np.diff(pts, axis=1).reshape(-1)
    return np.stack([pts[np.argmin(sums)], pts[np.argmin(diffs)], pts[np.argmax(sums)], pts[np.argmax(diffs)]])


def quad_covers_crop(corners: np.ndarray, shape: tuple[int, ...]) -> bool:
    height, width = shape[:2]
    xs = corners[:, 0]
    ys = corners[:, 1]
    return bool(xs.min() <= width * 0.03 and ys.min() <= height * 0.03 and xs.max() >= width * 0.97 and ys.max() >= height * 0.97)


def _profile_peaks(profile: np.ndarray, min_dist: int, min_val: float) -> list[int]:
    work = profile.copy()
    found: list[int] = []
    for _ in range(40):
        index = int(np.argmax(work))
        if work[index] < min_val:
            break
        found.append(index)
        work[max(0, index - min_dist) : min(len(work), index + min_dist + 1)] = 0
    return sorted(found)


def printed_frame(crop: np.ndarray) -> np.ndarray | None:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    binary = (blur < 105).astype(np.uint8) * 255
    horiz = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, width // 8), 1)))
    vert = cv2.morphologyEx(binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, height // 8))))
    rows = _profile_peaks((horiz > 0).mean(axis=1), max(12, height // 50), 0.30)
    cols = _profile_peaks((vert > 0).mean(axis=0), max(12, width // 50), 0.30)
    rows = [y for y in rows if height * 0.04 < y < height * 0.96] or rows
    cols = [x for x in cols if width * 0.04 < x < width * 0.96] or cols
    if len(rows) < 2 or len(cols) < 2:
        return None
    top, bottom = rows[0], rows[-1]
    left, right = cols[0], cols[-1]
    if bottom - top < height * 0.35 or right - left < width * 0.35:
        return None
    return np.array([[left, top], [right, top], [right, bottom], [left, bottom]], np.float32)


def diagram_quad(crop: np.ndarray) -> np.ndarray | None:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    for thr in (130, 140, 120, 150, 110):
        dark = (gray < thr).astype(np.uint8) * 255
        dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        contour = max(contours, key=cv2.contourArea)
        if cv2.contourArea(contour) < 0.18 * height * width:
            continue
        peri = cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, 0.02 * peri, True)
        if len(approx) == 4:
            return order_corners(approx)
        hull = cv2.convexHull(contour).reshape(-1, 2)
        if len(hull) >= 4:
            return order_corners(hull)
    return None


def rectify_quad(img: np.ndarray, corners: np.ndarray, width: int, height: int) -> np.ndarray:
    dst = np.array([[1, 1], [width - 2, 1], [width - 2, height - 2], [1, height - 2]], np.float32)
    matrix = cv2.getPerspectiveTransform(corners.astype(np.float32), dst)
    return cv2.warpPerspective(img, matrix, (width, height))


def fit_printed_lattice(img: np.ndarray, rows: int, cols: int) -> tuple[np.ndarray, np.ndarray]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    dark = (gray < 118).astype(np.float32)
    row = cv2.GaussianBlur(dark.mean(axis=1).reshape(-1, 1), (1, 9), 0).reshape(-1)
    col = cv2.GaussianBlur(dark.mean(axis=0).reshape(1, -1), (9, 1), 0).reshape(-1)

    def fit(profile: np.ndarray, count: int, size: int) -> np.ndarray:
        peaks = _profile_peaks(profile, max(8, size // (count * 3)), 0.22)
        strong = [index for index in peaks if profile[index] >= 0.28]
        start = strong[0] if strong else 2
        end = strong[-1] if strong else size - 3
        if end - start < size * 0.55:
            start, end = 2, size - 3
        expected = np.linspace(start, end, count)
        radius = max(6, int((end - start) / max(count, 1) * 0.32))
        snapped = []
        for value in expected:
            lo = max(0, int(value - radius))
            hi = min(size - 1, int(value + radius))
            window = profile[lo : hi + 1]
            snapped.append(lo + int(np.argmax(window)) if window.size and float(window.max()) >= 0.16 else int(round(value)))
        for i in range(1, len(snapped)):
            if snapped[i] <= snapped[i - 1] + 4:
                snapped[i] = min(size - 1, snapped[i - 1] + max(4, int((end - start) / max(count, 1))))
        return np.asarray(snapped, float)

    return fit(row, rows + 1, height), fit(col, cols + 1, width)


def snap_lattice(img: np.ndarray, rows: int, cols: int) -> tuple[np.ndarray, np.ndarray]:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    blur = cv2.GaussianBlur(gray, (0, 0), 2.2)
    rel = np.clip(blur - gray, 0, None)
    dark = np.clip(160 - gray, 0, None)
    row = 0.65 * rel.mean(axis=1) + 0.35 * dark.mean(axis=1)
    col = 0.65 * rel.mean(axis=0) + 0.35 * dark.mean(axis=0)
    height, width = gray.shape

    def snap(profile: np.ndarray, count: int, size: int) -> np.ndarray:
        even = np.linspace(2, size - 3, count)
        snapped = []
        radius = max(6, int(size / max(count, 1) * 0.16))
        for value in even:
            lo = max(0, int(value - radius))
            hi = min(size - 1, int(value + radius))
            snapped.append(lo + int(np.argmax(profile[lo : hi + 1])))
        for i in range(1, len(snapped)):
            if snapped[i] <= snapped[i - 1] + 6:
                snapped[i] = min(size - 1, snapped[i - 1] + 6)
        return np.asarray(snapped, float)

    return snap(row, rows + 1, height), snap(col, cols + 1, width)


def align_diagram(crop: np.ndarray, rows: int, cols: int, size: int = 840) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    corners = diagram_quad(crop)
    use_frame = corners is None or quad_covers_crop(corners, crop.shape)
    if use_frame:
        framed = printed_frame(crop)
        if framed is not None:
            corners = framed
    if corners is None:
        return None
    cell = size / max(rows, cols)
    width = max(64, int(round(cols * cell)))
    height = max(64, int(round(rows * cell)))
    warped = rectify_quad(crop, corners, width, height)
    hs, vs = fit_printed_lattice(warped, rows, cols) if use_frame else snap_lattice(warped, rows, cols)
    return warped, hs, vs


def _line_peaks(profile: np.ndarray, min_dist: int, min_val: float) -> list[tuple[int, float]]:
    work = profile.copy()
    found: list[tuple[int, float]] = []
    for _ in range(40):
        index = int(np.argmax(work))
        if work[index] < min_val:
            break
        found.append((index, float(profile[index])))
        work[max(0, index - min_dist) : min(len(work), index + min_dist + 1)] = 0
    return sorted(found)


def map_lattice(crop: np.ndarray, rows: int, cols: int) -> tuple[np.ndarray, np.ndarray]:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    binary = (gray < 110).astype(np.uint8) * 255
    horizontal = cv2.morphologyEx(
        binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(30, width // 18), 1))
    )
    vertical = cv2.morphologyEx(
        binary, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(30, height // 18)))
    )
    row = (horizontal > 0).mean(axis=1)
    col = (vertical > 0).mean(axis=0)
    hpeaks = _line_peaks(row, 10, 0.16)
    vpeaks = _line_peaks(col, 10, 0.20)
    if len(hpeaks) >= 2 and len(vpeaks) >= 2:
        top = hpeaks[0][0]
        strong_bottom = [index for index, value in hpeaks if value > 0.28]
        bottom = max(strong_bottom) if strong_bottom else hpeaks[-1][0]
        left_candidates = [index for index, value in vpeaks if index > 8 and value > 0.28]
        right_candidates = [index for index, value in vpeaks if value > 0.28]
        left = min(left_candidates) if left_candidates else vpeaks[0][0]
        right = max(right_candidates) if right_candidates else vpeaks[-1][0]
        if bottom - top > height * 0.55 and right - left > width * 0.55:
            return np.linspace(top, bottom, rows + 1), np.linspace(left, right, cols + 1)
    return np.linspace(0, height - 1, rows + 1), np.linspace(0, width - 1, cols + 1)


def frame_edges(crop: np.ndarray) -> tuple[int, int, int, int]:
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    dark = gray < 95
    rows = dark.mean(axis=1)
    cols = dark.mean(axis=0)
    height, width = gray.shape

    def first_strong(values: np.ndarray, fallback: int) -> int:
        hits = np.where(values > 0.18)[0]
        return int(hits[0]) if len(hits) else fallback

    def last_strong(values: np.ndarray, fallback: int) -> int:
        hits = np.where(values > 0.18)[0]
        return int(hits[-1]) if len(hits) else fallback

    top = first_strong(rows, 0)
    bottom = last_strong(rows, height - 1)
    left = first_strong(cols, 0)
    right = last_strong(cols, width - 1)
    if bottom - top < height * 0.45 or right - left < width * 0.45:
        return 0, height - 1, 0, width - 1
    return top, bottom, left, right


def label_grid(img: np.ndarray, rows: int, cols: int, hs=None, vs=None) -> np.ndarray:
    vis = img.copy()
    height, width = img.shape[:2]
    if hs is None or vs is None:
        top, bottom, left, right = map_frame_bounds(img)
        hs = np.linspace(top, bottom, rows + 1)
        vs = np.linspace(left, right, cols + 1)
    hs = [float(v) for v in hs]
    vs = [float(v) for v in vs]
    for y in hs:
        cv2.line(vis, (int(vs[0]), int(y)), (int(vs[-1]), int(y)), (0, 170, 0), 1)
    for x in vs:
        cv2.line(vis, (int(x), int(hs[0])), (int(x), int(hs[-1])), (0, 170, 0), 1)
    scale = 0.38 if cols <= 10 else 0.30
    for r in range(rows):
        for c in range(cols):
            x = int(vs[c] + 3)
            y = int(min(height - 2, hs[r] + 14))
            label = f"{r},{c}"
            cv2.putText(vis, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 2, cv2.LINE_AA)
            cv2.putText(vis, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (20, 20, 160), 1, cv2.LINE_AA)
    return vis


def thr_slug(thr: float) -> str:
    return str(thr).replace(".", "_")


def prepare_wall_canvas(case_id: str, rows: int, cols: int, step1: Path, handoff: dict) -> tuple[Path, Path]:
    """Step-2 working base for thr: rectified board + outer parchment margin.

    Prefer a printed-frame align when it locks (better thick/thin on Gold Mine);
    else Step-1 warp. Lattice stays in unpadded board coords. `pad` is margin
    outside the ruled grid only — never baked into hs/vs.
    """
    folder = case_dir(case_id)
    diagram_crop = None
    for name in ("crop.jpg", "s1_5_crop.jpg"):
        diagram_crop = cv2.imread(str(step1 / name))
        if diagram_crop is not None:
            break
    aligned = align_diagram(diagram_crop, rows, cols) if diagram_crop is not None else None
    source = "align_diagram"
    if aligned is not None:
        img, hs0, vs0 = aligned
        hs0 = np.asarray(hs0, float)
        vs0 = np.asarray(vs0, float)
    else:
        source = "step1_warp"
        img = cv2.imread(str(step1 / "warp.jpg"))
        if img is None:
            raise RuntimeError("Step-1 warp is missing.")
        hs0 = np.asarray(handoff.get("h_lines_warped") or [], float)
        vs0 = np.asarray(handoff.get("v_lines_warped") or [], float)
        if len(hs0) != rows + 1 or len(vs0) != cols + 1:
            raise RuntimeError("Step-1 lattice does not match measured grid size.")

    measure_path = folder / "diagram_walls_src.jpg"
    cv2.imwrite(str(measure_path), img)
    preview, _ = step2_walls.pad_image_outside_grid(img, pad=WALL_PAD)
    cv2.imwrite(str(folder / "diagram_walls.jpg"), preview)
    handoff_path = folder / "diagram_walls.json"
    write_json(
        handoff_path,
        {
            "rows": rows,
            "cols": cols,
            "h_lines_warped": [round(float(v), 2) for v in hs0],
            "v_lines_warped": [round(float(v), 2) for v in vs0],
            "pad": WALL_PAD,
            "source": source,
            "note": "pad is outside the grid only; hs/vs are unpadded board coords",
        },
    )
    cv2.imwrite(str(folder / "diagram_aligned.jpg"), img)
    write_json(
        folder / "diagram_aligned.json",
        {
            "rows": rows,
            "cols": cols,
            "h_lines_warped": [round(float(v), 2) for v in hs0],
            "v_lines_warped": [round(float(v), 2) for v in vs0],
            "source": source,
        },
    )
    cv2.imwrite(str(folder / "diagram_labeled.jpg"), label_grid(img, rows, cols, hs0, vs0))
    return measure_path, handoff_path


def render_rooms_overlay(
    img: np.ndarray,
    hs,
    vs,
    rooms: list,
    *,
    title: str = "",
) -> np.ndarray:
    vis = img.copy()
    overlay = np.zeros_like(vis)
    hs = [float(v) for v in hs]
    vs = [float(v) for v in vs]
    for index, room in enumerate(rooms):
        cells = room.get("cells") if isinstance(room, dict) else room
        color = ROOM_VIZ_COLORS[index % len(ROOM_VIZ_COLORS)]
        for key in cells or []:
            if isinstance(key, (list, tuple)):
                r, c = int(key[0]), int(key[1])
            else:
                r, c = (int(p) for p in str(key).split(",")[:2])
            y0, y1 = int(round(hs[r])), int(round(hs[r + 1]))
            x0, x1 = int(round(vs[c])), int(round(vs[c + 1]))
            overlay[y0:y1, x0:x1] = color
    vis = cv2.addWeighted(vis, 0.55, overlay, 0.45, 0)
    # Thick boundaries where adjacent rooms differ.
    room_at = {}
    for index, room in enumerate(rooms):
        cells = room.get("cells") if isinstance(room, dict) else room
        for key in cells or []:
            if isinstance(key, (list, tuple)):
                room_at[(int(key[0]), int(key[1]))] = index
            else:
                r, c = (int(p) for p in str(key).split(",")[:2])
                room_at[(r, c)] = index
    rows = len(hs) - 1
    cols = len(vs) - 1
    for r in range(rows):
        for c in range(cols):
            here = room_at.get((r, c))
            if here is None:
                continue
            if c + 1 < cols and room_at.get((r, c + 1)) != here:
                x = int(round(vs[c + 1]))
                cv2.line(vis, (x, int(round(hs[r]))), (x, int(round(hs[r + 1]))), (20, 20, 20), 3, cv2.LINE_AA)
            if r + 1 < rows and room_at.get((r + 1, c)) != here:
                y = int(round(hs[r + 1]))
                cv2.line(vis, (int(round(vs[c])), y), (int(round(vs[c + 1])), y), (20, 20, 20), 3, cv2.LINE_AA)
    if title:
        cv2.putText(vis, title, (12, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (20, 20, 20), 2, cv2.LINE_AA)
    return vis


def build_thr_options(case_id: str, warp: Path, handoff: Path, walls_dir: Path) -> dict:
    folder = case_dir(case_id)
    walls_dir.mkdir(parents=True, exist_ok=True)
    options = []
    sweep_src = None
    floor_src = None
    chosen_base = None
    # Authoring: flat-all-shade every cell floor to the same darker level, then
    # stroke-width (better thick/thin than lifting shade away on Gold Mine).
    for thr in THR_OPTIONS:
        trial = walls_dir / f"thr_{thr_slug(thr)}"
        payload = step2_walls.run(
            warp,
            handoff,
            thr,
            trial,
            thr_sweep=list(THR_OPTIONS),
            working_base="allshade",
        )
        chosen_base = payload.get("working_base_chosen") or chosen_base
        walls_path = trial / "walls_handoff.json"
        rooms = step2_rooms.run(walls_path, None, trial / "rooms.json")
        image_name = f"thr_option_{thr_slug(thr)}.jpg"
        shutil.copy2(trial / "s2_4_walls.jpg", folder / image_name)
        if sweep_src is None and (trial / "s2_5_thr_sweep.jpg").exists():
            sweep_src = trial / "s2_5_thr_sweep.jpg"
        if floor_src is None and (trial / "s2_1_allshade.jpg").exists():
            floor_src = trial / "s2_1_allshade.jpg"
        options.append(
            {
                "thr": float(thr),
                "image": image_name,
                "rooms": int(rooms.get("n_rooms") or 0),
                "room_sizes": rooms.get("room_sizes") or [],
                "Hb": int((payload.get("counts") or {}).get("Hb") or 0),
                "Vb": int((payload.get("counts") or {}).get("Vb") or 0),
                "working_base": payload.get("working_base_chosen") or "allshade",
            }
        )
    if sweep_src is not None:
        shutil.copy2(sweep_src, folder / "thr_sweep.jpg")
    if floor_src is not None:
        shutil.copy2(floor_src, folder / "diagram_allshade.jpg")
    def rel(path: Path) -> str:
        try:
            return str(path.resolve().relative_to(folder.resolve()))
        except ValueError:
            return path.name

    payload = {
        "options": options,
        "sweep": "thr_sweep.jpg" if sweep_src is not None else None,
        "allshade": "diagram_allshade.jpg" if floor_src is not None else None,
        "working_base": chosen_base or "allshade",
        "warp": rel(warp),
        "handoff": rel(handoff),
    }
    write_json(folder / "thr_options.json", payload)
    return payload


def write_thr_packet(case_id: str) -> None:
    folder = case_dir(case_id)
    options = read_json(folder / "thr_options.json", {})
    lines = [
        f"# Authoring wall cutoff job {case_id}",
        "",
        "The pipeline measured thick vs thin diagram borders at four cutoffs.",
        f"Write the chosen cutoff to `{folder / 'thr_choice.json'}`.",
        "",
        "Stroke widths were measured after flat-all-shade (every cell floor forced to the same shade).",
        "Look at:",
    ]
    for option in options.get("options") or []:
        lines.append(f"- thr={option['thr']}: {folder / option['image']} ({option.get('rooms')} rooms, Hb={option.get('Hb')}, Vb={option.get('Vb')})")
    if options.get("sweep"):
        lines.append(f"- sweep collage: {folder / options['sweep']}")
    if options.get("allshade"):
        lines.append(f"- all-shade board: {folder / options['allshade']}")
    lines += [
        f"- labeled diagram: {folder / 'diagram_labeled.jpg'}",
        f"- board: {folder / 'board.jpg'}",
        "",
        "Pick the cutoff where the thick red/blue walls best match the printed diagram walls.",
        "Prefer the option that keeps real room boundaries without turning thin grid lines into walls.",
        "No cutoff is expected to be perfect — pick the best hint for the next room-lock step.",
        "",
        "Result shape:",
        "",
        "```json",
        '{"thr": 5.5}',
        "```",
        "",
    ]
    (folder / "agent_prompt.md").write_text("\n".join(lines))
    write_json(
        folder / "agent_request.json",
        {
            "caseId": case_id,
            "kind": "thr",
            "resultPath": str(folder / "thr_choice.json"),
            "promptPath": str(folder / "agent_prompt.md"),
            "options": options.get("options") or [],
        },
    )


def write_agent_packet(
    case_id: str,
    review: dict | None = None,
    locked_rooms: list | None = None,
) -> None:
    folder = case_dir(case_id)
    status = read_json(folder / "status.json", {})
    geometry = read_json(folder / "geometry.json", {})
    rooms = locked_rooms or geometry.get("rooms") or []
    prompt = f"""# Authoring job {case_id}

Identify the case from the labeled map, the labeled diagram, and the people page.
Write the result to `{folder / "agent_result.json"}`.

Images:
- map: {folder / "map_labeled.jpg"}
- diagram: {folder / "diagram_labeled.jpg"}
- locked rooms: {folder / "rooms_locked.jpg"} (if present)
- people: {folder / "people.jpg"}
- board: {folder / "board.jpg"}
- clues: {folder / "clues.jpg"} if present

Rules:
- A cell is empty if its center is clear, even if a neighbor object spills in.
- Report multi-cell furniture with cells.
- Decide whether doors or windows exist on this diagram.
- Room boundaries are already locked — reuse the room_labels cells below (rename only if a map label is wrong).
- On pirate maps, report ships separately in "ships" as type, optional printed name and cells.
  A sloop covers 1×2, frigate 2×3 and galleon 3×4, or rotated. Use exact grid rectangles,
  ignoring artwork overhang. Do this even if the diagram merges the hull into Water.
  Keep printed labels such as Sloop A and Sloop B distinct.
  Keep every deck cell in room_labels too (Water or its own ship label). Treat disconnected
  open water as Water. A ship is an area, never furniture. Record objects on deck normally.
  Rafts, hammocks and pools of blood (kind "blood") can be occupied.
  Tree, cannon, barrel, chest, rope, crate, shark and boulder cannot.
  A vanished Ghost Frigate is not a visible ship. Set "ghostFrigate": true for the
  horizontal 3×2 rule, keep its water empty and copy both pages' instructions into caseClues.
  Report each hammock once with both cells. Number unidentified docks marked ??? as Unknown 1,
  Unknown 2 in reading order. Copy the complete unidentified docks instruction into caseClues.
- Copy clue text as printed.
- Mark the victim when the page identifies one.

Current revision: {status.get("revision", 1)}
Geometry: rows={geometry.get("rows")} cols={geometry.get("cols")} thr={geometry.get("thr")}

Locked room_labels to keep:
"""
    for room in rooms:
        name = room.get("name") if isinstance(room, dict) else None
        cells = room.get("cells") if isinstance(room, dict) else room
        prompt += f'- {{"name": "{name or "Room"}", "cells": {json.dumps(list(cells or []))}}}\n'
    if status.get("camera"):
        prompt += "\nUse the printed labels for any provisional room names. "
        prompt += "Check possible markers on the map. H is above r,c and V is left of r,c.\n"
        prompt += json.dumps([{"kind": k, "r": r, "c": c} for k, r, c in geometry.get("bars", [])])
        prompt += """
Use zero-based "row,column" keys and return one JSON object with these fields:
- title, room_labels (name and cells as above, terrain "water" for water areas), objects (kind, cells, occupyable)
- doors_exist, doors (kind H/V, numeric r and c), windows_exist, windows (cell and side N/S/E/W)
- suspects (name, clue, isVictim, portrait path if exported under /people/), caseClues (array of strings).
Use empty lists for absent items. Check for exterior windows independently.
"""
    if review:
        prompt += "\n## Correction from the reviewer\n\n"
        prompt += review.get("note", "") + "\n"
        if review.get("cell"):
            prompt += f"\nSelected cell: {review['cell']}\n"
        prompt += f"\nCurrent puzzle: {folder / 'puzzle.json'}\n"
        prompt += "Apply the correction and write a complete replacement agent_result.json.\n"
    (folder / "agent_prompt.md").write_text(prompt)
    write_json(
        folder / "agent_request.json",
        {
            "caseId": case_id,
            "kind": "identify",
            "revision": status.get("revision", 1),
            "review": review,
            "resultPath": str(folder / "agent_result.json"),
            "promptPath": str(folder / "agent_prompt.md"),
        },
    )


def slug(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return text or "item"


def cell_key(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return f"{int(value[0])},{int(value[1])}"
    raise ValueError(f"bad cell {value}")


def kind_record(kind_id: str) -> dict:
    meta = KIND_META.get(kind_id, {})
    name = kind_id.replace("_", " ").strip() or "Object"
    return {
        "id": kind_id,
        "name": name[:1].upper() + name[1:],
        "canOccupy": bool(meta.get("canOccupy", kind_id in OCCUPYABLE)),
        "onWall": bool(meta.get("onWall", False)),
        "outsideOnly": bool(meta.get("outsideOnly", False)),
        "art": meta.get("art", "custom"),
    }


def door_object(door: dict, rows: int, cols: int, room_of: dict[str, str]) -> dict | None:
    kind = door.get("kind") or door.get("dir")
    r, c = int(door["r"]), int(door["c"])
    if kind == "H":
        candidates = [((r - 1, c), "S"), ((r, c), "N")]
    else:
        candidates = [((r, c - 1), "E"), ((r, c), "W")]
    valid = [
        (xy, side)
        for xy, side in candidates
        if 0 <= xy[0] < rows and 0 <= xy[1] < cols
    ]
    indoor = [item for item in valid if room_of.get(f"{item[0][0]},{item[0][1]}", "").lower() != "outside"]
    pick = (indoor or valid or [None])[0]
    if not pick:
        return None
    (rr, cc), side = pick
    return {"id": f"door-{rr}-{cc}-{side}", "kindId": "door", "cell": f"{rr},{cc}", "side": side}


def bed_direction(cells: list[str]) -> str | None:
    if len(cells) != 2:
        return None
    r0, c0 = [int(v) for v in cells[0].split(",")]
    r1, c1 = [int(v) for v in cells[1].split(",")]
    if r0 == r1 and c1 == c0 + 1:
        return "E"
    if r0 == r1 and c1 == c0 - 1:
        return "W"
    if c0 == c1 and r1 == r0 + 1:
        return "S"
    if c0 == c1 and r1 == r0 - 1:
        return "N"
    return None


def _rules_from_agent(agent: dict) -> dict:
    rules: dict = {}
    if agent.get("ghostFrigate") is True:
        rules["ghostFrigate"] = True
    outlaw = agent.get("outlawCount")
    if outlaw is None:
        for clue in agent.get("caseClues") or []:
            match = re.search(r"(?i)\bthere are\s+(\d+)\s+outlaws?\b", str(clue)) or re.search(r"(?i)\b(\d+)\s+outlaws?\b", str(clue))
            if match:
                outlaw = int(match.group(1))
                break
    if outlaw is not None:
        try:
            rules["outlawCount"] = max(0, int(outlaw))
        except (TypeError, ValueError):
            pass
    return rules


def to_companion(case_id: str, geometry: dict, agent: dict) -> dict:
    rows = int(geometry["rows"])
    cols = int(geometry["cols"])
    rooms_src = geometry.get("rooms") or []
    labels = agent.get("room_labels") or []
    labeled_cells = sum(len(label.get("cells") or []) for label in labels)
    rooms = []
    room_of = {}
    playable = []
    if labels and labeled_cells >= max(1, int(rows * cols * 0.6)):
        used = set()
        for index, label in enumerate(labels):
            name = str(label.get("name") or "").strip() or f"Room {index + 1}"
            cells = []
            for item in label.get("cells") or []:
                key = cell_key(item)
                rr, cc = [int(v) for v in key.split(",")]
                if 0 <= rr < rows and 0 <= cc < cols and key not in used:
                    used.add(key)
                    cells.append(key)
            if not cells:
                continue
            room = {"id": f"{slug(name)}-{index}", "name": name, "cells": cells}
            if label.get("terrain") == "water" or name.lower() == "water":
                room["terrain"] = "water"
            rooms.append(room)
            for key in cells:
                room_of[key] = name
                playable.append(key)
        leftover = [f"{r},{c}" for r in range(rows) for c in range(cols) if f"{r},{c}" not in used]
        if leftover:
            rooms.append({"id": "unlabeled", "name": "Unlabeled", "cells": leftover})
            for key in leftover:
                room_of[key] = "Unlabeled"
                playable.append(key)
    else:
        cell_room = {}
        for room in rooms_src:
            for key in room.get("cells") or []:
                cell_room[key] = room["id"]
        names: dict[int, str] = {}
        for label in labels:
            for key in label.get("cells") or []:
                key = cell_key(key)
                if key in cell_room:
                    names[cell_room[key]] = str(label.get("name") or "").strip() or names.get(cell_room[key], "")
                    break
        for index, room in enumerate(rooms_src):
            name = names.get(room["id"]) or f"Room {index + 1}"
            cells = list(room.get("cells") or [])
            rooms.append({"id": f"{slug(name)}-{index}", "name": name, "cells": cells})
            for key in cells:
                room_of[key] = name
                playable.append(key)
    if not playable:
        playable = [f"{r},{c}" for r in range(rows) for c in range(cols)]
        rooms = [{"id": "main", "name": "Main area", "cells": playable}]
        room_of = {key: "Main area" for key in playable}

    ship_specs = [{**s, "cells": [cell_key(k) for k in s["cells"]]} for s in agent.get("ships") or []]
    rooms, ships = scan_areas(rooms, ship_specs)
    objects = []
    kinds = {}
    doors = agent.get("doors") or []
    if agent.get("doors_exist") is False:
        doors = []
    if doors:
        kinds["door"] = kind_record("door")
    for door in doors:
        item = door_object(door, rows, cols, room_of)
        if item:
            objects.append(item)

    windows = agent.get("windows") or []
    if agent.get("windows_exist") and windows:
        kinds["window"] = kind_record("window")
        for window in windows:
            cell = cell_key(window.get("cell"))
            side = window.get("side") or "N"
            objects.append({"id": f"window-{cell.replace(',', '-')}-{side}", "kindId": "window", "cell": cell, "side": side})

    occupied: dict[str, str] = {}
    for index, obj in enumerate(agent.get("objects") or []):
        kind = str(obj.get("kind") or "object").strip().lower().replace(" ", "_")
        if kind in {"sloop", "frigate", "galleon", "ship"}:
            raise ValueError("Report ships in ships, not as objects.")
        if ships:
            kind = {"palm_tree": "tree", "treasure_chest": "chest", "rock": "boulder"}.get(kind, kind)
        if kind in {"door", "window"}:
            continue
        cells = [cell_key(item) for item in (obj.get("cells") or [obj.get("cell")])]
        cells = [key for key in cells if key in room_of or key in set(playable)]
        if not cells:
            continue
        record = kinds.get(kind) or kind_record(kind)
        if kind in PIRATE_OBJECTS and (ships or PIRATE_OBJECTS[kind]):
            record["canOccupy"] = PIRATE_OBJECTS[kind]
            if kind == "tree":
                record["sprite"] = "/objects/pirate-palm-tree.png"
        elif "occupyable" in obj:
            record["canOccupy"] = bool(obj.get("occupyable"))
        kinds[kind] = record
        if kind in JOINED and len(cells) > 1:
            for key in cells:
                if key in occupied:
                    continue
                occupied[key] = kind
                objects.append({"id": f"{kind}-{key.replace(',', '-')}", "kindId": kind, "cell": key})
            continue
        origin = cells[0]
        if origin in occupied:
            continue
        occupied[origin] = kind
        entry = {"id": f"{kind}-{origin.replace(',', '-')}-{index}", "kindId": kind, "cell": origin}
        if kind == "hammock":
            direction = bed_direction(cells)
            if not direction or cells[1] in occupied:
                raise ValueError("A hammock needs two adjacent cells without other furniture.")
            occupied[cells[1]] = kind
            entry["bedDirection"] = direction
        elif kind == "bed":
            direction = obj.get("bedDirection") or bed_direction(cells)
            if direction:
                entry["bedDirection"] = direction
        objects.append(entry)

    suspects = []
    for index, person in enumerate(agent.get("suspects") or []):
        name = str(person.get("name") or f"Person {index + 1}").strip()
        suspect = {
            "id": slug(name) or f"person-{index + 1}",
            "name": name,
            "clue": str(person.get("clue") or ""),
            "isVictim": bool(person.get("isVictim")),
        }
        portrait = person.get("portrait")
        if isinstance(portrait, str) and re.fullmatch(r"/people/(?:[\w-]+/)*[\w-]+\.(?:jpe?g|png|webp)", portrait, re.I):
            suspect["portrait"] = portrait
        suspects.append(suspect)
    if not suspects:
        suspects = [{"id": "person-1", "name": "Person 1", "clue": "", "isVictim": False}]

    title = str(agent.get("title") or read_json(case_dir(case_id) / "status.json", {}).get("title") or "Untitled case")
    return {
        "version": 2,
        "appearanceVersion": 4,
        "id": case_id,
        "title": title,
        "rows": rows,
        "cols": cols,
        "playable": playable,
        "rooms": rooms,
        "ships": ships,
        "objectKinds": list(kinds.values()) or [kind_record("chair")],
        "objects": objects,
        "walls": [],
        "suspects": suspects,
        "caseClues": [str(item) for item in (agent.get("caseClues") or [])],
        "rules": _rules_from_agent(agent),
        "diagramStyle": "volume2",
    }


def _prep_box(prep: dict, key: str) -> list[int] | None:
    box = prep.get(key)
    if not isinstance(box, dict):
        return None
    try:
        x, y, w, h = int(box["x"]), int(box["y"]), int(box["w"]), int(box["h"])
    except (KeyError, TypeError, ValueError):
        return None
    if w < 40 or h < 40 or x < 0 or y < 0:
        return None
    return [x, y, w, h]


def prepare_cv_for_thr(case_id: str) -> dict:
    folder = case_dir(case_id)
    update_status(case_id, status="running", message="Reading the board and measuring the grid. Large photos can take about a minute.", stage="measure")
    page = cv2.imread(str(folder / "board.jpg"))
    if page is None:
        raise RuntimeError("Could not read the board image.")
    step1 = folder / "step1"
    step1.mkdir(exist_ok=True)
    prep = read_json(folder / "prep.json", {}) or {}
    schematic = _prep_box(prep, "diagram")
    if schematic:
        update_status(case_id, message="Using your diagram crop to measure the grid.", stage="measure")
    handoff = step1_warp.run(
        folder / "board.jpg",
        step1,
        rows=12,
        cols=12,
        warp_size=840,
        schematic_xywh=schematic,
    )
    rows, cols = int(handoff["rows"]), int(handoff["cols"])
    update_status(case_id, message=f"Measured a {rows} × {cols} grid. Building a padded wall canvas.", stage="align")
    walls_dir = folder / "step2"
    walls_dir.mkdir(exist_ok=True)
    warp_path, handoff_path = prepare_wall_canvas(case_id, rows, cols, step1, handoff)
    update_status(case_id, message=f"Measured a {rows} × {cols} grid. Building the wall cutoff options.", stage="walls")
    thr_options = build_thr_options(case_id, warp_path, handoff_path, walls_dir)
    write_json(
        folder / "cv_state.json",
        {
            "rows": rows,
            "cols": cols,
            "warp": thr_options["warp"],
            "handoff": thr_options["handoff"],
            "display_warp": "diagram_aligned.jpg",
            "display_handoff": "diagram_aligned.json",
        },
    )
    write_json(folder / "geometry.json", {"rows": rows, "cols": cols})
    return thr_options


def write_rooms_packet(case_id: str) -> None:
    folder = case_dir(case_id)
    geometry = read_json(folder / "geometry.json", {})
    rooms = read_json(folder / "rooms.json", {})
    thr_options = read_json(folder / "thr_options.json", {})
    thr = geometry.get("thr")
    lines = [
        f"# Authoring room-boundary job {case_id}",
        "",
        "You choose the room polyominoes. Do not prefer CV automatically — compare sources and decide.",
        f"Write the result to `{folder / 'rooms_lock.json'}`.",
        "",
        "## Ground truth (use both)",
        f"1. Color map with names + floor colors: {folder / 'map_labeled.jpg'}",
        "   - Same cell grid as the diagram. Floor color / texture regions are rooms.",
        "   - White name labels (HOUSE, RANCH, …) mark each region.",
        "   - For piracy, preserve named ship rectangles (Sloop A, Sloop B, etc.) as separate areas.",
        "     A sloop spans 1×2, frigate 2×3, galleon 3×4, either orientation. Ignore art overhang.",
        "     Open Water is one area even if disconnected. Do not divide an island by sand and grass alone.",
        f"2. Labeled schematic diagram: {folder / 'diagram_labeled.jpg'}",
        "   - Thick printed ink walls are the true boundaries.",
        "   - Cell coords `r,c` match the map.",
        f"3. Full board page (context): {folder / 'board.jpg'}",
        "",
    ]
    if geometry.get("rooms_source") == "camera":
        lines += [
            f"Review the uncertain edges in {folder / 'rooms_cv_proposal.jpg'} against both numbered grids.",
            "H is above (row,column) and V is left of it. Keep the other boundaries unless clearly incorrect.",
            json.dumps(geometry["uncertain"]),
            f"Candidate rooms are in {folder / 'geometry.json'}. Confirm names using the printed map.",
        ]
    else:
        lines += [
            "## Hints only (never copy blindly — no thr is perfect)",
        ]
        for option in thr_options.get("options") or []:
            mark = " ← chosen cutoff" if float(option.get("thr") or 0) == float(thr or -1) else ""
            lines.append(
                f"- thr={option['thr']}: {folder / option['image']} "
                f"({option.get('rooms')} rooms, Hb={option.get('Hb')}, Vb={option.get('Vb')}){mark}"
            )
        if thr_options.get("sweep"):
            lines.append(f"- thr sweep collage: {folder / thr_options['sweep']}")
        lines += [
            f"- CV flood from chosen thr: {folder / 'rooms_cv_proposal.jpg'}",
            f"- all-shade board: {folder / 'diagram_allshade.jpg'}",
            "",
            f"Chosen thr={thr}. CV flood sizes={rooms.get('room_sizes')}.",
            "",
            "## How to decide",
            "- Start from map color regions + names, then confirm each shared edge against thick ink on the diagram.",
            "- Use thr / CV flood to notice candidate walls, then accept or reject each against map+diagram.",
            "- If map color and diagram ink disagree, trust the printed diagram wall; keep the map name on the ink-closed polyomino.",
        ]
    lines += [
        "- Cover every cell exactly once. Include a name from the map whenever readable.",
        "",
        "Result shape:",
        "",
        "```json",
        '{',
        '  "rooms": [',
        '    {"name": "Outside", "cells": ["0,0", "0,1"]},',
        '    {"name": "House", "cells": ["0,4", "0,5"]}',
        "  ]",
        "}",
        "```",
        "",
    ]
    (folder / "agent_prompt.md").write_text("\n".join(lines))
    write_json(
        folder / "agent_request.json",
        {
            "caseId": case_id,
            "kind": "rooms",
            "resultPath": str(folder / "rooms_lock.json"),
            "promptPath": str(folder / "agent_prompt.md"),
            "cvRooms": rooms.get("n_rooms"),
            "thr": thr,
            "thrOptions": thr_options.get("options") or [],
            "references": {
                "map": "map_labeled.jpg",
                "diagram": "diagram_labeled.jpg",
                "cvRooms": "rooms_cv_proposal.jpg",
            },
        },
    )


def apply_thr_choice(case_id: str) -> dict:
    folder = case_dir(case_id)
    choice = read_json(folder / "thr_choice.json")
    if not choice:
        raise RuntimeError("Wall cutoff choice is missing.")
    thr = float(choice.get("thr"))
    if thr not in THR_OPTIONS:
        raise RuntimeError(f"Wall cutoff must be one of {list(THR_OPTIONS)}.")
    state = read_json(folder / "cv_state.json", {})
    options = read_json(folder / "thr_options.json", {})
    if not state and options:
        state = {"warp": options.get("warp"), "handoff": options.get("handoff")}
    walls_dir = folder / "step2"
    trial = walls_dir / f"thr_{thr_slug(thr)}"
    walls_path = trial / "walls_handoff.json"
    if not walls_path.exists():
        warp = folder / (state.get("warp") or "diagram_walls.jpg")
        handoff = folder / (state.get("handoff") or "diagram_walls.json")
        if not warp.exists() or not handoff.exists():
            raise RuntimeError("Diagram wall canvas is missing for the wall cutoff.")
        build_thr_options(case_id, warp, handoff, walls_dir)
        walls_path = trial / "walls_handoff.json"
    walls = read_json(walls_path)
    if not walls:
        raise RuntimeError("Wall handoff is missing for the chosen cutoff.")
    shutil.copy2(walls_path, walls_dir / "walls_handoff.json")
    rooms = step2_rooms.run(walls_path, None, folder / "rooms.json")
    update_status(case_id, status="running", message="Cropping the map and labeling each cell.", stage="label")
    page = cv2.imread(str(folder / "board.jpg"))
    if page is None:
        raise RuntimeError("Could not read the board image.")
    rows = int(walls.get("rows") or state.get("rows") or 0)
    cols = int(walls.get("cols") or state.get("cols") or 0)
    if not rows or not cols:
        raise RuntimeError("Grid size is missing.")
    prep = read_json(folder / "prep.json", {}) or {}
    map_box = _prep_box(prep, "map")
    if map_box:
        mx, my, mw, mh = map_box
        H, W = page.shape[:2]
        mx2, my2 = min(W, mx + mw), min(H, my + mh)
        mx, my = max(0, mx), max(0, my)
        if mx2 - mx < 40 or my2 - my < 40:
            raise RuntimeError("Map crop is outside the board image.")
        crop = page[my:my2, mx:mx2].copy()
        box = [mx, my, mx2 - mx, my2 - my]
    else:
        crop, box = crop_color_map(page)
    cv2.imwrite(str(folder / "cmap_crop.jpg"), crop)
    map_hs, map_vs = map_lattice(crop, rows, cols)
    cv2.imwrite(str(folder / "map_labeled.jpg"), label_grid(crop, rows, cols, map_hs, map_vs))
    display = read_json(folder / "diagram_aligned.json", {})
    diagram = cv2.imread(str(folder / "diagram_aligned.jpg"))
    if diagram is not None and display:
        cv2.imwrite(
            str(folder / "rooms_cv_proposal.jpg"),
            render_rooms_overlay(
                diagram,
                display.get("h_lines_warped") or walls.get("hs"),
                display.get("v_lines_warped") or walls.get("vs"),
                rooms.get("rooms") or [],
                title=f"CV rooms @ thr={thr:g} (hint only)",
            ),
        )
    geometry = {
        "rows": rows,
        "cols": cols,
        "thr": thr,
        "thr_picked_by": "agent",
        "cmap_box": box,
        "Hb": walls.get("Hb"),
        "Vb": walls.get("Vb"),
        "rooms": rooms.get("rooms") or [],
        "room_sizes": rooms.get("room_sizes") or [],
        "rooms_source": "cv_thr",
    }
    write_json(folder / "geometry.json", geometry)
    write_json(folder / "thr_choice.json", {"thr": thr, "picked_by": "agent"})
    write_rooms_packet(case_id)
    return update_status(
        case_id,
        status="needs_agent",
        message="Wall cutoff chosen. An agent must lock the room boundaries next.",
        puzzleReady=False,
        stage="rooms",
        thr=thr,
    )


def apply_rooms_lock(case_id: str) -> dict:
    folder = case_dir(case_id)
    lock = read_json(folder / "rooms_lock.json")
    if not lock:
        raise RuntimeError("Room boundary lock is missing.")
    return _save_rooms(case_id, lock.get("rooms") or [], "agent_lock")


def _save_rooms(case_id: str, rooms_spec: list, source: str) -> dict:
    folder = case_dir(case_id)
    geometry = store_room_geometry(case_id, rooms_spec, source)
    named_rooms = geometry["rooms"]
    # Show the boundaries while the local agent works on identification.
    provisional = {
        "title": read_json(folder / "status.json", {}).get("title") or "Untitled case",
        "room_labels": [{"name": r["name"], "cells": r["cells"]} for r in named_rooms],
        "objects": [], "doors_exist": False, "windows_exist": False,
        "doors": [], "windows": [], "suspects": [], "caseClues": [],
    }
    write_json(folder / "rooms_lock_applied.json", provisional)
    puzzle = attach_assets(to_companion(case_id, geometry, provisional), folder)
    write_json(folder / "puzzle.json", puzzle)
    write_agent_packet(case_id, locked_rooms=named_rooms)
    return update_status(
        case_id, status="needs_agent", stage="identify", puzzleReady=True,
        message="Room boundaries locked. Waiting for identification of objects and clues.",
        title=puzzle.get("title"),
    )


def store_room_geometry(case_id: str, rooms_spec: list, source: str) -> dict:
    folder = case_dir(case_id)
    geometry = read_json(folder / "geometry.json", {})
    rows = int(geometry.get("rows") or 0)
    cols = int(geometry.get("cols") or 0)
    if not rows or not cols:
        raise RuntimeError("Grid size is missing.")
    Hb, Vb, comps = step2_rooms.walls_from_rooms(rooms_spec, rows, cols)
    walls_dir = folder / "step2"
    walls_dir.mkdir(exist_ok=True)
    prior = read_json(walls_dir / "walls_handoff.json", {})
    walls = {
        **prior,
        "working_base": prior.get("working_base") or source,
        "locked_by": {"walls": "cv", "rooms": "cv"} if source == "camera" else {"walls": "agent_rooms", "rooms": "agent"},
        "thr": geometry.get("thr"),
        "thr_picked_by": None if source == "camera" else geometry.get("thr_picked_by") or "agent",
        "rows": rows,
        "cols": cols,
        "Hb": Hb.astype(int).tolist(),
        "Vb": Vb.astype(int).tolist(),
        "force_outer": True,
        "counts": {"Hb": int(Hb.sum()), "Vb": int(Vb.sum())},
        "rooms_source": source,
    }
    write_json(walls_dir / "walls_handoff.json", walls)
    named_rooms = []
    for index, (room, cells) in enumerate(zip(rooms_spec, comps)):
        name = room.get("name") if isinstance(room, dict) else None
        named_rooms.append(
            {
                "id": index,
                "name": name or f"Room {index + 1}",
                "size": len(cells),
                "cells": [f"{r},{c}" for r, c in cells],
            }
        )
    rooms_payload = {
        "rows": rows,
        "cols": cols,
        "doors": [],
        "Hb": Hb.astype(int).tolist(),
        "Vb": Vb.astype(int).tolist(),
        "rooms": named_rooms,
        "room_sizes": sorted(len(c) for c in comps),
        "n_rooms": len(comps),
        "counts": {"Hb": int(Hb.sum()), "Vb": int(Vb.sum())},
        "locked_by": "cv" if source == "camera" else "agent",
    }
    write_json(folder / "rooms.json", rooms_payload)
    display = read_json(folder / "diagram_aligned.json", {})
    diagram = cv2.imread(str(folder / "diagram_aligned.jpg"))
    if diagram is not None and display:
        cv2.imwrite(
            str(folder / "rooms_locked.jpg"),
            render_rooms_overlay(
                diagram,
                display.get("h_lines_warped"),
                display.get("v_lines_warped"),
                named_rooms,
                title=f"{len(named_rooms)} rooms",
            ),
        )
    geometry = {
        **geometry,
        "Hb": Hb.astype(int).tolist(),
        "Vb": Vb.astype(int).tolist(),
        "rooms": named_rooms,
        "room_sizes": rooms_payload["room_sizes"],
        "rooms_source": source,
    }
    write_json(folder / "geometry.json", geometry)
    return geometry


def puzzle_digest(puzzle: dict) -> str:
    return hashlib.sha256(json.dumps(puzzle, sort_keys=True).encode()).hexdigest()


def run_step5(folder: Path, puzzle: dict) -> dict:
    """Store a spoiler-free result separately from editable and accepted cases."""
    result = solve_puzzle(puzzle)
    result["puzzleHash"] = puzzle_digest(puzzle)
    write_json(folder / "step5_summary.json", result)
    return result


def step5_for(folder: Path, puzzle: dict) -> dict:
    result = read_json(folder / "step5_summary.json", {})
    if result and result.get("puzzleHash") == puzzle_digest(puzzle):
        return result
    return {}


def apply_agent_result(case_id: str) -> dict:
    folder = case_dir(case_id)
    agent = read_json(folder / "agent_result.json")
    if not agent:
        raise RuntimeError("Agent result is missing.")
    geometry = read_json(folder / "geometry.json")
    if not geometry:
        raise RuntimeError("Geometry is missing.")
    if agent.get("doors_exist") and agent.get("doors"):
        doors_path = folder / "doors.json"
        write_json(doors_path, {"doors": agent["doors"]})
        rooms = step2_rooms.run(folder / "step2" / "walls_handoff.json", doors_path, folder / "rooms.json")
        geometry["rooms"] = rooms.get("rooms") or geometry.get("rooms")
        geometry["room_sizes"] = rooms.get("room_sizes") or geometry.get("room_sizes")
        write_json(folder / "geometry.json", geometry)
    return finish_identification(case_id, to_companion(case_id, geometry, agent))


def finish_identification(case_id: str, puzzle: dict) -> dict:
    folder = case_dir(case_id)
    puzzle = attach_assets(puzzle, folder)
    run_step5(folder, puzzle)
    write_json(folder / "puzzle.json", puzzle)
    status = read_json(folder / "status.json", {})
    return update_status(
        case_id,
        status="review",
        message="Preview ready. Click a cell or describe anything that looks wrong.",
        stage="review",
        title=puzzle["title"],
        revision=int(status.get("revision") or 1),
        puzzleReady=True,
    )


def _prepare_scan(case_id: str, scan: board_geometry.Scan) -> None:
    folder = case_dir(case_id)
    geometry = scan.result
    rows, cols = geometry["rows"], geometry["cols"]
    ys = (np.arange(rows+1)*board_geometry.PITCH).tolist()
    xs = (np.arange(cols+1)*board_geometry.PITCH).tolist()
    write_json(folder / "diagram_aligned.json", {
        "source": "camera", "rows": rows, "cols": cols,
        "h_lines_warped": ys, "v_lines_warped": xs,
    })
    cv2.imwrite(str(folder / "diagram_aligned.jpg"), scan.diagram)
    cv2.imwrite(str(folder / "diagram_labeled.jpg"), label_grid(scan.diagram, rows, cols, ys, xs))
    cv2.imwrite(str(folder / "map_labeled.jpg"), label_grid(scan.color, rows, cols, ys, xs))
    cv2.imwrite(str(folder / "cmap_crop.jpg"), scan.color)
    proposal = [{"name": f"Room {i+1}", "cells": cells} for i, cells in enumerate(geometry["rooms"])]
    write_json(folder / "geometry.json", {**geometry, "rooms": proposal, "rooms_source": "camera"})
    if geometry["uncertain"]:
        # Leave uncertain boundaries open for review before locking a partition.
        write_json(folder / "rooms.json", {"rooms": proposal, "n_rooms": len(proposal),
                                          "room_sizes": [len(room["cells"]) for room in proposal]})
        overlay = render_rooms_overlay(scan.diagram, ys, xs, proposal)
        for issue in geometry["uncertain"]:
            direction, r, c = issue["edge"]
            end = (xs[c + (direction == "H")], ys[r + (direction == "V")])
            cv2.line(overlay, (xs[c], ys[r]), end, (18, 138, 245), 5, cv2.LINE_AA)
        cv2.imwrite(str(folder / "rooms_cv_proposal.jpg"), overlay)
        write_rooms_packet(case_id)
        update_status(case_id, status="needs_agent", stage="rooms",
                      message="Checking uncertain boundaries against the map.")
    else:
        _save_rooms(case_id, proposal, "camera")


def process_case(case_id: str, scan: board_geometry.Scan | None = None) -> None:
    try:
        if is_cancelled(case_id):
            return
        folder = case_dir(case_id)
        if read_json(folder / "status.json", {}).get("camera"):
            from authoring_agent import try_harness

            if scan is None:
                scan = board_geometry.scan_bytes((folder / "board.jpg").read_bytes())
            if not isinstance(scan, board_geometry.Scan):
                raise ValueError(scan["issue"])
            _prepare_scan(case_id, scan)
            # The server watcher owns consumption of the resulting file.
            if not is_cancelled(case_id):
                try_harness(case_id)
            return
        prepare_cv_for_thr(case_id)
        if is_cancelled(case_id):
            return
        write_thr_packet(case_id)
        update_status(
            case_id,
            status="needs_agent",
            message="Pick the wall cutoff that best matches the printed diagram. The four options are on the desk.",
            puzzleReady=False,
            stage="thr",
        )
        from authoring_agent import try_harness

        if is_cancelled(case_id):
            return
        try_harness(case_id)
        if (case_dir(case_id) / "thr_choice.json").exists() and not is_cancelled(case_id):
            apply_thr_choice(case_id)
            if is_cancelled(case_id):
                return
            try_harness(case_id)
            if (case_dir(case_id) / "rooms_lock.json").exists() and not is_cancelled(case_id):
                apply_rooms_lock(case_id)
                if is_cancelled(case_id):
                    return
                try_harness(case_id)
                if (case_dir(case_id) / "agent_result.json").exists() and not is_cancelled(case_id):
                    apply_agent_result(case_id)
    except Exception as exc:
        if not is_cancelled(case_id):
            update_status(case_id, status="error", message=str(exc), error=traceback.format_exc(), stage="error")


def cancel_case(case_id: str) -> dict:
    status = read_json(case_dir(case_id) / "status.json")
    if not status:
        raise FileNotFoundError(case_id)
    if status.get("status") == "accepted":
        raise RuntimeError("This case is already in the library.")
    return update_status(case_id, status="cancelled", message="This run was cancelled.", stage="cancelled")


def remove_case(case_id: str) -> None:
    folder = case_dir(case_id)
    if not folder.exists():
        raise FileNotFoundError(case_id)
    shutil.rmtree(folder)


def retry_case(case_id: str) -> str:
    status = read_json(case_dir(case_id) / "status.json")
    if not status:
        raise FileNotFoundError(case_id)
    current = status.get("status")
    stage = status.get("stage")
    if current in {"error", "cancelled"}:
        update_status(case_id, status="queued", message="Starting the pipeline again.", stage="upload", error=None)
        return "restart"
    if current in {"needs_agent", "fixing"} and stage == "thr":
        write_thr_packet(case_id)
        update_status(case_id, message="Trying the wall cutoff pick again.", stage="thr")
        return "thr"
    if current in {"needs_agent", "fixing"} and stage == "rooms":
        write_rooms_packet(case_id)
        update_status(case_id, message="Trying the room-boundary lock again.", stage="rooms")
        return "rooms"
    if current in {"needs_agent", "fixing"}:
        write_agent_packet(case_id, read_json(case_dir(case_id) / "review.json"))
        update_status(case_id, message="Trying identification again.", stage="identify")
        return "identify"
    if current in {"queued", "running"}:
        return "busy"
    raise RuntimeError("This run does not need a retry.")


def recover_interrupted() -> None:
    if not RUNS.exists():
        return
    for folder in RUNS.iterdir():
        status = read_json(folder / "status.json", {})
        current = status.get("status")
        # A crash can leave the flag set even after a preview was saved.
        if status.get("agentRunning"):
            if current in {"needs_agent", "fixing"}:
                update_status(folder.name, agentRunning=False, status="needs_agent",
                              manual=bool(status.get("camera")), harness="none",
                              message="The agent stopped. Your pages are still available.")
                continue
            write_json(folder / "status.json", {**status, "agentRunning": False})
        if current in {"queued", "running"}:
            update_status(
                folder.name,
                status="error",
                message="Measuring stopped before it finished. Retry this run.",
                stage="error",
            )
        elif current == "fixing":
            update_status(
                folder.name,
                status="needs_agent",
                message="Correction is waiting for identification.",
                stage="identify",
            )


def save_prep(case_id: str, prep: dict, board: bytes | None = None) -> dict:
    folder = case_dir(case_id)
    if not (folder / "status.json").exists():
        raise FileNotFoundError(case_id)
    diagram = _prep_box(prep, "diagram")
    if not diagram:
        raise RuntimeError("Diagram crop is required.")
    cleaned = {"diagram": {"x": diagram[0], "y": diagram[1], "w": diagram[2], "h": diagram[3]}}
    mapped = _prep_box(prep, "map")
    if mapped:
        cleaned["map"] = {"x": mapped[0], "y": mapped[1], "w": mapped[2], "h": mapped[3]}
    if board and len(board) >= 32:
        (folder / "board.jpg").write_bytes(board)
    write_json(folder / "prep.json", cleaned)
    status = update_status(case_id, prepReady=True, hasMapCrop=bool(mapped))
    return {**status, "prep": cleaned}


def create_case(
    board: bytes,
    people: bytes,
    clues: bytes | None,
    title: str,
    board_name: str,
    people_name: str,
    prep: dict | None = None,
    camera: bool = False,
    manual: bool = False,
    agent: str | None = None,
) -> str:
    case_id = uuid.uuid4().hex[:12]
    folder = case_dir(case_id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "board.jpg").write_bytes(board)
    (folder / "people.jpg").write_bytes(people)
    if clues:
        (folder / "clues.jpg").write_bytes(clues)
    prep_ready = False
    if prep:
        diagram = _prep_box(prep, "diagram")
        if not diagram:
            raise RuntimeError("Diagram crop is required.")
        cleaned = {"diagram": {"x": diagram[0], "y": diagram[1], "w": diagram[2], "h": diagram[3]}}
        mapped = _prep_box(prep, "map")
        if mapped:
            cleaned["map"] = {"x": mapped[0], "y": mapped[1], "w": mapped[2], "h": mapped[3]}
        write_json(folder / "prep.json", cleaned)
        prep_ready = True
    write_json(
        folder / "status.json",
        {
            "id": case_id,
            "title": title.strip() or "Untitled case",
            "status": "queued",
            "message": "Images saved. Starting the pipeline.",
            "stage": "upload",
            "revision": 1,
            "reviews": [],
            "puzzleReady": False,
            "accepted": False,
            "camera": camera,
            "manual": manual,
            "agent": agent,
            "prepReady": prep_ready or camera,
            "boardName": board_name,
            "peopleName": people_name,
            "createdAt": now(),
            "updatedAt": now(),
        },
    )
    return case_id


def manual_mode(status: dict) -> bool:
    # Includes camera runs left waiting by an older server with no CLI.
    return bool(status.get("camera") and (status.get("manual") or status.get("harness") == "none"))


# The threaded API must allow only one transition out of a completed preview.
_preview_lock = Lock()


def queue_review(case_id: str, note: str, cell: str | None) -> dict:
    with _preview_lock:
        folder = case_dir(case_id)
        status = read_json(folder / "status.json", {})
        if status.get("status") != "review":
            raise ValueError("Wait for the preview before requesting a correction.")
        review = {"note": note.strip(), "cell": cell, "at": now(), "revision": int(status.get("revision") or 1)}
        reviews = list(status.get("reviews") or [])
        reviews.append(review)
        write_json(folder / "review.json", review)
        result_path = folder / "agent_result.json"
        if result_path.exists():
            shutil.copy2(result_path, folder / f"agent_result_r{review['revision']}.json")
            result_path.unlink()
        write_agent_packet(case_id, review)
        return update_status(
            case_id,
            status="needs_agent",
            message="Correction sent. Waiting for the local agent to fix the case.",
            stage="identify",
            reviews=reviews,
            revision=int(status.get("revision") or 1) + 1,
        )


def accept_case(case_id: str) -> dict:
    with _preview_lock:
        folder = case_dir(case_id)
        status = read_json(folder / "status.json", {})
        if status.get("status") != "review":
            raise ValueError("Wait for a completed preview before adding this case.")
        puzzle = read_json(folder / "puzzle.json")
        if not puzzle:
            raise RuntimeError("This case has no preview yet.")
        LIBRARY.mkdir(parents=True, exist_ok=True)
        write_json(LIBRARY / f"{case_id}.json", attach_assets(puzzle, folder))
        return update_status(case_id, status="accepted", accepted=True, message="Case added to the library.", stage="accepted")


def list_cases() -> list[dict]:
    if not RUNS.exists():
        return []
    items = []
    for folder in sorted(RUNS.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True):
        status = read_json(folder / "status.json")
        if status:
            items.append(status)
    return items


def library_cases() -> list[dict]:
    if not LIBRARY.exists():
        return []
    items = []
    for path in sorted(LIBRARY.glob("*.json")):
        puzzle = read_json(path)
        if not puzzle:
            continue
        updated = attach_assets(puzzle)
        write_json(path, updated)
        result = step5_for(RUNS / path.stem, updated)
        if result.get("status") == "unique":
            updated = {**updated, "answerHash": result["answerHash"]}
        items.append(updated)
    return items


def image_size(path: Path) -> tuple[int, int] | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] != b"\xff\xd8":
        return None
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            break
        marker = data[index + 1]
        if marker in {0xC0, 0xC1, 0xC2}:
            height = int.from_bytes(data[index + 5:index + 7], "big")
            width = int.from_bytes(data[index + 7:index + 9], "big")
            return width, height
        if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = int.from_bytes(data[index + 2:index + 4], "big")
        if length < 2:
            break
        index += 2 + length
    return None


def diagram_layout(folder: Path) -> dict | None:
    image_name = "diagram_labeled.jpg" if (folder / "diagram_labeled.jpg").exists() else "diagram_aligned.jpg"
    image_path = folder / image_name
    if not image_path.exists():
        return None
    aligned = read_json(folder / "diagram_aligned.json", {}) or {}
    size = image_size(image_path)
    return {
        "image": image_name,
        "width": size[0] if size else None,
        "height": size[1] if size else None,
        "rows": aligned.get("rows"),
        "cols": aligned.get("cols"),
        "h": aligned.get("h_lines_warped"),
        "v": aligned.get("v_lines_warped"),
    }


def public_case(case_id: str) -> dict:
    folder = case_dir(case_id)
    status = read_json(folder / "status.json")
    if not status:
        raise FileNotFoundError(case_id)
    puzzle = read_json(folder / "puzzle.json")
    if puzzle:
        puzzle = attach_assets(puzzle, folder)
    geometry = read_json(folder / "geometry.json", {})
    return {
        **status,
        "manual": manual_mode(status),
        "puzzle": puzzle,
        "solveStatus": step5_for(folder, puzzle).get("status") if puzzle else None,
        "geometry": {"rows": geometry.get("rows"), "cols": geometry.get("cols"),
                     "room_sizes": geometry.get("room_sizes"),
                     "rooms": [room["cells"] for room in geometry.get("rooms", [])] if status.get("camera") else []},
        "artifacts": {
            "diagram": (folder / "diagram_labeled.jpg").exists(),
            "map": (folder / "map_labeled.jpg").exists(),
            "puzzle": bool(puzzle),
            "thr": (folder / "thr_options.json").exists(),
            "rooms": (folder / "rooms_locked.jpg").exists() or (folder / "rooms_cv_proposal.jpg").exists(),
        },
        "diagramLayout": diagram_layout(folder),
        "thrOptions": read_json(folder / "thr_options.json"),
        "thrChoice": read_json(folder / "thr_choice.json"),
        "roomsLock": read_json(folder / "rooms_lock.json"),
        "prep": read_json(folder / "prep.json"),
        "images": {
            "board": f"/cases/{case_id}/image/board.jpg",
            "people": f"/cases/{case_id}/image/people.jpg",
            "map": f"/cases/{case_id}/image/map_labeled.jpg",
            "diagram": f"/cases/{case_id}/image/diagram_labeled.jpg",
            "roomsCv": f"/cases/{case_id}/image/rooms_cv_proposal.jpg",
            "roomsLocked": f"/cases/{case_id}/image/rooms_locked.jpg",
            "wallsCanvas": f"/cases/{case_id}/image/diagram_walls.jpg",
        },
    }
