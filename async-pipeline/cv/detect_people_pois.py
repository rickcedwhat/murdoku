#!/usr/bin/env python3
"""Theme-agnostic people POI detector for Murdoku people pages.

Anchors on OCR'd nameplates (any frame: parchment scraps, wood planks,
banners, shields) and crops the bust region sitting above each name.

Does not rely on frame color/texture — only name text + spatial layout.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np


def _norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _fuzzy_score(ocr: str, name: str) -> float:
    """0..1 similarity; tolerant of OCR substitutions on stylized fonts."""
    a, b = _norm(ocr), _norm(name)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.92
    # common OCR swaps on western / blackletter faces
    swaps = str.maketrans({"0": "o", "1": "i", "5": "s", "8": "b", "9": "g", "4": "a"})
    a2, b2 = a.translate(swaps), b.translate(swaps)
    dist = _edit_distance(a2, b2)
    maxlen = max(len(a2), len(b2))
    return max(0.0, 1.0 - dist / maxlen)


def run_ocr(img: np.ndarray, reader, upscale: float = 0.0):
    H, W = img.shape[:2]
    if upscale <= 0:
        upscale = 2.0 if max(H, W) < 1600 else 1.0
    if upscale != 1.0:
        up = cv2.resize(
            img,
            (int(W * upscale), int(H * upscale)),
            interpolation=cv2.INTER_CUBIC,
        )
    else:
        up = img
    results = reader.readtext(up)
    items = []
    for box, text, conf in results:
        xs = [p[0] / upscale for p in box]
        ys = [p[1] / upscale for p in box]
        x0, x1 = float(min(xs)), float(max(xs))
        y0, y1 = float(min(ys)), float(max(ys))
        items.append(
            {
                "text": text,
                "conf": float(conf),
                "xyxy": [x0, y0, x1, y1],
                "cx": (x0 + x1) / 2,
                "cy": (y0 + y1) / 2,
                "w": x1 - x0,
                "h": y1 - y0,
            }
        )
    return items


def match_names(items, names, min_score=0.55, min_conf=0.12):
    """Greedy best OCR hit per expected name (unique).

    Prefers tall single-token hits (nameplates) over the same name
    appearing inside clue sentences (e.g. \"west of Vinny\").
    """
    candidates = []
    for it in items:
        if it["conf"] < min_conf:
            continue
        raw = it["text"].strip()
        # Clue lines are multi-word; nameplates are a single token.
        if " " in raw:
            continue
        tnorm = _norm(raw)
        if len(tnorm) < 3 or len(tnorm) > 14:
            continue
        for name in names:
            score = _fuzzy_score(raw, name)
            if score >= min_score:
                # Prefer: fuzzy score, glyph height (nameplate font), conf,
                # then tighter length match to the expected name.
                length_pen = -abs(len(tnorm) - len(_norm(name)))
                candidates.append(
                    (score, float(it["h"]), it["conf"], length_pen, name, it)
                )

    candidates.sort(reverse=True)
    used_names = set()
    used_boxes = set()
    matches = {}
    for score, _h, _conf, _lp, name, it in candidates:
        if name in used_names:
            continue
        key = tuple(round(v, 1) for v in it["xyxy"])
        if key in used_boxes:
            continue
        # Reject hits that sit in another already-matched name's clue band
        # (same column, just below their nameplate).
        conflict = False
        for prev in matches.values():
            if abs(it["cx"] - prev["cx"]) < max(60.0, prev["w"] * 0.8) and prev[
                "cy"
            ] < it["cy"] < prev["cy"] + max(140.0, prev["h"] * 3.5):
                conflict = True
                break
        if conflict:
            continue
        used_names.add(name)
        used_boxes.add(key)
        matches[name] = {**it, "match_score": score, "name": name}
    return matches


def _cluster_1d(vals, tol):
    if not vals:
        return []
    vals = sorted(vals)
    clusters = [[vals[0]]]
    for v in vals[1:]:
        if abs(v - np.mean(clusters[-1])) <= tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [float(np.median(c)) for c in clusters]


def estimate_grid(matches, img_w, img_h):
    """Infer column/row centers from matched nameplates."""
    pts = [(m["cx"], m["cy"]) for m in matches.values()]
    if not pts:
        return [], []
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    # gap heuristic from span
    x_tol = max(40.0, (max(xs) - min(xs)) * 0.18) if len(xs) > 1 else 80.0
    y_tol = max(50.0, (max(ys) - min(ys)) * 0.18) if len(ys) > 1 else 100.0
    cxs = _cluster_1d(xs, x_tol)
    cys = _cluster_1d(ys, y_tol)
    return cxs, cys


def interpolate_missing(names, matches, cxs, cys):
    """Assign unmatched names to empty (col,row) slots in row-major order."""
    if not cxs or not cys:
        return {}
    occupied = set()
    for m in matches.values():
        ci = int(np.argmin([abs(m["cx"] - x) for x in cxs]))
        ri = int(np.argmin([abs(m["cy"] - y) for y in cys]))
        occupied.add((ci, ri))
        m["col"] = ci
        m["row"] = ri

    n_cols, n_rows = len(cxs), len(cys)
    slots = [(r, c) for r in range(n_rows) for c in range(n_cols)]
    free = [(r, c) for r, c in slots if (c, r) not in occupied]
    missing = [n for n in names if n not in matches]
    out = {}
    for name, (r, c) in zip(missing, free):
        out[name] = {
            "name": name,
            "cx": cxs[c],
            "cy": cys[r],
            "w": 80.0,
            "h": 30.0,
            "xyxy": [cxs[c] - 40, cys[r] - 15, cxs[c] + 40, cys[r] + 15],
            "conf": 0.0,
            "match_score": 0.0,
            "interp": True,
            "col": c,
            "row": r,
        }
    return out


def bust_box_from_name(m, img_w, img_h, side_main, side_right, right_col_idx, n_cols, margin=8):
    """Place a square bust crop above the nameplate, theme-agnostic."""
    cx, cy = float(m["cx"]), float(m["cy"])
    col = int(m.get("col", n_cols - 1 if cx > img_w * 0.72 else 0))
    # Rightmost column often foreshortened into the gutter — use tighter side.
    # Page curve shifts the face slightly right of the name center in photos.
    rightmost = n_cols >= 3 and col >= n_cols - 1
    side = side_right if rightmost else side_main

    # Bust sits above the name; empirical offset ~0.55–0.70 of side from name center.
    bust_cy = cy - side * 0.62
    x_frac = 0.35 if rightmost else 0.50
    bx = int(round(cx - side * x_frac))
    by = int(round(bust_cy - side / 2))

    # Keep inside page; if right column hugs the gutter / facing page, shift left.
    max_x = img_w - margin
    if bx + side > max_x:
        bx = max_x - side
    if bx < margin:
        bx = margin
    if by < margin:
        by = margin
    if by + side > img_h - margin:
        by = max(margin, img_h - margin - side)

    return [int(bx), int(by), int(side), int(side)]


def estimate_sides(matches, cxs, img_w):
    """Derive main/right bust sizes from column gaps and name widths."""
    if len(cxs) >= 2:
        gaps = [cxs[i + 1] - cxs[i] for i in range(len(cxs) - 1)]
        gap = float(np.median(gaps))
        side_main = int(np.clip(gap * 0.92, 120, 320))
    else:
        side_main = int(np.clip(img_w * 0.28, 120, 280))

    name_ws = [m["w"] for m in matches.values() if m.get("w")]
    med_nw = float(np.median(name_ws)) if name_ws else side_main * 0.45
    # Right column portraits are often ~70–85% of main due to page curve.
    side_right = int(np.clip(max(med_nw * 1.55, side_main * 0.62), 100, side_main))
    # Also respect remaining pixels to the right of last column.
    if cxs:
        room = img_w - cxs[-1]
        side_right = int(min(side_right, max(100, room * 1.6)))
    return side_main, side_right


def draw_overlay(img, boxes, matches):
    vis = img.copy()
    for b in boxes:
        x, y, w, h = b["xywh"]
        color = (0, 165, 255) if b.get("interp") else (40, 200, 60)
        cv2.rectangle(vis, (x, y), (x + w, y + h), color, 2)
        cv2.putText(
            vis,
            b["name"],
            (x, max(16, y - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )
        m = matches.get(b["name"])
        if m and not b.get("interp"):
            x0, y0, x1, y1 = [int(v) for v in m["xyxy"]]
            cv2.rectangle(vis, (x0, y0), (x1, y1), (255, 140, 0), 1)
    return vis


def mosaic(crops, labels, cols=4, cell=256):
    n = len(crops)
    rows = (n + cols - 1) // cols
    canvas = np.full((rows * cell, cols * cell, 3), 245, np.uint8)
    for i, (crop, lab) in enumerate(zip(crops, labels)):
        r, c = divmod(i, cols)
        if crop is None or crop.size == 0:
            tile = np.full((cell, cell, 3), 200, np.uint8)
        else:
            tile = cv2.resize(crop, (cell, cell), interpolation=cv2.INTER_AREA)
        canvas[r * cell : (r + 1) * cell, c * cell : (c + 1) * cell] = tile
        cv2.putText(
            canvas,
            lab,
            (c * cell + 6, r * cell + 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 0, 220),
            2,
            cv2.LINE_AA,
        )
    return canvas


def detect(img, names, reader, min_score=0.55):
    H, W = img.shape[:2]
    items = run_ocr(img, reader)
    matches = match_names(items, names, min_score=min_score)
    for m in matches.values():
        m["interp"] = False
    cxs, cys = estimate_grid(matches, W, H)
    # If we expect a full rectangular grid, pad missing column/row centers
    n = len(names)
    # Heuristic: prefer 4x3 for 12, 3x3 for 9, 2xN otherwise
    if n == 12 and len(cxs) < 4 and len(cys) >= 2:
        # extrapolate rightmost column from median gap
        if len(cxs) >= 2:
            gap = float(np.median(np.diff(cxs)))
            while len(cxs) < 4:
                cxs.append(cxs[-1] + gap)
    if n == 9 and len(cxs) < 3 and len(cys) >= 2:
        if len(cxs) >= 2:
            gap = float(np.median(np.diff(cxs)))
            while len(cxs) < 3:
                cxs.append(cxs[-1] + gap)

    interp = interpolate_missing(names, matches, cxs, cys)
    all_m = {**matches, **interp}
    # assign col/row for matched
    for m in matches.values():
        if cxs:
            m["col"] = int(np.argmin([abs(m["cx"] - x) for x in cxs]))
        if cys:
            m["row"] = int(np.argmin([abs(m["cy"] - y) for y in cys]))

    side_main, side_right = estimate_sides(matches or all_m, cxs or [W / 2], W)
    n_cols = max(1, len(cxs))
    boxes = []
    for name in names:
        m = all_m[name]
        xywh = bust_box_from_name(
            m, W, H, side_main, side_right, m.get("col", 0), n_cols
        )
        boxes.append(
            {
                "name": name,
                "xywh": xywh,
                "interp": bool(m.get("interp")),
                "name_text": None if m.get("interp") else m.get("text"),
                "name_cxy": [m["cx"], m["cy"]],
                "match_score": m.get("match_score", 0.0),
            }
        )
    return {
        "method": "easyocr-name-anchor",
        "note": "Theme-agnostic: OCR nameplates → bust above name (parchment/wood/banner/shield).",
        "size": [W, H],
        "cxs": cxs,
        "cys": cys,
        "side_main": side_main,
        "side_right": side_right,
        "matched": sorted(matches.keys()),
        "missing": sorted(interp.keys()),
        "boxes": boxes,
        "ocr_count": len(items),
    }, all_m


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("image", type=Path)
    ap.add_argument("--names", required=True, help="Comma-separated expected names")
    ap.add_argument("--out", type=Path, required=True, help="Output directory")
    ap.add_argument("--publish", type=Path, default=None, help="Optional public/people/<case> dir")
    ap.add_argument("--cols", type=int, default=0, help="Mosaic columns (0=auto)")
    ap.add_argument("--min-score", type=float, default=0.55)
    ap.add_argument("--side-main", type=int, default=0, help="Override main bust side")
    ap.add_argument("--side-right", type=int, default=0, help="Override right-col bust side")
    args = ap.parse_args()

    names = [n.strip() for n in args.names.split(",") if n.strip()]
    img = cv2.imread(str(args.image))
    if img is None:
        sys.exit(f"failed to read {args.image}")

    import easyocr

    reader = easyocr.Reader(["en"], gpu=False)
    result, matches = detect(img, names, reader, min_score=args.min_score)
    if args.side_main:
        result["side_main"] = args.side_main
    if args.side_right:
        result["side_right"] = args.side_right
    if args.side_main or args.side_right:
        # recompute boxes with overrides
        H, W = img.shape[:2]
        n_cols = max(1, len(result["cxs"]))
        for b in result["boxes"]:
            m = matches[b["name"]]
            b["xywh"] = bust_box_from_name(
                m,
                W,
                H,
                result["side_main"],
                result["side_right"],
                m.get("col", 0),
                n_cols,
            )

    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    indiv = out / "indiv"
    indiv.mkdir(exist_ok=True)

    crops, labels = [], []
    H, W = img.shape[:2]
    for b in result["boxes"]:
        x, y, w, h = b["xywh"]
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(W, x + w), min(H, y + h)
        crop = img[y0:y1, x0:x1].copy()
        crops.append(crop)
        labels.append(b["name"] + ("~" if b["interp"] else ""))
        cv2.imwrite(str(indiv / f"{b['name'].lower()}.jpg"), crop)
        if args.publish:
            args.publish.mkdir(parents=True, exist_ok=True)
            pub = cv2.resize(crop, (256, 256), interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(args.publish / f"{b['name'].lower()}.jpg"), pub)

    cols = args.cols or (4 if len(names) == 12 else 3 if len(names) == 9 else 2)
    sheet = mosaic(crops, labels, cols=cols)
    cv2.imwrite(str(out / "busts.jpg"), sheet)
    vis = draw_overlay(img, result["boxes"], matches)
    cv2.imwrite(str(out / "pois.jpg"), vis)
    (out / "poi.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({k: result[k] for k in ("matched", "missing", "side_main", "side_right", "cxs", "cys")}, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
