#!/usr/bin/env python3
"""Step 2.1–2.5 — continue from Step 1.9 lattice → ink-refine → widths → thr → walls.

Chronological artifacts (PIPELINE.md Step 2; not locked yet):
  s2_1_base.jpg         Fig 1.9 handoff (warp + dest lattice) — Step 2 starts here
  s2_2_ink_refine.jpg   same lines snapped to darkest ink (measurement only)
  s2_3_widths.jpg       unit-edge stroke widths
  s2_5_thr_sweep.jpg    thr band sweep (agent/CV picks)
  s2_4_walls.jpg        thick vs thin at chosen thr
  walls_handoff.json    Hb/Vb + hs/vs + thr
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import cv2
import numpy as np


def to_working_gray(img: np.ndarray) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return cv2.GaussianBlur(g, (3, 3), 0)


def refine_h_line(g: np.ndarray, y_seed: float, band: int = 10) -> np.ndarray:
    Himg, Wimg = g.shape[:2]
    ys, xs = [], []
    y0 = int(np.clip(y_seed, band, Himg - band - 1))
    for x in range(0, Wimg, 2):
        col = g[y0 - band : y0 + band + 1, x]
        dy = int(np.argmin(col)) - band
        ys.append(y0 + dy)
        xs.append(x)
    xs = np.asarray(xs, float)
    ys = np.asarray(ys, float)
    coef = np.polyfit(xs, ys, 1)
    pred = np.polyval(coef, xs)
    ok = np.abs(ys - pred) < 4
    if int(ok.sum()) > 20:
        coef = np.polyfit(xs[ok], ys[ok], 1)
    return coef


def refine_v_line(g: np.ndarray, x_seed: float, band: int = 10) -> np.ndarray:
    Himg, Wimg = g.shape[:2]
    xs, ys = [], []
    x0 = int(np.clip(x_seed, band, Wimg - band - 1))
    for y in range(0, Himg, 2):
        row = g[y, x0 - band : x0 + band + 1]
        dx = int(np.argmin(row)) - band
        xs.append(x0 + dx)
        ys.append(y)
    xs = np.asarray(xs, float)
    ys = np.asarray(ys, float)
    coef = np.polyfit(ys, xs, 1)
    pred = np.polyval(coef, ys)
    ok = np.abs(xs - pred) < 4
    if int(ok.sum()) > 20:
        coef = np.polyfit(ys[ok], xs[ok], 1)
    return coef


def dark_halfwidth(
    profile: np.ndarray,
    center: float,
    floor_ref: float,
    dark_delta: float = 14,
    min_depth: float = 8,
    max_half: int = 14,
) -> float:
    """Width (px) of a dark ink stroke around `center` in a 1-D intensity profile."""
    n = len(profile)
    if n < 3:
        return 0.0
    c = int(np.clip(center, 0, n - 1))
    if profile[c] > floor_ref - min_depth:
        w = profile[max(0, c - 3) : min(n, c + 4)]
        c2 = max(0, c - 3) + int(np.argmin(w))
        if profile[c2] > floor_ref - min_depth:
            return 0.0
        c = c2
    if profile[c] >= floor_ref - min_depth:
        return 0.0
    thr = min(floor_ref - dark_delta, float(np.median(profile)) - dark_delta)
    L = R = c
    while L > 0 and profile[L - 1] <= thr and (c - L) < max_half:
        L -= 1
    while R < n - 1 and profile[R + 1] <= thr and (R - c) < max_half:
        R += 1
    left = float(profile[max(0, c - 5)])
    right = float(profile[min(n - 1, c + 5)])
    if profile[c] >= 0.5 * (left + right):
        return 0.0
    return float(R - L + 1)


def measure_stroke_widths(
    img: np.ndarray,
    hs0: np.ndarray,
    vs0: np.ndarray,
    samples: int = 12,
    inset: int = 4,
    half: int = 14,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Ink-refine Step-1 lattice, then measure Hw/Vw on refined lines."""
    g = to_working_gray(img)
    Himg, Wimg = g.shape[:2]
    n_h = len(hs0) - 1
    n_v = len(vs0) - 1
    assert n_h >= 1 and n_v >= 1

    floor_global = float(np.percentile(g, 70))
    h_coefs = [refine_h_line(g, y) for y in hs0]
    v_coefs = [refine_v_line(g, x) for x in vs0]

    def h_y(r: int, x: float) -> float:
        return float(np.polyval(h_coefs[r], x))

    def v_x(c: int, y: float) -> float:
        return float(np.polyval(v_coefs[c], y))

    hs = np.array([h_y(r, Wimg / 2) for r in range(n_h + 1)], float)
    vs = np.array([v_x(c, Himg / 2) for c in range(n_v + 1)], float)

    Hw = np.zeros((n_h + 1, n_v), float)
    Vw = np.zeros((n_h, n_v + 1), float)

    for r in range(n_h + 1):
        for c in range(n_v):
            x0 = int(round(vs[c]))
            x1 = int(round(vs[c + 1]))
            xs = np.linspace(x0 + inset, x1 - inset, samples)
            widths = []
            for x in xs:
                xi = int(round(x))
                yi = int(round(h_y(r, xi)))
                y0, y1 = max(0, yi - half), min(Himg, yi + half + 1)
                prof = g[y0:y1, xi]
                widths.append(dark_halfwidth(prof, yi - y0, floor_global, max_half=half))
            Hw[r, c] = float(np.median(widths)) if widths else 0.0

    for c in range(n_v + 1):
        for r in range(n_h):
            y0 = int(round(hs[r]))
            y1 = int(round(hs[r + 1]))
            ys = np.linspace(y0 + inset, y1 - inset, samples)
            widths = []
            for y in ys:
                yi = int(round(y))
                xi = int(round(v_x(c, yi)))
                x0, x1 = max(0, xi - half), min(Wimg, xi + half + 1)
                prof = g[yi, x0:x1]
                widths.append(dark_halfwidth(prof, xi - x0, floor_global, max_half=half))
            Vw[r, c] = float(np.median(widths)) if widths else 0.0

    return hs, vs, Hw, Vw


def classify_walls(
    Hw: np.ndarray,
    Vw: np.ndarray,
    thr: float,
    force_outer: bool = True,
    doors: list | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    Hb = (Hw >= thr).astype(np.uint8)
    Vb = (Vw >= thr).astype(np.uint8)
    if force_outer:
        Hb[0, :] = 1
        Hb[-1, :] = 1
        Vb[:, 0] = 1
        Vb[:, -1] = 1
    if doors:
        for d in doors:
            kind = d.get("kind") or d.get("dir")
            r, c = int(d["r"]), int(d["c"])
            if kind == "H":
                Hb[r, c] = 1
            else:
                Vb[r, c] = 1
    return Hb, Vb


def load_step1_lattice(hand: dict) -> tuple[int, int, np.ndarray, np.ndarray]:
    rows = int(hand.get("rows") or len(hand["h_lines_warped"]) - 1)
    cols = int(hand.get("cols") or len(hand["v_lines_warped"]) - 1)
    hs0 = np.asarray(hand["h_lines_warped"], float)
    vs0 = np.asarray(hand["v_lines_warped"], float)
    if len(hs0) != rows + 1 or len(vs0) != cols + 1:
        raise ValueError(
            f"lattice length mismatch: hs={len(hs0)} vs rows+1={rows+1}, "
            f"vs={len(vs0)} vs cols+1={cols+1}"
        )
    return rows, cols, hs0, vs0


def load_doors(path: Path | None) -> list:
    if path is None:
        return []
    raw = json.loads(path.read_text())
    if isinstance(raw, list):
        return raw
    return list(raw.get("doors") or [])


def _width_color(w: float, thr: float) -> tuple[int, int, int]:
    if w <= 0.5:
        return (180, 180, 180)
    if w < thr:
        t = float(np.clip(w / max(thr, 1e-6), 0, 1))
        return (int(200 - 40 * t), int(180 + 40 * t), int(40 + 80 * t))
    t = float(np.clip((w - thr) / max(thr, 1e-6), 0, 1.5))
    return (40, int(80 - 40 * min(t, 1)), int(180 + 40 * min(t, 1)))


def _draw_seed_lattice(img: np.ndarray, hs: np.ndarray, vs: np.ndarray) -> np.ndarray:
    """Fig 1.9 / 2.1 style — even Step-1 dest lattice (green), not ink-refined."""
    ov = img.copy()
    Himg, Wimg = ov.shape[:2]
    for y in hs:
        yi = int(round(float(y)))
        cv2.line(ov, (0, yi), (Wimg - 1, yi), (0, 200, 0), 1, cv2.LINE_AA)
    for x in vs:
        xi = int(round(float(x)))
        cv2.line(ov, (xi, 0), (xi, Himg - 1), (0, 200, 0), 1, cv2.LINE_AA)
    return ov


def _draw_edge_overlay(
    img: np.ndarray,
    hs: np.ndarray,
    vs: np.ndarray,
    Hw: np.ndarray | None = None,
    Vw: np.ndarray | None = None,
    Hb: np.ndarray | None = None,
    Vb: np.ndarray | None = None,
    *,
    thr: float = 5.1,
    mode: str = "refine",
) -> np.ndarray:
    ov = img.copy()
    n_h = len(hs) - 1
    n_v = len(vs) - 1
    for r in range(n_h + 1):
        for c in range(n_v):
            y = int(round(hs[r]))
            x0, x1 = int(round(vs[c])), int(round(vs[c + 1]))
            if mode == "refine":
                color, thick = (40, 40, 220), 1
            elif mode == "widths":
                w = float(Hw[r, c]) if Hw is not None else 0.0
                color, thick = _width_color(w, thr), 2 if w >= thr else 1
            else:  # walls
                on = bool(Hb[r, c]) if Hb is not None else False
                color, thick = ((40, 40, 220), 3) if on else ((160, 200, 160), 1)
            cv2.line(ov, (x0, y), (x1, y), color, thick, cv2.LINE_AA)
    for r in range(n_h):
        for c in range(n_v + 1):
            x = int(round(vs[c]))
            y0, y1 = int(round(hs[r])), int(round(hs[r + 1]))
            if mode == "refine":
                color, thick = (40, 180, 40), 1
            elif mode == "widths":
                w = float(Vw[r, c]) if Vw is not None else 0.0
                color, thick = _width_color(w, thr), 2 if w >= thr else 1
            else:
                on = bool(Vb[r, c]) if Vb is not None else False
                color, thick = ((40, 40, 220), 3) if on else ((160, 200, 160), 1)
            cv2.line(ov, (x, y0), (x, y1), color, thick, cv2.LINE_AA)
    return ov


def _draw_thr_sweep(
    img: np.ndarray,
    hs: np.ndarray,
    vs: np.ndarray,
    Hw: np.ndarray,
    Vw: np.ndarray,
    thr_list: list[float],
    force_outer: bool,
) -> np.ndarray:
    tiles = []
    for thr in thr_list:
        Hb, Vb = classify_walls(Hw, Vw, thr, force_outer=force_outer)
        tile = _draw_edge_overlay(img, hs, vs, Hw, Vw, Hb, Vb, thr=thr, mode="walls")
        cv2.putText(
            tile,
            f"thr={thr:g}  Hb={int(Hb.sum())} Vb={int(Vb.sum())}",
            (12, 28),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (20, 20, 20),
            2,
            cv2.LINE_AA,
        )
        tiles.append(tile)
    if len(tiles) == 4:
        return np.vstack([np.hstack(tiles[:2]), np.hstack(tiles[2:])])
    return np.hstack(tiles)


def run(
    warp: Path,
    handoff_step1: Path,
    thr: float,
    out_dir: Path,
    doors_path: Path | None = None,
    force_outer: bool = True,
    thr_sweep: list[float] | None = None,
    step1_lattice_jpg: Path | None = None,
) -> dict:
    img = cv2.imread(str(warp))
    if img is None:
        raise FileNotFoundError(f"cannot read warp image: {warp}")
    hand = json.loads(handoff_step1.read_text())
    rows, cols, hs0, vs0 = load_step1_lattice(hand)
    doors = load_doors(doors_path)

    hs, vs, Hw, Vw = measure_stroke_widths(img, hs0, vs0)
    Hb, Vb = classify_walls(Hw, Vw, thr, force_outer=force_outer, doors=doors)

    out_dir.mkdir(parents=True, exist_ok=True)
    # Wipe stale Step-2 figure names so report never shows a prior run.
    for stale in out_dir.glob("s2_*.jpg"):
        stale.unlink()
    for stale in ("walls_overlay.jpg",):
        p = out_dir / stale
        if p.exists():
            p.unlink()

    np.save(out_dir / "Hw.npy", Hw)
    np.save(out_dir / "Vw.npy", Vw)
    np.save(out_dir / "Hb.npy", Hb)
    np.save(out_dir / "Vb.npy", Vb)

    # 2.1 — start where 1.9 left off (prefer exact 1.9 artifact).
    s21 = out_dir / "s2_1_base.jpg"
    if step1_lattice_jpg is not None and step1_lattice_jpg.exists():
        shutil.copy2(step1_lattice_jpg, s21)
    else:
        cv2.imwrite(str(s21), _draw_seed_lattice(img, hs0, vs0))

    # 2.2 — ink-refine of the same lattice (measurement snap).
    cv2.imwrite(
        str(out_dir / "s2_2_ink_refine.jpg"),
        _draw_edge_overlay(img, hs, vs, mode="refine"),
    )
    # 2.3 — widths
    cv2.imwrite(
        str(out_dir / "s2_3_widths.jpg"),
        _draw_edge_overlay(img, hs, vs, Hw, Vw, thr=thr, mode="widths"),
    )
    # 2.5 — thr sweep (before / alongside chosen walls)
    sweep = thr_sweep or [5.1, 5.5, 6.0, 7.0]
    cv2.imwrite(
        str(out_dir / "s2_5_thr_sweep.jpg"),
        _draw_thr_sweep(img, hs, vs, Hw, Vw, sweep, force_outer),
    )
    # 2.4 — walls at chosen thr
    walls_ov = _draw_edge_overlay(img, hs, vs, Hw, Vw, Hb, Vb, thr=thr, mode="walls")
    cv2.imwrite(str(out_dir / "s2_4_walls.jpg"), walls_ov)
    cv2.imwrite(str(out_dir / "walls_overlay.jpg"), walls_ov)

    all_w = np.concatenate([Hw.ravel(), Vw.ravel()])
    payload = {
        "working_base": "step1_dest_lattice_on_shaded_warp",
        "method": "1.9 lattice → ink-refine → median stroke width → thr → Hb/Vb",
        "locked_by": {"walls": "cv"},
        "status": "IN_PROGRESS",
        "thr": float(thr),
        "thr_good_range": [5.1, 7.0],
        "thr_sweep": [float(t) for t in sweep],
        "thr_picked_by": "config",  # agent may override after viewing 2.5
        "rows": rows,
        "cols": cols,
        "hs_seed": [round(float(v), 2) for v in hs0],
        "vs_seed": [round(float(v), 2) for v in vs0],
        "hs": [round(float(v), 2) for v in hs],
        "vs": [round(float(v), 2) for v in vs],
        "Hb": Hb.astype(int).tolist(),
        "Vb": Vb.astype(int).tolist(),
        "force_outer": bool(force_outer),
        "doors_sealed": doors,
        "counts": {"Hb": int(Hb.sum()), "Vb": int(Vb.sum())},
        "width_stats": {
            "median": round(float(np.median(all_w)), 3),
            "p25": round(float(np.percentile(all_w, 25)), 3),
            "p75": round(float(np.percentile(all_w, 75)), 3),
            "max": round(float(all_w.max()), 3),
            "n_ge_thr": int((all_w >= thr).sum()),
            "n_edges": int(all_w.size),
        },
        "artifacts": {
            "2.1": "s2_1_base.jpg",
            "2.2": "s2_2_ink_refine.jpg",
            "2.3": "s2_3_widths.jpg",
            "2.5": "s2_5_thr_sweep.jpg",
            "2.4": "s2_4_walls.jpg",
        },
    }
    (out_dir / "walls_handoff.json").write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--warp", type=Path, required=True, help="shaded warp image")
    ap.add_argument("--handoff-step1", type=Path, required=True, help="grid_handoff_warp.json")
    ap.add_argument(
        "--step1-lattice",
        type=Path,
        default=None,
        help="optional Fig 1.9 jpg to copy as s2_1_base (else redraw seed lattice)",
    )
    ap.add_argument("--thr", type=float, default=5.1, help="thick-wall width threshold")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument(
        "--doors",
        type=Path,
        default=None,
        help="optional doors JSON to seal as walls (kind/r/c)",
    )
    ap.add_argument(
        "--no-force-outer",
        action="store_true",
        help="do not force the outer frame to thick",
    )
    args = ap.parse_args(argv)

    payload = run(
        warp=args.warp,
        handoff_step1=args.handoff_step1,
        thr=args.thr,
        out_dir=args.out_dir,
        doors_path=args.doors,
        force_outer=not args.no_force_outer,
        step1_lattice_jpg=args.step1_lattice,
    )
    print(
        f"wrote {args.out_dir}/walls_handoff.json  "
        f"{payload['rows']}x{payload['cols']}  "
        f"Hb={payload['counts']['Hb']} Vb={payload['counts']['Vb']} thr={payload['thr']}  "
        f"width_med={payload['width_stats']['median']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
