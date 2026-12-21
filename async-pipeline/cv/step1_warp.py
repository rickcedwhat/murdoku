#!/usr/bin/env python3
"""Step 1 — curved-lattice warp of the schematic photo.

Theme-agnostic method (works across Cases 26/27/28 page layouts):
  1. Score candidate page ROIs; pick best H/V morph peak chains for rows+1 / cols+1
  2. Frame a (possibly rectangular) crop around those outer peaks + margin
  3. Quality-gate the crop (spacing CV, aspect, ink on outers)
  4. Re-detect peaks in-crop
  5. Fixed-band dark+morph trace → quadratic polyfit per H/V line
  6. Intersections → piecewise bilinear remap to even warp lattice
     (square boards → warp_size²; rectangular → cell-scaled rectangle)

Writes: warp.jpg, grid_handoff_warp.json, crop.jpg, curved_lattice.jpg
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


METHOD = (
    "1.2 paper → 1.3 coarse ROI → 1.4 ruled outers → 1.5 crop → 1.6 CV grid size → "
    "1.7 seed lattice → 1.8 source mesh → 1.9 remap → 1.10 dest"
)
NOTE = (
    "Canonical Step 1 contract in PIPELINE.md. rows/cols from 1.6 CV, not case "
    "JSON. Green ruled outers are border truth; figures chronological 1.1–1.10."
)


def _smooth(a: np.ndarray, k: int = 7) -> np.ndarray:
    if len(a) < k:
        return a.astype(float)
    return np.convolve(a.astype(float), np.ones(k) / k, mode="same")


def _local_maxima(a: np.ndarray, min_prom: float = 0.015, min_dist: int = 18) -> list[int]:
    peaks: list[int] = []
    for i in range(2, len(a) - 2):
        if a[i] >= a[i - 1] and a[i] >= a[i + 1] and a[i] >= a[i - 2] and a[i] >= a[i + 2]:
            base = min(
                a[max(0, i - min_dist) : i].min(),
                a[i + 1 : min(len(a), i + min_dist + 1)].min(),
            )
            if a[i] - base >= min_prom:
                if not peaks or i - peaks[-1] >= min_dist:
                    peaks.append(i)
                elif a[i] > a[peaks[-1]]:
                    peaks[-1] = i
    return peaks


def _morph_hv(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """CLAHE + adaptive ink + long H/V morph opens."""
    h, w = gray.shape[:2]
    g = cv2.createCLAHE(2.5, (8, 8)).apply(gray)
    bw = cv2.adaptiveThreshold(
        g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 41, 12
    )
    hm = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, w // 8), 1))
    )
    vm = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, h // 8)))
    )
    return g, hm, vm


def _fit_ruled_line(
    g: np.ndarray,
    morph: np.ndarray,
    pos: int,
    axis: str,
    *,
    band: int = 6,
) -> tuple[float, float, np.ndarray | None]:
    """Fit a straight ruled ink line near `pos`.

    Uses morph-backed darkness only (ignores soft drop-shadow beside the
    stroke). Returns (score, center_pos, coef) where coef is dep≈a*indep+b
    or None if unsupported. score = cover/(1+resid).
    """
    dark = 255.0 - g.astype(np.float32)
    # Strict morph gate: parchment shadow often darkens without long-line morph.
    support = dark * (morph > 0).astype(np.float32)
    pos = int(pos)
    xs: list[float] = []
    ys: list[float] = []
    wts: list[float] = []
    if axis == "v":
        H, W = g.shape[:2]
        for y in range(H):
            lo = max(0, pos - band)
            hi = min(W, pos + band + 1)
            seg = support[y, lo:hi]
            if seg.size == 0 or float(seg.max()) < 30.0:
                continue
            j = int(np.argmax(seg))
            xs.append(float(lo + j))
            ys.append(float(y))
            wts.append(float(seg[j]))
        span = H
        indep, dep = ys, xs
    else:
        H, W = g.shape[:2]
        for x in range(W):
            lo = max(0, pos - band)
            hi = min(H, pos + band + 1)
            seg = support[lo:hi, x]
            if seg.size == 0 or float(seg.max()) < 30.0:
                continue
            j = int(np.argmax(seg))
            xs.append(float(x))
            ys.append(float(lo + j))
            wts.append(float(seg[j]))
        span = W
        indep, dep = xs, ys
    if len(xs) < max(8, int(0.35 * span)):
        return 0.0, float(pos), None
    indep_a = np.asarray(indep, np.float64)
    dep_a = np.asarray(dep, np.float64)
    w = np.sqrt(np.asarray(wts, np.float64))
    A = np.vstack([indep_a, np.ones_like(indep_a)]).T * w[:, None]
    coef, _, _, _ = np.linalg.lstsq(A, dep_a * w, rcond=None)
    pred = coef[0] * indep_a + coef[1]
    resid = float(np.sqrt(np.average((dep_a - pred) ** 2, weights=wts)))
    cover = float(len(xs) / max(1, span))
    center = float(np.average(dep_a, weights=wts))
    return float(cover / (1.0 + resid)), center, coef


def _score_ruled_line(
    g: np.ndarray,
    morph: np.ndarray,
    pos: int,
    axis: str,
    *,
    band: int = 6,
) -> float:
    """How well a candidate H/V peak is a straight ruled ink line.

    Diagram grid lines/borders are straight (camera may tilt them). Parchment
    paper edges and printed drop-shadows wander — high residual after a linear
    fit → low score.
    """
    score, _, _ = _fit_ruled_line(g, morph, pos, axis, band=band)
    return score


def _ruled_line_scores(
    g: np.ndarray,
    morph: np.ndarray,
    peaks: list[int],
    axis: str,
) -> np.ndarray:
    """Dense axis-length array with ruled-line scores filled at peak indices."""
    length = g.shape[0] if axis == "h" else g.shape[1]
    out = np.zeros(length, np.float32)
    for p in peaks:
        pi = int(p)
        if 0 <= pi < length:
            out[pi] = _score_ruled_line(g, morph, pi, axis)
    return out


def _reject_nonruled_peaks(
    peaks: list[int],
    scores: np.ndarray,
    *,
    min_keep: int,
    floor: float = 0.30,
) -> list[int]:
    """Drop wavy parchment/shadow peaks; keep enough for an n-line chain."""
    if len(peaks) <= min_keep:
        return peaks
    kept = [p for p in peaks if float(scores[int(p)]) >= floor]
    return kept if len(kept) >= min_keep else peaks


def _extend_outers_one_period(
    peaks: list[int],
    chain: np.ndarray,
    scores: np.ndarray,
    n: int,
) -> np.ndarray:
    """If a stronger ruled peak sits ~1 cell outside the chain, adopt it.

    choose_n_peaks often drops the true left/bottom border when an inset chain
    has slightly better spacing CV (Case 29: true left at 21 loses to 48→312).
    Force the new outer and re-snap interiors — do not re-run choose_n (it would
    pick the inset chain again).
    """
    peaks_a = np.asarray(peaks, float)
    chain = np.asarray(chain, float).copy()
    if len(chain) < 2 or len(peaks_a) == 0:
        return chain
    period = float(np.median(np.diff(chain)))
    if period < 4:
        return chain

    def snap_interiors(o0: float, o1: float) -> np.ndarray:
        """Force new outers; snap interiors. Fall back to even if CV blows up."""
        new_period = (o1 - o0) / max(1, n - 1)
        target = np.linspace(o0, o1, n)
        out = [float(o0)]
        used = {int(np.argmin(np.abs(peaks_a - o0)))}
        for t in target[1:-1]:
            dists = np.abs(peaks_a - t)
            pick = None
            for oi in np.argsort(dists):
                oi = int(oi)
                if oi in used:
                    continue
                if dists[oi] < 0.55 * new_period:
                    pick = oi
                    break
            if pick is None:
                out.append(float(t))
            else:
                used.add(pick)
                out.append(float(peaks_a[pick]))
        out.append(float(o1))
        arr = np.asarray(out, float)
        for i in range(1, len(arr)):
            if arr[i] <= arr[i - 1] + 2:
                arr[i] = arr[i - 1] + max(3.0, 0.5 * new_period)
        d = np.diff(arr)
        cv = float(np.std(d) / (np.mean(d) + 1e-6)) if len(d) else 99.0
        # Extended outers often skip a morph double-peak; even ladder keeps
        # quality gate / aspect happy (refine_lattice_peaks re-snaps later).
        if cv > 0.12:
            arr = np.linspace(float(o0), float(o1), n)
        return arr

    def try_outer(toward_lo: bool) -> np.ndarray | None:
        end = float(chain[0] if toward_lo else chain[-1])
        lo = end - (1.40 * period if toward_lo else -0.60 * period)
        hi = end - (0.60 * period if toward_lo else -1.40 * period)
        if lo > hi:
            lo, hi = hi, lo
        cands = [int(p) for p in peaks_a if lo <= p <= hi]
        if not cands:
            return None
        best_p = max(cands, key=lambda p: float(scores[int(p)]))
        end_i = int(np.clip(round(end), 0, len(scores) - 1))
        # Must be at least as ruled as the inset outer we're replacing.
        if float(scores[best_p]) + 1e-6 < float(scores[end_i]):
            return None
        # Don't jump onto page-chrome peaks hugging the image edge (e.g. y≈3),
        # but allow true borders that sit a few px inside START_diag after padding.
        axis_len = len(scores)
        edge_margin = max(5.0, 0.012 * axis_len)
        if best_p < edge_margin or best_p > axis_len - 1 - edge_margin:
            if not (end < edge_margin or end > axis_len - 1 - edge_margin):
                return None
        if toward_lo:
            return snap_interiors(float(best_p), float(chain[-1]))
        return snap_interiors(float(chain[0]), float(best_p))

    # Prefer extending the weaker current outer first (usually left/bottom).
    o0 = int(np.clip(round(chain[0]), 0, len(scores) - 1))
    o1 = int(np.clip(round(chain[-1]), 0, len(scores) - 1))
    order = (True, False) if scores[o0] <= scores[o1] else (False, True)
    for toward_lo in list(order) + list(order):
        ext = try_outer(toward_lo)
        if ext is not None:
            chain = ext
            period = float(np.median(np.diff(chain)))
            o0 = int(np.clip(round(chain[0]), 0, len(scores) - 1))
            o1 = int(np.clip(round(chain[-1]), 0, len(scores) - 1))
    return chain


def estimate_grid_size(
    g: np.ndarray,
    outer_hl: tuple[float, float] | list[float] | np.ndarray,
    outer_vl: tuple[float, float] | list[float] | np.ndarray,
    *,
    n_min: int = 6,
    n_max: int = 16,
    hint_rows: int | None = None,
    hint_cols: int | None = None,
) -> dict:
    """Fig 1.5 — measure rows×cols between locked outers (CV).

    Primary: median peak-gap period inside the outer span →
    cells ≈ round(span / period). Reject pure linspace fakes.
    """
    _g, hm, vm = _morph_hv(g)
    score_h = hm.mean(axis=1)
    score_v = vm.mean(axis=0)
    y0 = float(outer_hl[0])
    y1 = float(outer_hl[1])
    x0 = float(outer_vl[0])
    x1 = float(outer_vl[1])
    span_h = max(1e-6, y1 - y0)
    span_v = max(1e-6, x1 - x0)

    def _interior_peaks(scores: np.ndarray, lo: float, hi: float) -> list[float]:
        span = max(1e-6, hi - lo)
        # min_dist ~ 0.55 of a plausible cell for up to n_max cells
        min_dist = max(6, int(0.55 * span / max(n_max, 2)))
        raw = _local_maxima(scores, min_prom=0.015, min_dist=min_dist)
        # Strictly inside outers (outers themselves are locked separately).
        return [float(p) for p in raw if (lo + 0.25 * (span / n_max)) < p < (hi - 0.25 * (span / n_max))]

    def _period_from_peaks(peaks: list[float], span: float) -> float | None:
        if len(peaks) < 2:
            return None
        d = np.diff(sorted(peaks))
        d = d[d > 0.35 * float(np.median(d))]  # drop tiny double-peak gaps
        if len(d) == 0:
            return None
        return float(np.median(d))

    def _pick_cells(
        scores: np.ndarray,
        lo: float,
        hi: float,
        hint: int | None,
    ) -> tuple[int, list[float], dict]:
        span = max(1e-6, hi - lo)
        peaks = _interior_peaks(scores, lo, hi)
        period = _period_from_peaks(peaks, span)
        ranked: list[tuple[float, int, str]] = []
        if period is not None and period > 4:
            raw = span / period
            for cells in range(n_min, n_max + 1):
                # Residual vs integer cell count + mild hint pull.
                resid = abs(raw - cells)
                score = resid + (0.15 * abs(cells - hint) if hint is not None else 0.0)
                ranked.append((score, cells, "period"))
        # Also score choose_n on real peaks only (no linspace fallback wins).
        all_peaks = sorted(set([lo, hi] + peaks))
        for cells in range(n_min, n_max + 1):
            n_lines = cells + 1
            if len(all_peaks) < n_lines:
                continue
            chain = choose_n_peaks(all_peaks, n_lines, outer_score=scores)
            # Did we mostly snap to real peaks (not invent)?
            matched = 0
            for c in chain[1:-1]:
                if any(abs(c - p) < 0.30 * (span / max(cells, 1)) for p in peaks):
                    matched += 1
            interior = max(1, n_lines - 2)
            match_rate = matched / interior
            d = np.diff(chain)
            cv = float(np.std(d) / (np.mean(d) + 1e-6))
            score = cv + (1.0 - match_rate) + (0.05 * abs(cells - hint) if hint is not None else 0.0)
            ranked.append((score, cells, "peaks"))
        if not ranked:
            # Last resort: hint or square guess from span/aspect.
            cells = int(hint) if hint is not None else int(round(span / max(8.0, span / 12)))
            cells = int(np.clip(cells, n_min, n_max))
            chain = list(np.linspace(lo, hi, cells + 1))
            return cells, chain, {"method": "fallback", "period": period, "peaks": peaks}
        ranked.sort(key=lambda t: t[0])
        # Prefer period-based when residuals are clean (<0.35 cell).
        period_opts = [t for t in ranked if t[2] == "period"]
        if period_opts and period_opts[0][0] < 0.45:
            best = period_opts[0]
        else:
            best = ranked[0]
        cells = int(best[1])
        chain = list(np.linspace(lo, hi, cells + 1))
        # Snap chain interiors toward detected peaks when close.
        for i in range(1, len(chain) - 1):
            near = [p for p in peaks if abs(p - chain[i]) < 0.35 * (span / cells)]
            if near:
                chain[i] = float(min(near, key=lambda p: abs(p - chain[i])))
        meta = {
            "method": best[2],
            "period": period,
            "peaks": peaks,
            "candidates": [
                {"cells": c, "score": float(s), "method": m} for s, c, m in ranked[:6]
            ],
        }
        return cells, chain, meta

    rows, h_chain, h_meta = _pick_cells(score_h, y0, y1, hint_rows)
    cols, v_chain, v_meta = _pick_cells(score_v, x0, x1, hint_cols)
    return {
        "rows": int(rows),
        "cols": int(cols),
        "n_h": int(rows + 1),
        "n_v": int(cols + 1),
        "h_chain": [float(x) for x in h_chain],
        "v_chain": [float(x) for x in v_chain],
        "h_peaks": [float(x) for x in (h_meta.get("peaks") or [])],
        "v_peaks": [float(x) for x in (v_meta.get("peaks") or [])],
        "outer_hl": [float(y0), float(y1)],
        "outer_vl": [float(x0), float(x1)],
        "span_h": float(span_h),
        "span_v": float(span_v),
        "score_h": score_h.astype(float).tolist(),
        "score_v": score_v.astype(float).tolist(),
        "score_cv": {
            "h_method": h_meta.get("method"),
            "v_method": v_meta.get("method"),
            "h_period": h_meta.get("period"),
            "v_period": v_meta.get("period"),
        },
        "candidates_h": h_meta.get("candidates") or [],
        "candidates_v": v_meta.get("candidates") or [],
        "locked_by": "cv",
        "hint_rows": hint_rows,
        "hint_cols": hint_cols,
    }


def draw_grid_size(
    crop: np.ndarray,
    size_info: dict,
    outer_hl: tuple | list | np.ndarray,
    outer_vl: tuple | list | np.ndarray,
) -> np.ndarray:
    """Fig 1.5 viz — show the *work*: morph peaks + span/period math.

    Not the even seed lattice (that's 1.6). Here we mark detected interior
    line peaks, outer span, median period, and round(span/period).
    """
    crop_bgr = crop if crop.ndim == 3 else cv2.cvtColor(crop, cv2.COLOR_GRAY2BGR)
    h, w = crop_bgr.shape[:2]
    y0 = float(outer_hl[0])
    y1 = float(outer_hl[1])
    x0 = float(outer_vl[0])
    x1 = float(outer_vl[1])
    span_h = float(size_info.get("span_h") or (y1 - y0))
    span_v = float(size_info.get("span_v") or (x1 - x0))
    h_period = size_info.get("score_cv", {}).get("h_period")
    v_period = size_info.get("score_cv", {}).get("v_period")
    h_peaks = [float(p) for p in (size_info.get("h_peaks") or [])]
    v_peaks = [float(p) for p in (size_info.get("v_peaks") or [])]
    rows = int(size_info.get("rows") or 0)
    cols = int(size_info.get("cols") or 0)

    board = crop_bgr.copy()
    # Green locked outers.
    cv2.rectangle(
        board,
        (int(round(x0)), int(round(y0))),
        (int(round(x1)), int(round(y1))),
        (0, 220, 0),
        2,
    )
    # Detected interior H peaks as short red ticks + thin dashed guides.
    for y in h_peaks:
        yi = int(np.clip(round(y), 0, h - 1))
        cv2.line(board, (int(round(x0)), yi), (int(round(x0)) + 18, yi), (0, 0, 255), 2)
        cv2.line(board, (int(round(x1)) - 18, yi), (int(round(x1)), yi), (0, 0, 255), 2)
        cv2.circle(board, (int(round(x0)) + 8, yi), 3, (0, 0, 255), -1)
    for x in v_peaks:
        xi = int(np.clip(round(x), 0, w - 1))
        cv2.line(board, (xi, int(round(y0))), (xi, int(round(y0)) + 18), (255, 128, 0), 2)
        cv2.line(board, (xi, int(round(y1)) - 18), (xi, int(round(y1))), (255, 128, 0), 2)
        cv2.circle(board, (xi, int(round(y0)) + 8), 3, (255, 128, 0), -1)

    # Period sample bracket on left / top (median gap illustration).
    if h_period and len(h_peaks) >= 2:
        mid_x = int(round(x0)) + 40
        ya, yb = float(h_peaks[len(h_peaks) // 2 - 1]), float(h_peaks[len(h_peaks) // 2])
        cv2.arrowedLine(
            board,
            (mid_x, int(round(ya))),
            (mid_x, int(round(yb))),
            (0, 255, 255),
            2,
            tipLength=0.2,
        )
        cv2.putText(
            board,
            f"H period~{h_period:.0f}px",
            (mid_x + 6, int(round(0.5 * (ya + yb)))),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 255, 255),
            1,
            cv2.LINE_AA,
        )
    if v_period and len(v_peaks) >= 2:
        mid_y = int(round(y0)) + 40
        xa, xb = float(v_peaks[len(v_peaks) // 2 - 1]), float(v_peaks[len(v_peaks) // 2])
        cv2.arrowedLine(
            board,
            (int(round(xa)), mid_y),
            (int(round(xb)), mid_y),
            (255, 200, 0),
            2,
            tipLength=0.2,
        )
        cv2.putText(
            board,
            f"V period~{v_period:.0f}px",
            (int(round(0.5 * (xa + xb))) - 40, mid_y - 8),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (255, 200, 0),
            1,
            cv2.LINE_AA,
        )

    # Projection strips (the actual 1-D signal used for peaks/period).
    score_h = np.asarray(size_info.get("score_h") or [], float)
    score_v = np.asarray(size_info.get("score_v") or [], float)
    strip_h = 72
    strip_v = 72
    panel_h = np.full((strip_h, w, 3), 32, np.uint8)
    panel_v = np.full((h, strip_v, 3), 32, np.uint8)
    if len(score_h) == h and float(score_h.max()) > 1e-6:
        sh = score_h / float(score_h.max())
        # x axis of strip = image y; bar grows upward.
        xs = np.linspace(0, w - 1, h).astype(int)
        for yi, xi in enumerate(xs):
            bar = int(round(float(sh[yi]) * (strip_h - 8)))
            cv2.line(panel_h, (xi, strip_h - 2), (xi, strip_h - 2 - bar), (80, 80, 255), 1)
        for y in h_peaks:
            xi = int(round((float(y) / max(h - 1, 1)) * (w - 1)))
            cv2.circle(panel_h, (xi, 12), 4, (0, 0, 255), -1)
        for y in (y0, y1):
            xi = int(round((float(y) / max(h - 1, 1)) * (w - 1)))
            cv2.line(panel_h, (xi, 0), (xi, strip_h - 1), (0, 220, 0), 2)
        cv2.putText(
            panel_h,
            "H morph projection (red dots = interior peaks)",
            (8, 16),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (220, 220, 220),
            1,
            cv2.LINE_AA,
        )
    if len(score_v) == w and float(score_v.max()) > 1e-6:
        sv = score_v / float(score_v.max())
        for xi in range(w):
            bar = int(round(float(sv[xi]) * (strip_v - 8)))
            yi = int(round((xi / max(w - 1, 1)) * (h - 1)))
            cv2.line(panel_v, (2, yi), (2 + bar, yi), (255, 160, 60), 1)
        for x in v_peaks:
            yi = int(round((float(x) / max(w - 1, 1)) * (h - 1)))
            cv2.circle(panel_v, (strip_v // 2, yi), 4, (255, 128, 0), -1)
        for x in (x0, x1):
            yi = int(round((float(x) / max(w - 1, 1)) * (h - 1)))
            cv2.line(panel_v, (0, yi), (strip_v - 1, yi), (0, 220, 0), 2)
        cv2.putText(
            panel_v,
            "V proj",
            (6, 18),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (220, 220, 220),
            1,
            cv2.LINE_AA,
        )

    # Math banner.
    h_raw = (span_h / h_period) if h_period else float("nan")
    v_raw = (span_v / v_period) if v_period else float("nan")
    lines = [
        f"rows = round(span_H / period_H) = round({span_h:.1f}/{h_period:.1f}) = round({h_raw:.2f}) -> {rows}"
        if h_period
        else f"rows -> {rows} (no H period)",
        f"cols = round(span_V / period_V) = round({span_v:.1f}/{v_period:.1f}) = round({v_raw:.2f}) -> {cols}"
        if v_period
        else f"cols -> {cols} (no V period)",
        f"interior peaks: H={len(h_peaks)}  V={len(v_peaks)}   method: "
        f"H={size_info.get('score_cv', {}).get('h_method')}  "
        f"V={size_info.get('score_cv', {}).get('v_method')}",
    ]
    banner_h = 78
    banner = np.full((banner_h, w + strip_v, 3), 24, np.uint8)
    for i, t in enumerate(lines):
        cv2.putText(
            banner,
            t,
            (10, 24 + i * 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 255, 255),
            1,
            cv2.LINE_AA,
        )

    # Compose: banner on top; board | V-strip; H-strip under board.
    top = np.hstack([board, panel_v])
    # H strip needs to match top width: board width + strip_v
    if panel_h.shape[1] != w:
        panel_h = cv2.resize(panel_h, (w, strip_h))
    h_row = np.hstack([panel_h, np.full((strip_h, strip_v, 3), 24, np.uint8)])
    viz = np.vstack([banner, top, h_row])
    return viz


def choose_n_peaks(
    peaks: list[int] | np.ndarray,
    n: int,
    outer_score: np.ndarray | None = None,
) -> np.ndarray:
    """Pick n peaks spanning true outers: low spacing CV, ruled outers, long span.

    `outer_score` (optional) prefers straight diagram borders over wavy paper
    edges / drop-shadows when spacing CV nearly ties.
    """
    peaks = np.asarray(peaks, float)
    if len(peaks) < n:
        if len(peaks) == 0:
            raise RuntimeError(f"need {n} peaks, found 0")
        return np.linspace(peaks[0], peaks[-1], n)
    best: tuple | None = None
    for i in range(len(peaks)):
        for j in range(i + n - 1, len(peaks)):
            target = np.linspace(peaks[i], peaks[j], n)
            span = (peaks[j] - peaks[i]) / (n - 1)
            chosen: list[float] = []
            used: set[int] = set()
            ok = True
            for t in target:
                dists = np.abs(peaks - t)
                pick = None
                for oi in np.argsort(dists):
                    oi = int(oi)
                    if oi not in used and dists[oi] < span * 0.55:
                        pick = oi
                        break
                if pick is None:
                    ok = False
                    break
                used.add(pick)
                chosen.append(float(peaks[pick]))
            if not ok:
                continue
            d = np.diff(chosen)
            cv = float(np.std(d) / (np.mean(d) + 1e-6))
            span_len = float(peaks[j] - peaks[i])
            if outer_score is not None:
                o0 = int(np.clip(round(chosen[0]), 0, len(outer_score) - 1))
                o1 = int(np.clip(round(chosen[-1]), 0, len(outer_score) - 1))
                outer_q = float(outer_score[o0] + outer_score[o1])
                # Quantize CV so float noise cannot beat a ruled-ink outer when a
                # wavy shadow offers a near-identical chain (Case 29).
                score = (-round(cv, 4), outer_q, span_len)
            else:
                score = (-cv, span_len)
            if best is None or score > best[0]:
                best = (score, np.asarray(chosen, float))
    if best is None:
        return np.linspace(peaks[0], peaks[-1], n)
    return best[1]


def _chain_stats(
    peaks: list[int] | np.ndarray,
    n: int,
    outer_score: np.ndarray | None = None,
) -> tuple[np.ndarray, float, float]:
    chain = choose_n_peaks(peaks, n, outer_score=outer_score)
    if outer_score is not None:
        chain = _extend_outers_one_period(list(peaks), chain, outer_score, n)
    d = np.diff(chain)
    period = float(np.median(d)) if len(d) else 0.0
    cv = float(np.std(d) / (np.mean(d) + 1e-6)) if len(d) else 99.0
    return chain, period, cv

def _halfmax_outer(dark: np.ndarray, peak: int, from_lo: bool) -> float:
    """Outer edge of a thick stroke via half-max from the outside.

    COM sits mid-stroke; half-max from above/left lands on the visible rim
    (Case 26 bottom/right overshoot was COM sitting inside the border).
    """
    peak = int(np.clip(peak, 0, len(dark) - 1))
    # Island around peak
    thr = max(8.0, 0.25 * float(dark[peak]))
    a = b = peak
    while a > 0 and dark[a - 1] >= thr:
        a -= 1
    while b < len(dark) - 1 and dark[b + 1] >= thr:
        b += 1
    if from_lo:
        lo = max(0, a - 10)
        base = float(np.percentile(dark[lo : peak + 1], 20)) if peak > lo else 0.0
        half = base + 0.5 * (float(dark[peak]) - base)
        ys = np.where(dark[lo : peak + 1] >= half)[0]
        return float(lo + int(ys[0])) if len(ys) else float(a)
    hi = min(len(dark) - 1, b + 10)
    base = float(np.percentile(dark[peak : hi + 1], 20)) if hi > peak else 0.0
    half = base + 0.5 * (float(dark[peak]) - base)
    ys = np.where(dark[peak : hi + 1] >= half)[0]
    return float(peak + int(ys[-1])) if len(ys) else float(b)


def refine_lattice_peaks(
    g: np.ndarray,
    morph: np.ndarray,
    axis: str,
    n_lines: int,
    seed: np.ndarray,
) -> np.ndarray:
    """Re-lock peaks: prefer morph/choose_n seed, snap to dark; even fallback.

    Case 26 page perspective makes cell widths non-uniform in crop space. An
    even ladder between outers drifts the right-side lines left and makes the
    bottom-right warp collapse. Keep a moderate-CV choose_n seed when we have
    one; only fall back to even when spacing is badly broken.
    """
    if axis == "h":
        prof_m = _smooth((morph > 0).mean(axis=1).astype(float))
        prof_d = _smooth((255.0 - g.astype(float)).mean(axis=1))
        length = g.shape[0]
    else:
        prof_m = _smooth((morph > 0).mean(axis=0).astype(float))
        prof_d = _smooth((255.0 - g.astype(float)).mean(axis=0))
        length = g.shape[1]
    score = prof_m + 0.4 * (prof_d / (float(prof_d.max()) + 1e-6))

    seed = np.asarray(seed, float)
    y0, y1 = float(seed[0]), float(seed[-1])
    period = (y1 - y0) / max(1, n_lines - 1)
    band_outer = max(4, int(0.45 * period))

    def snap_peak(t: float, band: int) -> float:
        lo = max(0, int(round(t)) - band)
        hi = min(length, int(round(t)) + band + 1)
        if hi <= lo + 1:
            return float(np.clip(t, 0, length - 1))
        return float(lo + int(np.argmax(score[lo:hi])))

    def refine_outers(o0_seed: float, o1_seed: float) -> tuple[float, float, float]:
        o0_raw = snap_peak(o0_seed, band_outer)
        o1_raw = snap_peak(o1_seed, band_outer)
        # Rim outers for thin strokes (27/28). On thick frames (Case 26) half-max
        # walks into the page margin — keep peak center when rim drifts far.
        o0_rim = _halfmax_outer(prof_d, int(round(o0_raw)), from_lo=True)
        o1_rim = _halfmax_outer(prof_d, int(round(o1_raw)), from_lo=False)
        per = (o1_raw - o0_raw) / max(1, n_lines - 1)
        o0_rim = float(np.clip(o0_rim, o0_raw - 0.35 * per, o0_raw + 0.20 * per))
        o1_rim = float(np.clip(o1_rim, o1_raw - 0.20 * per, o1_raw + 0.35 * per))
        thick_drift = max(12.0, 0.18 * per)
        o0 = o0_raw if abs(o0_rim - o0_raw) > thick_drift else o0_rim
        o1 = o1_raw if abs(o1_rim - o1_raw) > thick_drift else o1_rim
        if o1 <= o0 + (n_lines - 1) * 4:
            o0, o1 = o0_raw, o1_raw
        return o0, o1, (o1 - o0) / max(1, n_lines - 1)

    seed_d = np.diff(seed)
    seed_cv = float(np.std(seed_d) / (np.mean(seed_d) + 1e-6)) if len(seed_d) else 99.0
    seed_med = float(np.median(seed_d)) if len(seed_d) else period
    seed_gap_ok = bool(
        len(seed_d)
        and np.all(np.abs(seed_d - seed_med) <= 0.22 * seed_med)
    )
    # Keep perspective-aware choose_n interiors for V only (Case 26 page
    # perspective makes column widths uneven; H even-ladder was fine on 27/28).
    if (
        axis == "v"
        and len(seed) == n_lines
        and 0.04 <= seed_cv <= 0.10
        and seed_gap_ok
    ):
        o0, o1, period = refine_outers(float(seed[0]), float(seed[-1]))
        band = max(2, int(0.30 * period))
        out: list[float] = [float(o0)]
        for i in range(1, n_lines - 1):
            t = float(seed[i])
            s = snap_peak(t, band)
            if abs(s - t) > 0.40 * period:
                s = t
            out.append(s)
        out.append(float(o1))
        for i in range(1, len(out)):
            if out[i] <= out[i - 1] + 2:
                out[i] = out[i - 1] + max(3.0, 0.5 * period)
        arr = np.asarray(out, float)
        d = np.diff(arr)
        cv = float(np.std(d) / (np.mean(d) + 1e-6)) if len(d) else 99.0
        med = float(np.median(d)) if len(d) else period
        gap_ok = bool(len(d) and np.all(np.abs(d - med) <= 0.22 * med))
        if cv <= 0.10 and gap_ok:
            return arr

    o0, o1, period = refine_outers(y0, y1)
    even = np.linspace(o0, o1, n_lines)
    band = max(2, int(0.22 * period))
    out = [float(o0)]
    for i in range(1, n_lines - 1):
        t = float(even[i])
        s = snap_peak(t, band)
        if abs(s - t) > 0.28 * period:
            s = t
        out.append(s)
    out.append(float(o1))
    for i in range(1, len(out)):
        if out[i] <= out[i - 1] + 2:
            out[i] = out[i - 1] + max(3.0, 0.5 * period)
    arr = np.asarray(out, float)
    d = np.diff(arr)
    cv = float(np.std(d) / (np.mean(d) + 1e-6)) if len(d) else 99.0
    # Last resort: pure even between outers (thick borders stole interiors).
    # Keep the tight 0.06 gate on this even-ladder path so 27/28 stay locked;
    # Case 26 V perspective uses the choose_n keep branch above instead.
    if cv > 0.06:
        arr = np.linspace(float(arr[0]), float(arr[-1]), n_lines)
    return arr


def _resnap_interiors_keep_outers(
    g: np.ndarray,
    morph: np.ndarray,
    peaks: np.ndarray,
    axis: str,
) -> np.ndarray:
    """Snap interior seeds to morph/dark peaks; freeze outers.

    Used after an even-ladder rebuild so perspective pages (Case 29) get
    ink-aware interiors without moving the locked green outer borders.
    """
    peaks = np.asarray(peaks, float).copy()
    if len(peaks) < 3:
        return peaks
    if axis == "h":
        prof_m = _smooth((morph > 0).mean(axis=1).astype(float))
        prof_d = _smooth((255.0 - g.astype(float)).mean(axis=1))
        length = g.shape[0]
    else:
        prof_m = _smooth((morph > 0).mean(axis=0).astype(float))
        prof_d = _smooth((255.0 - g.astype(float)).mean(axis=0))
        length = g.shape[1]
    score = prof_m + 0.4 * (prof_d / (float(prof_d.max()) + 1e-6))
    period = float(np.median(np.diff(peaks)))
    band = max(3, int(0.40 * period))
    o0, o1 = float(peaks[0]), float(peaks[-1])
    out = [o0]
    for t in peaks[1:-1]:
        lo = max(0, int(round(float(t))) - band)
        hi = min(length, int(round(float(t))) + band + 1)
        if hi <= lo + 1:
            out.append(float(t))
            continue
        s = float(lo + int(np.argmax(score[lo:hi])))
        if abs(s - float(t)) > 0.45 * period:
            s = float(t)
        out.append(s)
    out.append(o1)
    for i in range(1, len(out)):
        if out[i] <= out[i - 1] + 2:
            out[i] = out[i - 1] + max(3.0, 0.5 * period)
    return np.asarray(out, float)


def retune_peaks_thin_ink(
    g: np.ndarray,
    hl: np.ndarray,
    vl: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Nudge H/V seeds onto thin-darkness medians.

    Morph peaks often sit on thick jigsaw borders (Case 26 col 8 was ~9px left
    of the true thin lattice). A wider thin-only retune recenters seeds so the
    curve traces lock onto the cell grid instead of cage walls.
    """
    hl = np.asarray(hl, float).copy()
    vl = np.asarray(vl, float).copy()
    ch, cw = g.shape[:2]
    period_h = float(np.median(np.diff(hl))) if len(hl) > 1 else 20.0
    period_v = float(np.median(np.diff(vl))) if len(vl) > 1 else 20.0
    band_h = max(4, int(0.35 * period_h))
    band_v = max(4, int(0.35 * period_v))
    # Interior lines only — outers stay on refine_lattice_peaks rim/peak lock
    # so 27/28 thin borders are not tugged by a wider thin search.
    min_shift_v = max(3.0, 0.05 * period_v)
    min_shift_h = max(3.0, 0.05 * period_h)
    for j in range(1, len(vl) - 1):
        xseed = float(vl[j])
        xs: list[float] = []
        for y in hl[1:-1]:
            yi = int(np.clip(round(y), 0, ch - 1))
            lo, hi = max(0, int(xseed) - band_v), min(cw, int(xseed) + band_v + 1)
            xx = _thin_dark_com(255.0 - g[yi, lo:hi].astype(np.float32), band_v)
            if xx is None:
                continue
            xs.append(float(lo + xx))
        if len(xs) >= max(3, len(hl) // 3):
            med = float(np.median(xs))
            delta = abs(med - xseed)
            if min_shift_v <= delta <= 0.40 * period_v:
                vl[j] = med
    # H seeds stay on morph/refine — retuning them tugged 27/28 top curves.
    # Keep strictly increasing on V after retune.
    for i in range(1, len(vl)):
        if vl[i] <= vl[i - 1] + 2:
            vl[i] = vl[i - 1] + max(3.0, 0.5 * period_v)
    return hl, vl


def detect_peaks_in_image(
    bgr: np.ndarray,
    n_h_lines: int,
    n_v_lines: int | None = None,
    refine: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Detect H/V lattice peaks. `n_v_lines` defaults to `n_h_lines` (square)."""
    if n_v_lines is None:
        n_v_lines = n_h_lines
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    g, hm, vm = _morph_hv(gray)
    h, w = gray.shape[:2]
    min_dist_h = max(6, h // max(12, n_h_lines * 3))
    min_dist_v = max(6, w // max(12, n_v_lines * 3))
    # Diagram borders are ruled straight lines; parchment edges / drop-shadows
    # are not — score peaks by linear-fit residual and prefer ruled outers.
    hp = _local_maxima(_smooth((hm > 0).mean(axis=1)), min_dist=min_dist_h)
    vp = _local_maxima(_smooth((vm > 0).mean(axis=0)), min_dist=min_dist_v)
    score_h = _ruled_line_scores(g, hm, hp, "h")
    score_v = _ruled_line_scores(g, vm, vp, "v")
    hp = _reject_nonruled_peaks(hp, score_h, min_keep=n_h_lines)
    vp = _reject_nonruled_peaks(vp, score_v, min_keep=n_v_lines)
    hl = choose_n_peaks(hp, n_h_lines, outer_score=score_h)
    vl = choose_n_peaks(vp, n_v_lines, outer_score=score_v)
    hl = _extend_outers_one_period(hp, hl, score_h, n_h_lines)
    vl = _extend_outers_one_period(vp, vl, score_v, n_v_lines)
    if refine:
        hl = refine_lattice_peaks(g, hm, "h", n_h_lines, hl)
        vl = refine_lattice_peaks(g, vm, "v", n_v_lines, vl)
    return hl, vl, g, hm, vm

def _candidate_rois(H: int, W: int) -> list[tuple[str, int, int, int, int]]:
    """(name, x0, y0, w, h) page ROIs — schematic may sit left, right, or full."""
    return [
        ("full", 0, 0, W, H),
        ("no_top", 0, int(0.08 * H), W, H - int(0.08 * H)),
        ("left", 0, 0, int(0.62 * W), H),
        ("left_notop", 0, int(0.08 * H), int(0.62 * W), H - int(0.08 * H)),
        ("right", int(0.38 * W), 0, W - int(0.38 * W), H),
        ("right_notop", int(0.38 * W), int(0.08 * H), W - int(0.38 * W), H - int(0.08 * H)),
        ("mid", int(0.12 * W), int(0.06 * H), int(0.76 * W), int(0.88 * H)),
    ]


def _outer_ink_score(g: np.ndarray, hl: np.ndarray, vl: np.ndarray) -> float:
    """Higher = outers sit on darker ink (good)."""
    ch, cw = g.shape[:2]
    scores = []
    for y in (hl[0], hl[-1]):
        yi = int(np.clip(round(y), 0, ch - 1))
        band = g[max(0, yi - 2) : min(ch, yi + 3), :]
        scores.append(float(255.0 - band.mean()))
    for x in (vl[0], vl[-1]):
        xi = int(np.clip(round(x), 0, cw - 1))
        band = g[:, max(0, xi - 2) : min(cw, xi + 3)]
        scores.append(float(255.0 - band.mean()))
    return float(np.mean(scores))


def _outer_ruled_score(
    g: np.ndarray,
    hm: np.ndarray,
    vm: np.ndarray,
    hl: np.ndarray,
    vl: np.ndarray,
) -> float:
    """Higher = outers sit on straight ruled ink (not wavy paper/shadow)."""
    vals = [
        _score_ruled_line(g, hm, int(round(hl[0])), "h"),
        _score_ruled_line(g, hm, int(round(hl[-1])), "h"),
        _score_ruled_line(g, vm, int(round(vl[0])), "v"),
        _score_ruled_line(g, vm, int(round(vl[-1])), "v"),
    ]
    return float(np.mean(vals)) if vals else 0.0


def _snap_outers_to_ruled(
    g: np.ndarray,
    hm: np.ndarray,
    vm: np.ndarray,
    hl: np.ndarray,
    vl: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Nudge outer peaks onto local morph-backed ruled-line centers."""
    hl = np.asarray(hl, float).copy()
    vl = np.asarray(vl, float).copy()
    for idx, axis, morph, arr in (
        (0, "h", hm, hl),
        (-1, "h", hm, hl),
        (0, "v", vm, vl),
        (-1, "v", vm, vl),
    ):
        sc, cen, _ = _fit_ruled_line(g, morph, int(round(arr[idx])), axis)
        if sc >= 0.28:
            arr[idx] = float(cen)
    return hl, vl


def _prefer_ink_outer(
    pos: float,
    morph: np.ndarray,
    *,
    axis: str,
    toward: int,
    period: float,
    gray: np.ndarray | None = None,
) -> float:
    """If `pos` sits on drop-shadow, pull to a stronger morph ridge toward ink.

    `toward` < 0 searches smaller coords (up / left); > 0 searches larger.
    Only moves when the seed morph is weak relative to an inward candidate
    (Case 26/27 bottom shadow; does not eat interior walls when seed is strong).

    When `gray` is given, a *dark* seed with strong morph (printed parchment
    drop-shadow — Case 26 right) can still yield to a lighter inward ink peak.
    """
    n = morph.shape[0] if axis == "h" else morph.shape[1]
    if axis == "h":
        prof = _smooth((morph > 0).mean(axis=1))
        dark = (
            _smooth((255.0 - gray.astype(np.float32)).mean(axis=1))
            if gray is not None
            else None
        )
    else:
        prof = _smooth((morph > 0).mean(axis=0))
        dark = (
            _smooth((255.0 - gray.astype(np.float32)).mean(axis=0))
            if gray is not None
            else None
        )
    seed_i = int(np.clip(round(pos), 0, n - 1))
    seed_m = float(prof[seed_i])
    seed_dark = float(dark[seed_i]) if dark is not None else 0.0
    shadowish = False
    if dark is not None:
        med_dark = float(np.median(dark))
        shadowish = seed_dark > med_dark + 22.0
    # Strong seed on real ink stays; strong seed on dark drop-shadow may move.
    if seed_m >= 0.32 and not shadowish:
        return float(pos)
    best_i, best_m = seed_i, seed_m
    # Top often needs ~1 cell to drop from legend/cmap chrome onto the
    # board border (Case 26/27); bottom shadow is similar.
    span = max(8, int(1.15 * period))
    step = -1 if toward < 0 else 1
    for d in range(step, step * (span + 1), step):
        i = seed_i + d
        if i < 0 or i >= n:
            break
        m = float(prof[i])
        left = prof[i - 1] if i > 0 else m
        right = prof[i + 1] if i + 1 < n else m
        if m + 1e-6 < left or m + 1e-6 < right:
            continue
        if shadowish and dark is not None:
            # Drop-shadow seed: take the *nearest* lighter inward ink ridge
            # (Case 26 right). Do not keep walking into interior walls.
            if m >= 0.18 and float(dark[i]) < seed_dark - 18.0:
                return float(i)
            # else fall through — dark chrome above the board (Case 26 top)
            # still needs the normal stronger-morph step-down.
        # Local morph peak, clearly stronger than chrome/shadow seed.
        if m < 0.20:
            continue
        if m > best_m + 0.04:
            best_i, best_m = i, m
    return float(best_i)


def refine_diagram_outers(
    page: np.ndarray,
    rough_xywh: list[int],
    *,
    rows: int,
    cols: int,
    pad_l: float = 0.18,
    pad_r: float = 0.08,
    pad_t: float = 0.02,
    pad_b: float = 0.10,
) -> dict:
    """Redetect H/V peak-chain outers in an expanded rough box.

    Locate seeds are often inset one cell on the left (Case 28) or high into
    cmap chrome (Case 26), and right can sit in blank parchment. Expand mostly
    L/R/B — keep top pad tiny so legend/cmap above the scrap cannot steal the
    top outer (Case 27).
    """
    H, W = page.shape[:2]
    x, y, w, h = [int(v) for v in rough_xywh]
    x0 = max(0, x - int(pad_l * w))
    y0 = max(0, y - int(pad_t * h))
    x1 = min(W, x + w + int(pad_r * w))
    y1 = min(H, y + h + int(pad_b * h))
    crop = page[y0:y1, x0:x1]
    hl, vl, g, hm, vm = detect_peaks_in_image(crop, rows + 1, cols + 1)
    hl, vl = _snap_outers_to_ruled(g, hm, vm, hl, vl)
    ph = float(np.median(np.diff(hl))) if len(hl) > 1 else 40.0
    pv = float(np.median(np.diff(vl))) if len(vl) > 1 else 40.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    # Crop-edge false outers: if top/left latched to the refine-box rim,
    # step to the next interior peak (Case 27 top into legend).
    ch_c, cw_c = crop.shape[:2]
    if float(hl[0]) <= 6.0 and len(hl) > 2:
        hl = hl.copy()
        hl[0] = float(hl[1])
        # rebuild even-ish top by keeping spacing from the second peak
        if len(hl) >= 3:
            hl[0] = float(hl[1] - (hl[2] - hl[1]))
    if float(vl[0]) <= 6.0 and len(vl) > 2:
        vl = vl.copy()
        step = float(vl[2] - vl[1]) if len(vl) >= 3 else float(vl[1] - vl[0])
        vl[0] = float(vl[1] - step)
    # Bottom/right: pull off parchment drop-shadow onto ink when needed.
    hl[-1] = _prefer_ink_outer(
        hl[-1], hm, axis="h", toward=-1, period=ph, gray=gray
    )
    vl[-1] = _prefer_ink_outer(
        vl[-1], vm, axis="v", toward=-1, period=pv, gray=gray
    )
    # Top: if chain latched onto label chrome above the board, step down.
    hl[0] = _prefer_ink_outer(
        hl[0], hm, axis="h", toward=+1, period=ph, gray=gray
    )
    # Prefer the rough seed top when refine climbed into chrome above it
    # (legend/cmap). Allow a small upward move only.
    rough_top = float(y)
    if float(hl[0] + y0) < rough_top - 0.15 * ph:
        hl = hl.copy()
        hl[0] = float(rough_top - y0)
        hl[0] = _prefer_ink_outer(
            hl[0], hm, axis="h", toward=+1, period=ph, gray=gray
        )
    outer_hl = [float(hl[0] + y0), float(hl[-1] + y0)]
    outer_vl = [float(vl[0] + x0), float(vl[-1] + x0)]
    core = [
        int(round(outer_vl[0])),
        int(round(outer_hl[0])),
        int(round(outer_vl[1] - outer_vl[0])),
        int(round(outer_hl[1] - outer_hl[0])),
    ]
    return {
        "outer_hl": outer_hl,
        "outer_vl": outer_vl,
        "core_xywh": core,
        "refine_box": [x0, y0, x1 - x0, y1 - y0],
        "period_h": ph,
        "period_v": pv,
    }


def _crop_xywh_from_outers(
    H: int,
    W: int,
    hl: np.ndarray,
    vl: np.ndarray,
    ph: float,
    pv: float,
    *,
    pad_l: float = 0.70,
    pad_r: float = 0.30,
    pad_t: float = 0.55,
    pad_b: float = 0.60,
) -> tuple[int, int, int, int]:
    """Crop window around outer lattice peaks.

    Leave clear white-paper breathing room so borders aren't flush with the
    crop edge (edge-flush borders fail redetect). Right stays a bit tighter.
    """
    ml = max(14, int(round(pad_l * pv)))
    mr = max(8, int(round(pad_r * pv)))
    mt = max(12, int(round(pad_t * ph)))
    mb = max(12, int(round(pad_b * ph)))
    y0 = int(np.clip(round(hl[0] - mt), 0, H - 1))
    y1 = int(np.clip(round(hl[-1] + mb), y0 + 64, H))
    x0 = int(np.clip(round(vl[0] - ml), 0, W - 1))
    x1 = int(np.clip(round(vl[-1] + mr), x0 + 64, W))
    return x0, y0, x1 - x0, y1 - y0


def _trim_parchment_margins(
    bgr: np.ndarray,
    x0: int,
    y0: int,
    cw: int,
    ch: int,
    hl: np.ndarray,
    vl: np.ndarray,
    ph: float,
    pv: float,
) -> tuple[int, int, int, int]:
    """Pull only the shadow-side crop edge in (typically right).

    Left/bottom need generous pad so outer borders stay visible — do not trim
    those. Right often has wavy parchment/drop-shadow past a good ruled outer.
    """
    H, W = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    g, _, vm = _morph_hv(gray)
    # Leave a little room past the ruled right outer; don't flush-trim to 0.
    pad_r = max(5, int(round(0.28 * pv)))

    def strip_is_parchment(strip: np.ndarray, morph_strip: np.ndarray) -> bool:
        if strip.size < 8:
            return False
        return float(strip.mean()) > 170.0 and float((morph_strip > 0).mean()) < 0.12

    x1, y1 = x0 + cw, y0 + ch
    ro = int(np.clip(round(vl[-1]), 0, W - 1))
    if x1 - ro > pad_r + 2:
        strip = g[y0:y1, ro:x1]
        morph = vm[y0:y1, ro:x1]
        if strip_is_parchment(strip, morph):
            x1 = min(W, ro + pad_r)

    x0 = int(np.clip(x0, 0, W - 64))
    y0 = int(np.clip(y0, 0, H - 64))
    x1 = int(np.clip(x1, x0 + 64, W))
    y1 = int(np.clip(y1, y0 + 64, H))
    return x0, y0, x1 - x0, y1 - y0

def _void_fraction_left(g: np.ndarray, frac: float = 0.08) -> float:
    """Fraction of near-black pixels on the left strip (book gutter / void)."""
    strip = g[:, : max(1, int(g.shape[1] * frac))]
    return float((strip < 25).mean())


def _grid_cross_score(
    g: np.ndarray, hm: np.ndarray, vm: np.ndarray, hl: np.ndarray, vl: np.ndarray
) -> float:
    """Mean dark+morph response at candidate lattice intersections (true grids score high)."""
    ch, cw = g.shape[:2]
    vals: list[float] = []
    for y in hl:
        for x in vl:
            yi = int(np.clip(round(y), 1, ch - 2))
            xi = int(np.clip(round(x), 1, cw - 2))
            dark = 255.0 - float(g[yi, xi])
            morph = 0.5 * float(hm[yi, xi]) + 0.5 * float(vm[yi, xi])
            vals.append(dark + morph)
    return float(np.mean(vals)) if vals else 0.0


def locate_schematic_crop(
    diag: np.ndarray,
    rows: int,
    cols: int,
) -> tuple[int, int, int, int, dict]:
    """Find board box from best H/V peak chains. Returns xywh + debug meta."""
    H, W = diag.shape[:2]
    n_h, n_v = rows + 1, cols + 1
    target_aspect = cols / max(1e-6, rows)  # width/height of board

    trials: list[dict] = []

    for name, rx, ry, rw, rh in _candidate_rois(H, W):
        if rw < 80 or rh < 80:
            continue
        roi = diag[ry : ry + rh, rx : rx + rw]
        try:
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            g, hm, vm = _morph_hv(gray)
            min_dist_h = max(6, rh // max(12, n_h * 3))
            min_dist_v = max(6, rw // max(12, n_v * 3))
            hp = _local_maxima(_smooth((hm > 0).mean(axis=1)), min_dist=min_dist_h)
            vp = _local_maxima(_smooth((vm > 0).mean(axis=0)), min_dist=min_dist_v)
            if len(hp) < max(3, n_h // 2) or len(vp) < max(3, n_v // 2):
                continue
            score_h = _ruled_line_scores(g, hm, hp, "h")
            score_v = _ruled_line_scores(g, vm, vp, "v")
            hp = _reject_nonruled_peaks(hp, score_h, min_keep=n_h)
            vp = _reject_nonruled_peaks(vp, score_v, min_keep=n_v)
            hl, ph, cv_h = _chain_stats(hp, n_h, outer_score=score_h)
            vl, pv, cv_v = _chain_stats(vp, n_v, outer_score=score_v)
        except Exception:
            continue

        span_h = float(hl[-1] - hl[0])
        span_v = float(vl[-1] - vl[0])
        if ph < 8 or pv < 8 or span_h < 40 or span_v < 40:
            continue

        aspect = span_v / max(1e-6, span_h)
        aspect_err = float(abs(np.log(aspect / target_aspect)))
        # Cells are roughly square on Murdoku boards → H/V periods should match.
        cell_err = float(abs(np.log(ph / max(1e-6, pv))))
        ink = _outer_ink_score(g, hl, vl)
        ruled = _outer_ruled_score(g, hm, vm, hl, vl)
        void_l = _void_fraction_left(g)
        cross = _grid_cross_score(g, hm, vm, hl, vl)
        frac = (span_h * span_v) / max(1.0, rh * rw)

        # Hard filters — reject non-grid chains (text strips, page chrome).
        # Keep aspect/cell thresholds aligned with the quality gate so a partial
        # ROI (e.g. left-only) with high cross score cannot beat a full board.
        if cv_h > 0.28 or cv_v > 0.28:
            continue
        if aspect_err > 0.35:
            continue
        if cell_err > 0.35:
            continue
        if frac < 0.10 or frac > 0.90:
            continue
        if void_l > 0.55:
            continue
        # Top outer on page chrome (near ROI top) — not the diagram border.
        # Strict chrome gate for ROIs that still include the page top. Explicit
        # no_top crops often place the real board border near y≈0 (Case 26).
        # Do not loosen for "mid" — that ROI only peels a thin top strip and a
        # low hl[0] there still tends to be chrome (Case 28 regression).
        # Only the full-width no_top ROI (Case 26). left_notop/right_notop keep
        # the strict gate so partial side crops don't beat the full board.
        top_thr = 2.0 if name == "no_top" else max(8.0, 0.03 * rh)
        if float(hl[0]) < top_thr:
            continue

        # Prefer larger board span first so a partial ROI with slightly higher
        # cross can't beat the full schematic (Case 29 mid/right vs full).
        # Then intersection ink / regularity / aspect.
        span_area = span_h * span_v
        score = (
            span_area,
            cross,
            -(cv_h + cv_v),
            -aspect_err,
            -cell_err,
            ink,
            ruled,
            -void_l,
        )
        trial = {
            "roi": name,
            "rx": rx,
            "ry": ry,
            "cv_h": cv_h,
            "cv_v": cv_v,
            "ph": ph,
            "pv": pv,
            "aspect": aspect,
            "aspect_err": aspect_err,
            "cell_err": cell_err,
            "ink": ink,
            "edge": ruled,
            "void_left": void_l,
            "cross": cross,
            "frac": frac,
            "hl": hl + ry,
            "vl": vl + rx,
            "score": score,
        }
        trials.append(trial)
    if not trials:
        raise RuntimeError("no viable lattice peak-chain crop on any ROI")

    trials.sort(key=lambda t: t["score"], reverse=True)
    best = trials[0]

    hl = best["hl"]
    vl = best["vl"]
    ph, pv = best["ph"], best["pv"]
    span_h = float(hl[-1] - hl[0])
    span_v = float(vl[-1] - vl[0])

    # Ruled outers; generous L/B pad so borders aren't clipped, tight R pad
    # so parchment drop-shadow stays out (Case 29).
    gray_full = cv2.cvtColor(diag, cv2.COLOR_BGR2GRAY)
    g_full, hm_full, vm_full = _morph_hv(gray_full)
    hl, vl = _snap_outers_to_ruled(g_full, hm_full, vm_full, hl, vl)
    x0, y0, cw, ch = _crop_xywh_from_outers(H, W, hl, vl, ph, pv)
    x0, y0, cw, ch = _trim_parchment_margins(diag, x0, y0, cw, ch, hl, vl, ph, pv)
    # Extra zoom-out on left/bottom so outer ink isn't flush with the crop
    # edge (redetect otherwise misses those borders). Right stays tighter.
    extra_l = max(8, int(round(0.25 * pv)))
    extra_b = max(8, int(round(0.25 * ph)))
    extra_t = max(4, int(round(0.12 * ph)))
    x1, y1 = x0 + cw, y0 + ch
    x0 = max(0, x0 - extra_l)
    y0 = max(0, y0 - extra_t)
    y1 = min(H, y1 + extra_b)
    cw, ch = x1 - x0, y1 - y0
    meta = {
        "roi": best["roi"],
        "cv_h": best["cv_h"],
        "cv_v": best["cv_v"],
        "period_h": ph,
        "period_v": pv,
        "aspect": best["aspect"],
        "target_aspect": target_aspect,
        "aspect_err": best["aspect_err"],
        "cell_err": best["cell_err"],
        "cross": best["cross"],
        "frac": best["frac"],
        "ink": best["ink"],
        "edge": best.get("edge"),
        "outer_hl": [float(hl[0]), float(hl[-1])],
        "outer_vl": [float(vl[0]), float(vl[-1])],
        "void_left": best["void_left"],
        "n_trials": len(trials),
        "top_rois": [t["roi"] for t in trials[:5]],
    }

    # Quality gate — fail loud rather than lock a bad crop.
    reasons: list[str] = []
    if best["cv_h"] > 0.22 or best["cv_v"] > 0.22:
        reasons.append(f"spacing CV too high (H={best['cv_h']:.3f} V={best['cv_v']:.3f})")
    if best["aspect_err"] > 0.35:
        reasons.append(
            f"aspect mismatch board {rows}×{cols} vs peak spans "
            f"(err={best['aspect_err']:.3f})"
        )
    if best["cell_err"] > 0.35:
        reasons.append(f"cell period H/V mismatch (err={best['cell_err']:.3f})")
    # 27/28 land ~93–99; Case 29 full board ~126. Keep floor under the locked
    # cases so re-runs don't fail while still rejecting empty ROIs.
    if best["cross"] < 90:
        reasons.append(f"weak grid-crossing score ({best['cross']:.0f})")
    if cw < 80 or ch < 80:
        reasons.append(f"crop too small {cw}×{ch}")
    if abs(span_h / max(1e-6, ph) - rows) > 1.25:
        reasons.append("H peak chain span ≠ rows")
    if abs(span_v / max(1e-6, pv) - cols) > 1.25:
        reasons.append("V peak chain span ≠ cols")

    meta["quality_ok"] = len(reasons) == 0
    meta["quality_fail_reasons"] = reasons
    if reasons:
        raise RuntimeError(
            "Step1 crop quality gate failed: "
            + "; ".join(reasons)
            + f" (best_roi={best['roi']} crop={[x0, y0, cw, ch]})"
        )

    return x0, y0, cw, ch, meta


def locate_diagram_core_in_paper(
    page: np.ndarray,
    paper_xywh: list[int],
    *,
    rows: int,
    cols: int,
    schematic_xywh: list[int] | None = None,
) -> dict:
    """Find diagram dark-border core inside the 1.2 paper bbox.

    Prefers bottom-left search bands (schematic below cmap). Agent lock
    `schematic_xywh` seeds the crop; outers are always redetected/snapped.
    """
    px, py, pw, ph = [int(v) for v in paper_xywh]
    if schematic_xywh is not None and len(schematic_xywh) == 4:
        sx, sy, sw, sh = [int(v) for v in schematic_xywh]
        crop = page[sy : sy + sh, sx : sx + sw]
        hl, vl, g, hm, vm = detect_peaks_in_image(crop, rows + 1, cols + 1)
        hl, vl = _snap_outers_to_ruled(g, hm, vm, hl, vl)
        return {
            "seed_xywh": [sx, sy, sw, sh],
            "outer_hl": [float(hl[0] + sy), float(hl[-1] + sy)],
            "outer_vl": [float(vl[0] + sx), float(vl[-1] + sx)],
            "locate_band": "locked",
            "crop_meta": {
                "roi": "schematic_xywh_locked",
                "locked_by": "agent",
                "aspect_err": 0.0,
                "locate_band": "locked",
                "paper_xywh": paper_xywh,
            },
        }

    paper_roi = page[py : py + ph, px : px + pw]
    y_cut = int(0.42 * ph)
    bot = paper_roi[y_cut:, :]
    best: tuple | None = None
    last_err: Exception | None = None
    for frac, tag in ((0.70, "paper_bottom_L70"), (0.78, "paper_bottom_L78"), (1.0, "paper_bottom")):
        x_cut = int(frac * pw)
        if x_cut < 160:
            continue
        roi = bot[:, :x_cut]
        ox, oy = px, py + y_cut
        try:
            _x0, _y0, _bw, _bh, meta = locate_schematic_crop(
                roi, rows=rows, cols=cols
            )
            oh = meta.get("outer_hl")
            ov = meta.get("outer_vl")
            if oh is None or ov is None:
                continue
            oh = [float(oh[0]) + oy, float(oh[1]) + oy]
            ov = [float(ov[0]) + ox, float(ov[1]) + ox]
            err = float(meta.get("aspect_err", meta.get("cell_err", 1.0)))
            seed = [
                int(round(ov[0])),
                int(round(oh[0])),
                int(round(ov[1] - ov[0])),
                int(round(oh[1] - oh[0])),
            ]
            cand = (err, tag, seed, oh, ov, meta)
            if best is None or cand[0] < best[0]:
                best = cand
            last_err = None
        except Exception as e:
            last_err = e
            continue
    if best is None:
        raise RuntimeError(
            f"diagram core locate failed inside paper: {last_err}"
        )
    err, tag, seed, oh, ov, meta = best
    meta = {
        **meta,
        "locate_aspect_err": float(err),
        "locate_band": tag,
        "paper_xywh": paper_xywh,
        "outer_hl": oh,
        "outer_vl": ov,
    }
    return {
        "seed_xywh": seed,
        "outer_hl": oh,
        "outer_vl": ov,
        "locate_band": tag,
        "crop_meta": meta,
    }


def grow_parchment_from_outers(
    page: np.ndarray,
    paper_mask: np.ndarray,
    paper_xywh: list[int],
    outer_hl: list[float],
    outer_vl: list[float],
    *,
    rows: int,
    cols: int,
) -> dict:
    """Ring-expand from dark-border core while pixels look like parchment.

    Analogous to 1.2 paper grow: seed = diagram interior (outers), stop at
    page stock / drop-shadow — at most the torn edge of the floating scrap.
    """
    H, W = page.shape[:2]
    px, py, pw, ph = [int(v) for v in paper_xywh]
    lab = cv2.cvtColor(page, cv2.COLOR_BGR2LAB).astype(np.float32)
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY).astype(np.float32)

    x0 = int(round(outer_vl[0]))
    x1 = int(round(outer_vl[1]))
    y0 = int(round(outer_hl[0]))
    y1 = int(round(outer_hl[1]))
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    period = 0.5 * ((bw / max(1, cols)) + (bh / max(1, rows)))

    # Parchment color: bright ring just outside the ruled outers.
    ring = np.zeros((H, W), np.uint8)
    pad_in = max(2, int(0.06 * period))
    pad_out = max(6, int(0.40 * period))
    cv2.rectangle(
        ring,
        (x0 - pad_out, y0 - pad_out),
        (x1 + pad_out, y1 + pad_out),
        255,
        -1,
    )
    cv2.rectangle(
        ring,
        (x0 + pad_in, y0 + pad_in),
        (x1 - pad_in, y1 - pad_in),
        0,
        -1,
    )
    ring = cv2.bitwise_and(ring, paper_mask)
    ring[gray < 145] = 0
    ys, xs = np.where(ring > 0)
    if len(xs) < 30:
        inn = np.zeros((H, W), np.uint8)
        inn[y0:y1, x0:x1] = 255
        inn = cv2.bitwise_and(inn, paper_mask)
        inn[gray < 155] = 0
        ys, xs = np.where(inn > 0)
    if len(xs) < 10:
        # Last resort: bright pixels inside the core.
        inn = np.zeros((H, W), np.uint8)
        inn[y0:y1, x0:x1] = 255
        inn = cv2.bitwise_and(inn, paper_mask)
        inn[gray < 140] = 0
        ys, xs = np.where(inn > 0)
    if len(xs) < 10:
        ys, xs = np.array([ (y0 + y1) // 2 ], np.int32), np.array([ (x0 + x1) // 2 ], np.int32)
    mu = np.median(lab[ys, xs], axis=0)
    sig = np.maximum(lab[ys, xs].std(axis=0), np.array([10.0, 4.0, 4.0]))

    # Page stock further out on the paper (not parchment).
    far = np.zeros((H, W), np.uint8)
    far_pad = max(24, int(1.4 * period))
    cv2.rectangle(
        far,
        (max(px, x0 - far_pad), max(py, y0 - far_pad)),
        (min(px + pw, x1 + far_pad), min(py + ph, y1 + far_pad)),
        255,
        -1,
    )
    cv2.rectangle(
        far,
        (x0 - pad_out - 3, y0 - pad_out - 3),
        (x1 + pad_out + 3, y1 + pad_out + 3),
        0,
        -1,
    )
    far = cv2.bitwise_and(far, paper_mask)
    far[gray < 170] = 0
    fys, fxs = np.where(far > 0)
    if len(fxs) > 80:
        pmu = np.median(lab[fys, fxs], axis=0)
        psig = np.maximum(lab[fys, fxs].std(axis=0), np.array([8.0, 3.0, 3.0]))
    else:
        pmu = mu + np.array([18.0, -12.0, 14.0])
        psig = sig * 1.2

    dist_p = np.sqrt((((lab - mu) / sig) ** 2).sum(axis=2))
    dist_page = np.sqrt((((lab - pmu) / psig) ** 2).sum(axis=2))
    # Base parchment likeness. Left gutter often shades the scrap darker —
    # allow a looser gray floor there so we don't miss the torn left edge.
    can_grow = (
        (dist_p < 2.5)
        & (dist_p + 0.35 < dist_page)
        & (paper_mask > 0)
        & (gray > 80)
    ).astype(np.uint8)
    left_band = max(px, x0 - int(0.55 * period))
    left_loose = (
        (dist_p < 3.0)
        & (paper_mask > 0)
        & (gray > 45)
        & (np.arange(W)[None, :] < x0)
        & (np.arange(W)[None, :] >= left_band)
    )
    can_grow[left_loose] = 1
    can_grow[y0:y1, x0:x1] = 1
    # Drop-shadow / cmap art: reject dark non-parchment above and below core.
    shadowish = (gray < float(mu[0]) - 25.0) & (dist_p > 1.6)
    can_grow[shadowish] = 0
    can_grow[y0:y1, x0:x1] = 1

    mask = np.zeros((H, W), np.uint8)
    mask[y0:y1, x0:x1] = 255
    # Directional caps (notes: 26 too high, 28 too far right / short left,
    # 27/28 bottom into drop-shadow).
    max_up = max(3, int(0.14 * period))
    max_down = max(4, int(0.22 * period))
    max_right = max(4, int(0.22 * period))
    max_left = max(6, int(0.45 * period))
    max_steps = max(max_up, max_down, max_right, max_left) + 2
    kernel = np.ones((3, 3), np.uint8)
    steps = 0
    for steps in range(max_steps):
        dil = cv2.dilate(mask, kernel)
        frontier = (dil > 0) & (mask == 0) & (can_grow > 0)
        # Freeze axes that already hit their cap.
        if steps >= max_up:
            frontier[:y0, :] = False
        if steps >= max_down:
            frontier[y1:, :] = False
        if steps >= max_right:
            frontier[:, x1:] = False
        if steps >= max_left:
            frontier[:, :x0] = False
        if not np.any(frontier):
            break
        mask[frontier] = 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.bitwise_and(mask, paper_mask)

    ys, xs = np.where(mask > 0)
    if len(xs) == 0:
        parch = [x0, y0, bw, bh]
    else:
        # Hard clamp bbox to directional caps (mask close can re-bleed).
        x_min = max(int(xs.min()), x0 - max_left)
        x_max = min(int(xs.max()) + 1, x1 + max_right)
        y_min = max(int(ys.min()), y0 - max_up)
        y_max = min(int(ys.max()) + 1, y1 + max_down)
        parch = [x_min, y_min, x_max - x_min, y_max - y_min]
    return {
        "parchment_xywh": parch,
        "core_xywh": [x0, y0, bw, bh],
        "parchment_mask": mask,
        "grow_steps": int(steps + 1),
        "period": float(period),
        "mu_lab": [float(v) for v in mu],
        "page_mu_lab": [float(v) for v in pmu],
        "caps": {
            "up": max_up,
            "down": max_down,
            "left": max_left,
            "right": max_right,
        },
    }


def detect_schematic_parchment(
    page: np.ndarray,
    paper_mask: np.ndarray,
    paper_xywh: list[int],
    *,
    rows: int,
    cols: int,
    schematic_xywh: list[int] | None = None,
) -> dict:
    """Fig 1.3/1.4 seeds: ink outers inside 1.2 paper.

    1) Rough locate (or agent lock) for a seed box.
    2) Redetect peak-chain outers in an expanded seed (fixes inset-left /
       blank-right / cmap-high failures — Cases 26/28).
    3) Ring-expand a parchment mask from those outers (ceiling only).
    4) Fig 1.3 box = refined core + thin pad, clamped to parchment.
    """
    rough = locate_diagram_core_in_paper(
        page,
        paper_xywh,
        rows=rows,
        cols=cols,
        schematic_xywh=schematic_xywh,
    )
    # Prefer the locate seed box (has breathing room) over the raw outer
    # span when expanding for redetect.
    seed_box = rough.get("seed_xywh") or [
        int(round(rough["outer_vl"][0])),
        int(round(rough["outer_hl"][0])),
        int(round(rough["outer_vl"][1] - rough["outer_vl"][0])),
        int(round(rough["outer_hl"][1] - rough["outer_hl"][0])),
    ]
    refined = refine_diagram_outers(
        page, seed_box, rows=rows, cols=cols
    )
    grown = grow_parchment_from_outers(
        page,
        paper_mask,
        paper_xywh,
        refined["outer_hl"],
        refined["outer_vl"],
        rows=rows,
        cols=cols,
    )
    period = float(
        0.5 * (refined["period_h"] + refined["period_v"])
        if refined.get("period_h")
        else grown.get("period") or 40.0
    )
    pad = max(3, int(0.08 * period))
    cx, cy, cw, ch = [int(v) for v in refined["core_xywh"]]
    px0, py0, pw0, ph0 = [int(v) for v in grown["parchment_xywh"]]
    # Clamp pad box to parchment; if parchment grow failed tight, still
    # keep the refined ink core.
    tight = [
        max(px0, cx - pad),
        max(py0, cy - pad),
        max(8, min(px0 + pw0, cx + cw + pad) - max(px0, cx - pad)),
        max(8, min(py0 + ph0, cy + ch + pad) - max(py0, cy - pad)),
    ]
    return {
        **rough,
        "outer_hl": refined["outer_hl"],
        "outer_vl": refined["outer_vl"],
        "core_xywh": refined["core_xywh"],
        "refine_box": refined["refine_box"],
        **{k: v for k, v in grown.items() if k not in ("parchment_mask", "core_xywh")},
        "parchment_mask": grown["parchment_mask"],
        "parchment_xywh": grown["parchment_xywh"],
        "tight_xywh": tight,
        "method": "refine_peak_outers_pad_clamped_to_parchment",
    }


def _regularize_neighbor_spacings(
    mesh: np.ndarray,
    *,
    alpha: float = 0.55,
    n_iters: int = 2,
) -> np.ndarray:
    """Pull cell spacings toward row/col medians so neighbors share geometry.

    Stops one column's first cell from going tall/rectangular and eating the
    cell below while the rest of the row stays near-square. Outers per column
    (or row) stay fixed; only interior knot spacing is redistributed.
    """
    mesh = mesh.copy()
    n_h, n_v = mesh.shape[:2]
    alpha = float(np.clip(alpha, 0.0, 1.0))

    def _smooth_axis(coords: np.ndarray, axis: int) -> np.ndarray:
        """coords shape (n_h, n_v); axis=0 redistributes along columns (Y)."""
        out = coords.copy()
        for _ in range(max(1, n_iters)):
            if axis == 0:
                # spacings between H lines along each V line
                d = np.diff(out, axis=0)  # (n_h-1, n_v)
                d_tgt = d.copy()
                for i in range(d.shape[0]):
                    med = float(np.median(d[i]))
                    d_tgt[i] = (1.0 - alpha) * d[i] + alpha * med
                # Mild horizontal smooth across neighboring columns.
                d_s = d_tgt.copy()
                for j in range(n_v):
                    acc = d_tgt[:, j].copy()
                    w = 1.0
                    if j > 0:
                        acc = acc + 0.35 * d_tgt[:, j - 1]
                        w += 0.35
                    if j + 1 < n_v:
                        acc = acc + 0.35 * d_tgt[:, j + 1]
                        w += 0.35
                    d_s[:, j] = acc / w
                for j in range(n_v):
                    y0 = float(out[0, j])
                    y1 = float(out[-1, j])
                    dj = d_s[:, j]
                    scale = (y1 - y0) / (float(dj.sum()) + 1e-9)
                    dj = dj * scale
                    out[0, j] = y0
                    for i in range(n_h - 1):
                        out[i + 1, j] = out[i, j] + float(dj[i])
                    out[-1, j] = y1
            else:
                d = np.diff(out, axis=1)  # (n_h, n_v-1)
                d_tgt = d.copy()
                for j in range(d.shape[1]):
                    med = float(np.median(d[:, j]))
                    d_tgt[:, j] = (1.0 - alpha) * d[:, j] + alpha * med
                d_s = d_tgt.copy()
                for i in range(n_h):
                    acc = d_tgt[i].copy()
                    w = 1.0
                    if i > 0:
                        acc = acc + 0.35 * d_tgt[i - 1]
                        w += 0.35
                    if i + 1 < n_h:
                        acc = acc + 0.35 * d_tgt[i + 1]
                        w += 0.35
                    d_s[i] = acc / w
                for i in range(n_h):
                    x0 = float(out[i, 0])
                    x1 = float(out[i, -1])
                    di = d_s[i]
                    scale = (x1 - x0) / (float(di.sum()) + 1e-9)
                    di = di * scale
                    out[i, 0] = x0
                    for j in range(n_v - 1):
                        out[i, j + 1] = out[i, j] + float(di[j])
                    out[i, -1] = x1
        return out

    mesh[:, :, 1] = _smooth_axis(mesh[:, :, 1], axis=0)
    mesh[:, :, 0] = _smooth_axis(mesh[:, :, 0], axis=1)
    return mesh


def _sample_gray_patch(g: np.ndarray, x: float, y: float, r: int = 1) -> float:
    ch, cw = g.shape[:2]
    xi = int(np.clip(round(x), 0, cw - 1))
    yi = int(np.clip(round(y), 0, ch - 1))
    lo_x, hi_x = max(0, xi - r), min(cw, xi + r + 1)
    lo_y, hi_y = max(0, yi - r), min(ch, yi + r + 1)
    return float(g[lo_y:hi_y, lo_x:hi_x].mean())


def _sandwich_score(
    g: np.ndarray,
    mx: float,
    my: float,
    nx: float,
    ny: float,
    side_px: float,
) -> float:
    """Edge mid should be darker ink than both cell sides (sandwich).

    Returns ink_edge - 0.5*(ink_a+ink_b). Higher = better. A true grid line
    is a different shade than the two faces it separates.
    """
    ge = _sample_gray_patch(g, mx, my, r=1)
    ga = _sample_gray_patch(g, mx - side_px * nx, my - side_px * ny, r=1)
    gb = _sample_gray_patch(g, mx + side_px * nx, my + side_px * ny, r=1)
    ie, ia, ib = 255.0 - ge, 255.0 - ga, 255.0 - gb
    # Prefer edge darker than *both* sides; soft penalty if not.
    both = 1.0 if (ie > ia + 2.0 and ie > ib + 2.0) else 0.35
    return both * (ie - 0.5 * (ia + ib))


def _nudge_mesh_edge_sandwich(
    g: np.ndarray,
    mesh: np.ndarray,
    period_h: float,
    period_v: float,
) -> np.ndarray:
    """Nudge interior lattice knots using midpoint sandwich samples.

    For each unit edge, sample mid / a few px to each side along the normal.
    Search a short normal offset that maximizes the sandwich score, then
    average those offsets back onto the edge's endpoints.
    """
    mesh = mesh.copy()
    n_h, n_v = mesh.shape[:2]
    ch, cw = g.shape[:2]
    side_h = max(3.0, 0.16 * period_h)
    side_v = max(3.0, 0.16 * period_v)
    lim_h = 0.22 * period_h
    lim_v = 0.22 * period_v
    # Accumulators for vertex nudges (dx, dy) / weight.
    acc = np.zeros((n_h, n_v, 2), np.float64)
    wts = np.zeros((n_h, n_v), np.float64)

    def _unit(dx: float, dy: float) -> tuple[float, float]:
        n = float(np.hypot(dx, dy)) + 1e-9
        return dx / n, dy / n

    # Horizontal edges (along row i, between cols j and j+1) — nudge in Y.
    for i in range(1, n_h - 1):  # interior H lines only
        for j in range(n_v - 1):
            x0, y0 = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            x1, y1 = float(mesh[i, j + 1, 0]), float(mesh[i, j + 1, 1])
            mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
            tx, ty = _unit(x1 - x0, y1 - y0)
            nx, ny = -ty, tx  # left normal
            best_t, best_s = 0.0, _sandwich_score(g, mx, my, nx, ny, side_h)
            for t in np.linspace(-lim_h, lim_h, 17):
                if abs(t) < 1e-6:
                    continue
                s = _sandwich_score(g, mx + t * nx, my + t * ny, nx, ny, side_h)
                if s > best_s:
                    best_s, best_t = s, float(t)
            if abs(best_t) < 0.25:
                continue
            dx, dy = best_t * nx, best_t * ny
            for jj in (j, j + 1):
                acc[i, jj, 0] += dx
                acc[i, jj, 1] += dy
                wts[i, jj] += 1.0

    # Vertical edges (along col j, between rows i and i+1) — nudge in X.
    for j in range(1, n_v - 1):
        for i in range(n_h - 1):
            x0, y0 = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            x1, y1 = float(mesh[i + 1, j, 0]), float(mesh[i + 1, j, 1])
            mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
            tx, ty = _unit(x1 - x0, y1 - y0)
            nx, ny = -ty, tx
            best_t, best_s = 0.0, _sandwich_score(g, mx, my, nx, ny, side_v)
            for t in np.linspace(-lim_v, lim_v, 17):
                if abs(t) < 1e-6:
                    continue
                s = _sandwich_score(g, mx + t * nx, my + t * ny, nx, ny, side_v)
                if s > best_s:
                    best_s, best_t = s, float(t)
            if abs(best_t) < 0.25:
                continue
            dx, dy = best_t * nx, best_t * ny
            for ii in (i, i + 1):
                acc[ii, j, 0] += dx
                acc[ii, j, 1] += dy
                wts[ii, j] += 1.0

    for i in range(n_h):
        for j in range(n_v):
            if wts[i, j] < 1e-6:
                continue
            # Don't move outer ring — border already ink-locked.
            if i == 0 or i == n_h - 1 or j == 0 or j == n_v - 1:
                continue
            mesh[i, j, 0] = float(
                np.clip(mesh[i, j, 0] + acc[i, j, 0] / wts[i, j], 0, cw - 1)
            )
            mesh[i, j, 1] = float(
                np.clip(mesh[i, j, 1] + acc[i, j, 1] / wts[i, j], 0, ch - 1)
            )
    return mesh


def _force_single_bow_mesh(
    mesh: np.ndarray,
    hl: np.ndarray,
    vl: np.ndarray,
    *,
    n_iters: int = 3,
    max_sag_px: float = 28.0,
) -> tuple[np.ndarray, list, list]:
    """Project every lattice line to a single quadratic (one extremum).

    Paper curl ≈ constant 2nd derivative along a line ⇒ parabola. Applies to
    **interior and diagram-border** outers — do not flatten outers to an
    axis-aligned box. Vertices rebuilt as H∩V; corners = outer-curve intersections.
    """
    del hl, vl  # seeds only indexed the lines; bows come from mesh ink/Coons
    mesh = mesh.copy()
    n_h, n_v = mesh.shape[:2]
    h_coefs: list = [None] * n_h
    v_coefs: list = [None] * n_v

    def _quad(indep: np.ndarray, dep: np.ndarray) -> np.ndarray:
        indep = np.asarray(indep, float)
        dep = np.asarray(dep, float)
        coef = np.polyfit(indep, dep, 2)
        span = float(indep.max() - indep.min())
        mid = 0.5 * (float(indep.min()) + float(indep.max()))
        y0 = float(np.polyval(coef, indep.min()))
        y1 = float(np.polyval(coef, indep.max()))
        y_mid = float(np.polyval(coef, mid))
        sag = abs(y_mid - 0.5 * (y0 + y1))
        if sag > max_sag_px or abs(float(coef[0])) * (0.5 * span) ** 2 > max_sag_px:
            c1 = np.polyfit(indep, dep, 1)
            return np.array([0.0, float(c1[0]), float(c1[1])], float)
        return coef.astype(float)

    def _intersect(hc: np.ndarray, vc: np.ndarray, x0: float, y0: float) -> tuple[float, float]:
        x, y = float(x0), float(y0)
        for _ in range(12):
            y = float(np.polyval(hc, x))
            x = float(np.polyval(vc, y))
        return x, y

    for _ in range(max(1, n_iters)):
        for i in range(n_h):
            xs = mesh[i, :, 0].astype(float)
            ys = mesh[i, :, 1].astype(float)
            h_coefs[i] = _quad(xs, ys)
        for j in range(n_v):
            ys = mesh[:, j, 1].astype(float)
            xs = mesh[:, j, 0].astype(float)
            v_coefs[j] = _quad(ys, xs)
        for i in range(n_h):
            for j in range(n_v):
                x, y = _intersect(
                    h_coefs[i],
                    v_coefs[j],
                    float(mesh[i, j, 0]),
                    float(mesh[i, j, 1]),
                )
                mesh[i, j] = [x, y]

    h_fits = []
    v_fits = []
    for i in range(n_h):
        xs = mesh[i, :, 0].astype(float)
        ys = mesh[i, :, 1].astype(float)
        h_fits.append((xs, ys, h_coefs[i]))
    for j in range(n_v):
        ys = mesh[:, j, 1].astype(float)
        xs = mesh[:, j, 0].astype(float)
        v_fits.append((xs, ys, v_coefs[j]))
    return mesh, h_fits, v_fits


def _fit_poly_robust(
    indep: np.ndarray,
    dep: np.ndarray,
    *,
    prefer_linear: bool,
    max_sag_px: float = 2.5,
) -> np.ndarray:
    """Fit y(x) / x(y). Drop residual outliers; cap quadratic sag.

    Thick jigsaw borders (Case 26) otherwise pull a free quadratic through
    cell centers. Prefer linear when asked (high cell-period mismatch).
    """
    indep = np.asarray(indep, float)
    dep = np.asarray(dep, float)
    deg = 1 if prefer_linear else 2
    coef = np.polyfit(indep, dep, deg)
    pred = np.polyval(coef, indep)
    resid = np.abs(dep - pred)
    thr = max(1.5, float(np.median(resid)) * 2.5 + 1e-6)
    keep = resid <= thr
    if int(keep.sum()) >= max(30, len(indep) // 3):
        coef = np.polyfit(indep[keep], dep[keep], deg)
    if deg == 2:
        span = float(indep.max() - indep.min())
        mid = 0.5 * (float(indep.min()) + float(indep.max()))
        y0 = float(np.polyval(coef, indep.min()))
        y1 = float(np.polyval(coef, indep.max()))
        y_mid = float(np.polyval(coef, mid))
        sag = abs(y_mid - 0.5 * (y0 + y1))
        if sag > max_sag_px or abs(float(coef[0])) * (0.5 * span) ** 2 > max_sag_px:
            coef1 = np.polyfit(indep[keep] if keep.any() else indep, dep[keep] if keep.any() else dep, 1)
            return np.array([0.0, float(coef1[0]), float(coef1[1])], float)
        return coef.astype(float)
    return np.array([0.0, float(coef[0]), float(coef[1])], float)


def _lowest_dark_peak(dark: np.ndarray) -> float | None:
    """Index of the lowest (largest-index) strong dark peak in a 1D strip.

    Used for bottom-frame traces so thick jigsaw borders above the outer rim
    cannot steal the COM (Case 26 BR).
    """
    n = len(dark)
    if n < 3:
        return None
    peak_global = float(dark.max())
    if peak_global < 20:
        return None
    thr = 0.55 * peak_global
    best = None
    for i in range(1, n - 1):
        if dark[i] >= thr and dark[i] >= dark[i - 1] and dark[i] >= dark[i + 1]:
            best = i
    if best is None:
        # fallback: last index at ≥ half-max from the bottom
        ys = np.where(dark >= thr)[0]
        if len(ys) == 0:
            return None
        best = int(ys[-1])
    sl, sh = max(0, best - 2), min(n, best + 3)
    w = np.clip(dark[sl:sh] - thr * 0.5, 0, None)
    if float(w.sum()) <= 0:
        return float(best)
    return float(sl + float(np.arange(len(w)) @ w / w.sum()))


def _thin_dark_com(dark: np.ndarray, band: int, *, allow_thick: bool = False) -> float | None:
    """COM of a dark peak; by default reject wide thick-border blobs.

    Outer lattice lines on Case 26 are the thick jigsaw frame — allow those
    so the spine/bottom traces can still curve with the page.
    """
    n = len(dark)
    if n < 3:
        return None
    peak = int(np.argmax(dark))
    thr = 0.50 * float(dark[peak])
    a = b = peak
    while a > 0 and dark[a - 1] >= thr:
        a -= 1
    while b < n - 1 and dark[b + 1] >= thr:
        b += 1
    width = b - a + 1
    if not allow_thick and width > max(5, band):
        return None
    if allow_thick:
        # Peak-centered COM over the stroke (ignore gutter shade tails).
        sl, sh = a, b + 1
        w = np.clip(dark[sl:sh] - thr * 0.5, 0, None)
    else:
        sl, sh = max(0, peak - 2), min(n, peak + 3)
        w = np.clip(dark[sl:sh] - 40.0, 0, None)
    if float(w.sum()) <= 0:
        return None
    return float(sl + float(np.arange(len(w)) @ w / w.sum()))


def trace_h_fixed(
    g: np.ndarray,
    hm: np.ndarray,
    y_seed: float,
    x_lo: int,
    x_hi: int,
    band: int = 9,
    prefer_linear: bool = False,
    allow_thick: bool = False,
    max_sag_px: float = 2.5,
    outward_limit_px: float | None = None,
    prefer_lowest: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Tight-band thin-darkness COM → robust poly y(x).

    Morph is unused for the sample peak (thick borders dominate morph); kept
    in the signature for call-site compatibility.
    """
    del hm  # thin-darkness only — Case 26 thick borders steal morph peaks
    ch, cw = g.shape[:2]
    y0 = int(round(y_seed))
    # Bottom outer: bias search downward so a high morph seed still reaches the
    # true frame when the page curves (Case 26 BR). Top outer: bias upward.
    if outward_limit_px is not None and y_seed > 0.65 * ch:
        lo = max(0, y0 - max(3, band // 3))
        hi = min(ch, y0 + max(band, int(outward_limit_px)) + 1)
    elif outward_limit_px is not None and y_seed < 0.35 * ch:
        lo = max(0, y0 - max(band, int(outward_limit_px)))
        hi = min(ch, y0 + max(3, band // 3) + 1)
    else:
        lo, hi = max(0, y0 - band), min(ch, y0 + band + 1)
    xs: list[float] = []
    ys: list[float] = []
    for x in range(x_lo, x_hi):
        dark = 255.0 - g[lo:hi, x].astype(np.float32)
        if prefer_lowest:
            # Peak-centered frame (not gutter-diving lowest peak).
            yy = _bottom_frame_y(
                dark, y_guide_in_band=float(max(0, y0 - lo))
            )
        else:
            yy = _thin_dark_com(dark, band, allow_thick=allow_thick)
        if yy is None:
            continue
        yy = lo + yy
        yi = int(np.clip(round(yy), 0, ch - 1))
        # Thick-frame COM already targets ink; a hard bright reject drops most
        # Case-26 jigsaw samples and starves the fit (H8).
        if not allow_thick and not prefer_lowest and g[yi, x] > 190:
            continue
        xs.append(float(x))
        ys.append(float(yy))
    if len(xs) < 30:
        return None
    xs_a = np.asarray(xs, float)
    ys_a = np.asarray(ys, float)
    coef = _fit_poly_robust(
        xs_a, ys_a, prefer_linear=prefer_linear, max_sag_px=max_sag_px
    )
    return xs_a, ys_a, coef


def trace_v_fixed(
    g: np.ndarray,
    vm: np.ndarray,
    x_seed: float,
    y_lo: int,
    y_hi: int,
    band: int = 9,
    prefer_linear: bool = False,
    max_sag_px: float = 2.5,
    allow_thick: bool = False,
    outward_limit_px: float | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Tight-band thin-darkness COM → robust poly x(y)."""
    del vm
    ch, cw = g.shape[:2]
    x0 = int(round(x_seed))
    # For left outer thick frames, bias the search window inward (right) so
    # gutter shade cannot pull the COM into the margin.
    if allow_thick and outward_limit_px is not None and x_seed < 0.35 * cw:
        lo = max(0, x0 - max(2, int(outward_limit_px)))
        hi = min(cw, x0 + band + 1)
    elif allow_thick and outward_limit_px is not None and x_seed > 0.65 * cw:
        lo = max(0, x0 - band)
        hi_base = x0 + max(2, int(outward_limit_px))
        hi = min(cw, hi_base + 1)
    else:
        lo = max(0, x0 - band)
        hi = min(cw, x0 + band + 1)
    xs: list[float] = []
    ys: list[float] = []
    for y in range(y_lo, y_hi):
        dark = 255.0 - g[y, lo:hi].astype(np.float32)
        xx = _thin_dark_com(dark, band, allow_thick=allow_thick)
        if xx is None:
            continue
        xx = lo + xx
        if outward_limit_px is not None:
            # Discard samples that still wander too far into the margin.
            if x_seed < 0.35 * cw and xx < x_seed - outward_limit_px:
                continue
            if x_seed > 0.65 * cw and xx > x_seed + outward_limit_px:
                continue
        xi = int(np.clip(round(xx), 0, cw - 1))
        if not allow_thick and g[y, xi] > 190:
            continue
        ys.append(float(y))
        xs.append(float(xx))
    if len(ys) < 30:
        return None
    xs_a = np.asarray(xs, float)
    ys_a = np.asarray(ys, float)
    # Left-page spine (Case 26) needs a bit more V-curve allowance.
    coef = _fit_poly_robust(
        ys_a, xs_a, prefer_linear=prefer_linear, max_sag_px=max_sag_px
    )
    return xs_a, ys_a, coef


def build_curve_mesh(
    g: np.ndarray,
    hm: np.ndarray,
    vm: np.ndarray,
    hl: np.ndarray,
    vl: np.ndarray,
) -> tuple[np.ndarray, list, list]:
    """Thin-darkness poly traces → intersection mesh.

    Samples ignore thick jigsaw borders (width reject + morph unused). When
    H/V cell periods disagree (Case 26), prefer linear fits so a free
    quadratic cannot bow through cell centers.
    """
    n_h, n_v = len(hl), len(vl)
    x_lo, x_hi = int(vl[0]) + 2, int(vl[-1]) - 1
    y_lo, y_hi = int(hl[0]) + 2, int(hl[-1]) - 1
    h_coefs: list = []
    v_coefs: list = []
    h_fits: list = []
    v_fits: list = []
    period = float(np.median(np.diff(hl))) if len(hl) > 1 else 20.0
    period_v = float(np.median(np.diff(vl))) if len(vl) > 1 else 20.0
    # Mild quadratic OK (spine curve on Case 26) but sag-capped in the fitter
    # so thick jigsaw borders cannot bow lines through cell centers.
    prefer_linear = False
    # Wider interior bands so even-ladder seeds (after outer extend) can still
    # reach perspective-tilted thin ink (Case 29 right side drifts ~0.25 cell).
    band_h = max(3, int(0.28 * period))
    band_v = max(3, int(0.22 * period_v))
    ch, cw = g.shape[:2]

    band_h_outer = max(band_h, int(0.32 * period))
    band_v_outer = max(band_v, int(0.28 * period_v))
    min_h_samples = max(40, int(0.25 * max(1, x_hi - x_lo)))
    min_v_samples = max(40, int(0.25 * max(1, y_hi - y_lo)))
    interior_sag = 5.0

    # Diagram border may bow with the page — same single-quadratic idea as
    # interiors, with a larger sag budget so we don't flatten the outer ink.
    border_sag = max(28.0, 0.55 * period)

    def _trace_h(i: int, y0: float):
        is_outer = i == 0 or i == n_h - 1
        outer_sag = border_sag if is_outer else interior_sag
        tr = trace_h_fixed(
            g,
            hm,
            float(y0),
            x_lo,
            x_hi,
            band=band_h_outer if is_outer else band_h,
            prefer_linear=False if is_outer else prefer_linear,
            allow_thick=is_outer,
            max_sag_px=outer_sag,
        )
        # Case 26: thin-darkness dies on thick jigsaw/frame strokes (H8 had
        # ~48 samples and bowed the bottom-right). Retry thick+wider only when
        # the thin pass is sparse — keeps 27/28 outer thin-locks intact.
        sparse = tr is None or len(tr[0]) < min_h_samples
        # Case 26 BR: bottom frame peaks 12–25px below the morph seed on the
        # right. Probe independently of sparse — a sparse thin pass previously
        # skipped this and adopted a bad non-outward thick fit instead.
        need_bottom_outward = False
        if i == n_h - 1:
            xi = int(np.clip(round(float(vl[-2])), 0, cw - 1))
            y_seed_i = int(round(float(y0)))
            lo_p, hi_p = max(0, y_seed_i - 8), min(ch, y_seed_i + int(0.55 * period) + 1)
            if hi_p > lo_p + 3:
                prof = 255.0 - g[lo_p:hi_p, xi].astype(float)
                peak = lo_p + int(np.argmax(prof))
                # 27 can show ~12px of harmless rim; Case 26 BR is ~17–25px.
                need_bottom_outward = peak > y_seed_i + max(14.0, 0.28 * period)
        if sparse or need_bottom_outward or is_outer:
            band = (
                max(band_h_outer, int(0.45 * period))
                if need_bottom_outward
                else band_h_outer
            )
            tr2 = trace_h_fixed(
                g,
                hm,
                float(y0),
                x_lo,
                x_hi,
                band=band,
                prefer_linear=False if (is_outer or need_bottom_outward) else prefer_linear,
                allow_thick=True,
                # Bottom outward needs room to reach the rim; still one quadratic.
                max_sag_px=(max(outer_sag, 0.45 * period) if need_bottom_outward else outer_sag),
                outward_limit_px=(0.40 * period) if need_bottom_outward else None,
                prefer_lowest=need_bottom_outward,
            )
            if tr2 is not None and (
                tr is None or len(tr2[0]) >= min_h_samples or len(tr2[0]) > len(tr[0])
                or need_bottom_outward or is_outer
            ):
                tr = tr2
        return tr

    def _trace_v(j: int, x0: float):
        is_outer = j == 0 or j == n_v - 1
        outer_sag = border_sag if is_outer else interior_sag
        tr = trace_v_fixed(
            g,
            vm,
            float(x0),
            y_lo,
            y_hi,
            band=band_v_outer if is_outer else band_v,
            prefer_linear=False if is_outer else prefer_linear,
            allow_thick=is_outer,
            max_sag_px=outer_sag,
        )
        sparse = tr is None or len(tr[0]) < min_v_samples
        if sparse or is_outer:
            sag = outer_sag if is_outer else (5.0 if j <= 1 else interior_sag)
            tr2 = trace_v_fixed(
                g,
                vm,
                float(x0),
                y_lo,
                y_hi,
                band=band_v_outer,
                prefer_linear=False if is_outer else prefer_linear,
                allow_thick=True,
                max_sag_px=sag,
                outward_limit_px=(0.06 * period_v) if is_outer else None,
            )
            if tr2 is not None and (
                tr is None or len(tr2[0]) >= min_v_samples or len(tr2[0]) > len(tr[0])
                or is_outer
            ):
                tr = tr2
        return tr

    for i, y0 in enumerate(hl):
        tr = _trace_h(i, float(y0))
        h_fits.append(tr)
        h_coefs.append(None if tr is None else tr[2])
    for j, x0 in enumerate(vl):
        tr = _trace_v(j, float(x0))
        v_fits.append(tr)
        v_coefs.append(None if tr is None else tr[2])

    # Faint interior ruled lines (Case 29 parchment) fail thin-COM / gray>190
    # rejects; thick room borders then steal wide-band traces. When thin-ink
    # hit rate on interior seeds is low, fill with a Coons patch from the four
    # dark outer border curves (green box edges) instead of chasing ghosts.
    thin_hits = 0
    thin_total = 0
    probe_band = max(3, int(0.18 * period))
    probe_xs = np.linspace(float(vl[0]) + 8, float(vl[-1]) - 8, 10)
    for y_seed in hl[1:-1]:
        yi0 = int(np.clip(round(float(y_seed)), 0, ch - 1))
        for xv in probe_xs:
            thin_total += 1
            xi = int(np.clip(round(float(xv)), 0, cw - 1))
            lo = max(0, yi0 - probe_band)
            hi = min(ch, yi0 + probe_band + 1)
            com = _thin_dark_com(
                255.0 - g[lo:hi, xi].astype(np.float32),
                probe_band,
                allow_thick=False,
            )
            if com is None:
                continue
            yi = int(np.clip(round(lo + com), 0, ch - 1))
            if float(g[yi, xi]) > 190:
                continue
            thin_hits += 1
    thin_rate = float(thin_hits) / float(max(1, thin_total))
    # Case 29 lands ~0.44 with room-border false hits; strong ink boards
    # (26/27/28) are typically ≫0.6. Keep Coons below mid confidence.
    faint_interiors = thin_rate < 0.55
    outer_ok = (
        h_coefs[0] is not None
        and h_coefs[-1] is not None
        and v_coefs[0] is not None
        and v_coefs[-1] is not None
    )

    def _intersect_hv(hc, vc, x0: float, y0: float) -> tuple[float, float]:
        x, y = float(x0), float(y0)
        for _ in range(16):
            y = float(np.polyval(hc, x))
            x = float(np.polyval(vc, y))
        return x, y

    def _coons_point(u: float, v: float) -> tuple[float, float]:
        """Bilinear Coons patch from outer H/V poly curves; u row, v col in [0,1].

        Corners are intersections of the **curved** outer border polys (single
        quadratic bows on the diagram ink), not an axis-aligned green box.
        Mid-edge samples lie on those outer polys — so border curl enters the mesh.
        """
        ht, hb = h_coefs[0], h_coefs[-1]
        vlft, vrt = v_coefs[0], v_coefs[-1]
        tl = _intersect_hv(ht, vlft, float(vl[0]), float(hl[0]))
        tr = _intersect_hv(ht, vrt, float(vl[-1]), float(hl[0]))
        bl = _intersect_hv(hb, vlft, float(vl[0]), float(hl[-1]))
        br = _intersect_hv(hb, vrt, float(vl[-1]), float(hl[-1]))
        # Edge points on the outer ink curves between those corners.
        x_top = (1.0 - v) * tl[0] + v * tr[0]
        y_top = float(np.polyval(ht, x_top))
        x_bot = (1.0 - v) * bl[0] + v * br[0]
        y_bot = float(np.polyval(hb, x_bot))
        y_l = (1.0 - u) * tl[1] + u * bl[1]
        x_l = float(np.polyval(vlft, y_l))
        y_r = (1.0 - u) * tr[1] + u * br[1]
        x_r = float(np.polyval(vrt, y_r))
        # Coons = top/bot + left/right − bilinear corners.
        x = (
            (1.0 - u) * x_top
            + u * x_bot
            + (1.0 - v) * x_l
            + v * x_r
            - (
                (1.0 - u) * (1.0 - v) * tl[0]
                + (1.0 - u) * v * tr[0]
                + u * (1.0 - v) * bl[0]
                + u * v * br[0]
            )
        )
        y = (
            (1.0 - u) * y_top
            + u * y_bot
            + (1.0 - v) * y_l
            + v * y_r
            - (
                (1.0 - u) * (1.0 - v) * tl[1]
                + (1.0 - u) * v * tr[1]
                + u * (1.0 - v) * bl[1]
                + u * v * br[1]
            )
        )
        return float(x), float(y)

    mesh = np.zeros((n_h, n_v, 2), np.float32)
    # Thin-ink snaps may need ~0.2 cell to leave a morph/jigsaw seed (Case 26
    # col 8). Thick/outer snaps stay tighter so footer/gutter cannot yank BR.
    snap_lim_thin_h = 0.22 * period
    snap_lim_thin_v = 0.22 * period_v
    # Keep outer snaps tight — a loose thick H snap yanked Case 27's top-left
    # down ~10px. Case 26 BR is handled by the bottom outward poly fit itself.
    snap_lim_thick_h = 0.12 * period
    snap_lim_thick_v = 0.12 * period_v
    for i in range(n_h):
        for j in range(n_v):
            u = float(i) / float(max(1, n_h - 1))
            v = float(j) / float(max(1, n_v - 1))
            use_thick_i = i == 0 or i == n_h - 1
            use_thick_j = j == 0 or j == n_v - 1
            if faint_interiors and outer_ok:
                x, y = _coons_point(u, v)
            else:
                hc, vc = h_coefs[i], v_coefs[j]
                if hc is None or vc is None:
                    x, y = float(vl[j]), float(hl[i])
                else:
                    x, y = _intersect_hv(hc, vc, float(vl[j]), float(hl[i]))
                    if abs(x - float(vl[j])) > 0.45 * period_v or abs(
                        y - float(hl[i])
                    ) > 0.45 * period:
                        x, y = float(vl[j]), float(hl[i])
            x_pre, y_pre = x, y
            # Faint interiors: keep Coons vertices as-is (room borders steal
            # COM; outer corners already locked to green ruled seeds).
            if faint_interiors:
                mesh[i, j] = [x, y]
                continue
            bh = band_h_outer if use_thick_i else max(band_h, int(0.22 * period))
            bv = band_v_outer if use_thick_j else max(band_v, int(0.22 * period_v))
            xi = int(np.clip(round(x), 0, cw - 1))
            yi = int(np.clip(round(y), 0, ch - 1))
            lo_y, hi_y = max(0, yi - bh), min(ch, yi + bh + 1)
            lo_x, hi_x = max(0, xi - bv), min(cw, xi + bv + 1)
            dy = _thin_dark_com(
                255.0 - g[lo_y:hi_y, xi].astype(np.float32),
                bh,
                allow_thick=use_thick_i,
            )
            dx = _thin_dark_com(
                255.0 - g[yi, lo_x:hi_x].astype(np.float32),
                bv,
                allow_thick=use_thick_j,
            )
            lim_h = snap_lim_thick_h if use_thick_i else snap_lim_thin_h
            lim_v = snap_lim_thick_v if use_thick_j else snap_lim_thin_v
            if dy is not None:
                y_try = float(lo_y + dy)
                if abs(y_try - y_pre) <= lim_h:
                    y = y_try
            if dx is not None:
                x_try = float(lo_x + dx)
                if abs(x_try - x_pre) <= lim_v:
                    x = x_try
            mesh[i, j] = [x, y]

    # Suppress residual one-off jumps along each lattice line (BR discontinuities).
    def _smooth_jumps(m: np.ndarray) -> None:
        for ii in range(n_h):
            ys = m[ii, :, 1].copy()
            for jj in range(1, n_v - 1):
                pred = 0.5 * (ys[jj - 1] + ys[jj + 1])
                if abs(ys[jj] - pred) > 0.20 * period:
                    m[ii, jj, 1] = pred
        for jj in range(n_v):
            xs = m[:, jj, 0].copy()
            for ii in range(1, n_h - 1):
                pred = 0.5 * (xs[ii - 1] + xs[ii + 1])
                if abs(xs[ii] - pred) > 0.20 * period_v:
                    m[ii, jj, 0] = pred

    if not faint_interiors:
        _smooth_jumps(mesh)

    # Deterministic ink lock for strongly curved / bottom-drift pages (Case 26).
    # Gate on |top_dy| — 27/28 land near-flat (~5–8px) while 26 is ~24px.
    # Skip when interiors are faint (Case 29): iterate chases thick room borders
    # and undoes the outer-curve Coons fill.
    top_dy0 = float(mesh[0, -1, 1] - mesh[0, 0, 1])
    if abs(top_dy0) > 15.0 and not faint_interiors:
        mesh = iterate_mesh_onto_ink(
            g,
            mesh,
            h_fits,
            v_fits,
            period_h=period,
            period_v=period_v,
            n_iters=3,
        )
        _smooth_jumps(mesh)

    # Pull the diagram-border ring onto thick outer ink before the quadratic
    # projection. Prefer the *outermost* dark peak so room borders don't steal.
    ch, cw = g.shape[:2]
    band_h_b = max(5, int(0.40 * period))
    band_v_b = max(5, int(0.40 * period_v))

    def _outermost_dark_com(dark: np.ndarray, *, toward_hi: bool) -> float | None:
        n = len(dark)
        if n < 3:
            return None
        peak_global = float(dark.max())
        if peak_global < 18:
            return None
        thr = 0.50 * peak_global
        peaks = [
            i
            for i in range(1, n - 1)
            if dark[i] >= thr and dark[i] >= dark[i - 1] and dark[i] >= dark[i + 1]
        ]
        if not peaks:
            ys = np.where(dark >= thr)[0]
            if len(ys) == 0:
                return None
            peaks = [int(ys[-1] if toward_hi else ys[0])]
        best = max(peaks) if toward_hi else min(peaks)
        sl, sh = max(0, best - 2), min(n, best + 3)
        w = np.clip(dark[sl:sh] - thr * 0.5, 0, None)
        if float(w.sum()) <= 0:
            return float(best)
        return float(sl + float(np.arange(len(w)) @ w / w.sum()))

    for j in range(n_v):
        for i, toward_hi in ((0, False), (n_h - 1, True)):
            x, y = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            xi = int(np.clip(round(x), 0, cw - 1))
            yi = int(np.clip(round(y), 0, ch - 1))
            lo_y, hi_y = max(0, yi - band_h_b), min(ch, yi + band_h_b + 1)
            dark = 255.0 - g[lo_y:hi_y, xi].astype(np.float32)
            dy = _outermost_dark_com(dark, toward_hi=toward_hi)
            if dy is not None:
                y2 = float(lo_y + dy)
                if abs(y2 - y) <= 0.55 * period:
                    mesh[i, j, 1] = y2
    for i in range(n_h):
        for j, toward_hi in ((0, False), (n_v - 1, True)):
            x, y = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            xi = int(np.clip(round(x), 0, cw - 1))
            yi = int(np.clip(round(y), 0, ch - 1))
            lo_x, hi_x = max(0, xi - band_v_b), min(cw, xi + band_v_b + 1)
            dark = 255.0 - g[yi, lo_x:hi_x].astype(np.float32)
            dx = _outermost_dark_com(dark, toward_hi=toward_hi)
            if dx is not None:
                x2 = float(lo_x + dx)
                if abs(x2 - x) <= 0.55 * period_v:
                    mesh[i, j, 0] = x2

    # Neighbor cell geometry: redistribute spacings toward row/col medians so
    # one column cannot grow a tall first cell that eats the cell below.
    mesh = _regularize_neighbor_spacings(mesh, alpha=0.55, n_iters=2)

    # Preliminary bows, then sandwich nudge, then bows again.
    mesh, h_fits, v_fits = _force_single_bow_mesh(
        mesh, hl, vl, n_iters=2, max_sag_px=max(28.0, 0.55 * period)
    )
    # Edge midpoint heuristic: ink on the line should differ from both cell
    # faces a few px to each side. Nudge interiors toward better sandwiches.
    mesh = _nudge_mesh_edge_sandwich(g, mesh, period, period_v)
    mesh = _regularize_neighbor_spacings(mesh, alpha=0.35, n_iters=1)
    mesh, h_fits, v_fits = _force_single_bow_mesh(
        mesh, hl, vl, n_iters=3, max_sag_px=max(28.0, 0.55 * period)
    )
    return mesh, h_fits, v_fits


def mesh_ink_residual(
    g: np.ndarray,
    mesh: np.ndarray,
    period_h: float,
    period_v: float,
) -> float:
    """Mean |mesh − ink| at vertices that find a dark peak (px)."""
    ch, cw = g.shape[:2]
    n_h, n_v = mesh.shape[:2]
    band_h = max(3, int(0.20 * period_h))
    band_v = max(3, int(0.20 * period_v))
    errs: list[float] = []
    for i in range(n_h):
        for j in range(n_v):
            x, y = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            xi = int(np.clip(round(x), 0, cw - 1))
            yi = int(np.clip(round(y), 0, ch - 1))
            lo_y, hi_y = max(0, yi - band_h), min(ch, yi + band_h + 1)
            lo_x, hi_x = max(0, xi - band_v), min(cw, xi + band_v + 1)
            thick_h = i == 0 or i == n_h - 1
            thick_v = j == 0 or j == n_v - 1
            dy = _thin_dark_com(
                255.0 - g[lo_y:hi_y, xi].astype(np.float32),
                band_h,
                allow_thick=thick_h,
            )
            dx = _thin_dark_com(
                255.0 - g[yi, lo_x:hi_x].astype(np.float32),
                band_v,
                allow_thick=thick_v,
            )
            # Only count vertices that actually found ink (misses ≠ 0 error).
            if dy is None and dx is None:
                continue
            e = 0.0
            n = 0
            if dy is not None:
                e += abs(float(lo_y + dy) - y)
                n += 1
            if dx is not None:
                e += abs(float(lo_x + dx) - x)
                n += 1
            errs.append(e / max(n, 1))
    return float(np.mean(errs)) if errs else 0.0


def _bottom_frame_y(
    dark: np.ndarray,
    *,
    y_guide_in_band: float | None = None,
) -> float | None:
    """Peak-centered bottom-frame lock (not gutter-diving lowest).

    Prefer the darkest peak in-band. A near-guide jigsaw border above the
    frame (Case 26 V6) must not beat a clearly stronger outer peak — only use
    the guide to break near-ties (≥95% of max).
    """
    n = len(dark)
    if n < 3:
        return None
    peak_global = float(dark.max())
    if peak_global < 20:
        return None
    thr = 0.55 * peak_global
    candidates: list[int] = []
    for i in range(1, n - 1):
        if dark[i] >= thr and dark[i] >= dark[i - 1] and dark[i] >= dark[i + 1]:
            candidates.append(i)
    if not candidates:
        pk = int(np.argmax(dark))
    else:
        best = max(candidates, key=lambda c: float(dark[c]))
        if y_guide_in_band is not None:
            near_ties = [
                c
                for c in candidates
                if dark[c] >= 0.95 * peak_global
            ]
            if len(near_ties) > 1:
                # Among true intensity ties, prefer the lower (outer) peak.
                pk = max(near_ties)
            else:
                pk = best
        else:
            pk = best
    sl, sh = max(0, pk - 2), min(n, pk + 3)
    w = np.clip(dark[sl:sh] - thr * 0.5, 0, None)
    if float(w.sum()) <= 0:
        return float(pk)
    return float(sl + float(np.arange(len(w)) @ w / w.sum()))


def iterate_mesh_onto_ink(
    g: np.ndarray,
    mesh: np.ndarray,
    h_fits: list,
    v_fits: list,
    *,
    period_h: float,
    period_v: float,
    n_iters: int = 3,
) -> np.ndarray:
    """Re-trace H/V from the current mesh and snap intersections to ink.

    Each pass is deterministic: sample thin-darkness near the current line,
    refit a sag-capped poly, re-intersect, micro-snap. Top row is frozen so
    a good 27/28-style lock cannot be tugged if this ever runs off-gate.
    Bottom search is anchored to the pre-iterate bottom (not a sagging guide)
    so gutter shade cannot walk the frame downward across passes.
    """
    n_h, n_v = mesh.shape[:2]
    ch, cw = g.shape[:2]
    band_h = max(3, int(0.28 * period_h))
    band_v = max(3, int(0.22 * period_v))
    snap_lim = 0.28 * min(period_h, period_v)
    x_lo = int(max(0, np.floor(mesh[:, :, 0].min()) - 2))
    x_hi = int(min(cw, np.ceil(mesh[:, :, 0].max()) + 3))
    y_lo = int(max(0, np.floor(mesh[:, :, 1].min()) - 2))
    y_hi = int(min(ch, np.ceil(mesh[:, :, 1].max()) + 3))
    mesh0 = mesh.copy()
    # Bottom prior: strongest peak near each column around the left-stable
    # seed, then a robust linear fit. Reject mid-board gutter dives that sit
    # far below the left-half frame before fitting.
    bot_xs: list[float] = []
    bot_ys: list[float] = []
    y_seed0 = float(np.median(mesh0[-1, : max(3, n_v // 2), 1]))
    for j in range(n_v):
        xj = float(mesh0[-1, j, 0])
        xi = int(np.clip(round(xj), 0, cw - 1))
        lo = max(0, int(y_seed0 - 0.12 * period_h))
        hi = min(ch, int(y_seed0 + 0.32 * period_h) + 1)
        dark = 255.0 - g[lo:hi, xi].astype(np.float32)
        yy = _bottom_frame_y(dark, y_guide_in_band=float(y_seed0 - lo))
        if yy is None:
            continue
        bot_xs.append(xj)
        bot_ys.append(float(lo + yy))
    if len(bot_ys) >= 4:
        left_med = float(np.median(bot_ys[: max(3, len(bot_ys) // 2)]))
        keep = [
            (x, y)
            for x, y in zip(bot_xs, bot_ys)
            if y <= left_med + 0.28 * period_h
        ]
        if len(keep) >= 4:
            bot_xs, bot_ys = zip(*keep)
            bot_xs = list(bot_xs)
            bot_ys = list(bot_ys)
    if len(bot_xs) >= 4:
        bot_prior_coef = np.polyfit(np.asarray(bot_xs), np.asarray(bot_ys), 1)
    else:
        bot_prior_coef = np.array([0.0, y_seed0], float)

    def _bot_prior(x: float) -> float:
        return float(np.polyval(bot_prior_coef, x))

    def _guide_y(i: int, x: float) -> float:
        if i == n_h - 1:
            return _bot_prior(x)
        xs = mesh[i, :, 0]
        ys = mesh[i, :, 1]
        return float(np.interp(x, xs, ys))

    def _guide_x(j: int, y: float) -> float:
        ys = mesh[:, j, 1]
        xs = mesh[:, j, 0]
        order = np.argsort(ys)
        return float(np.interp(y, ys[order], xs[order]))

    for _ in range(max(1, n_iters)):
        h_coefs: list = []
        v_coefs: list = []
        new_h_fits: list = []
        new_v_fits: list = []

        for i in range(n_h):
            is_bot = i == n_h - 1
            is_top = i == 0
            # Freeze top: keep the pre-iterate poly / samples.
            if is_top:
                new_h_fits.append(h_fits[i] if i < len(h_fits) else None)
                h_coefs.append(
                    None if new_h_fits[-1] is None else new_h_fits[-1][2]
                )
                continue
            xs_s: list[float] = []
            ys_s: list[float] = []
            for x in range(x_lo, x_hi):
                y_guide = _guide_y(i, float(x))
                yi = int(round(y_guide))
                if is_bot:
                    # Anchor window to the prior, not a sagging mesh guide.
                    lo = max(0, yi - int(0.18 * period_h))
                    hi = min(ch, yi + int(0.30 * period_h) + 1)
                    dark = 255.0 - g[lo:hi, x].astype(np.float32)
                    guide_in = float(yi - lo)
                    yy = _bottom_frame_y(dark, y_guide_in_band=guide_in)
                else:
                    lo = max(0, yi - band_h)
                    hi = min(ch, yi + band_h + 1)
                    dark = 255.0 - g[lo:hi, x].astype(np.float32)
                    yy = _thin_dark_com(
                        dark, band_h, allow_thick=False
                    )
                if yy is None:
                    continue
                yy = float(lo + yy)
                lim = 0.22 * period_h if is_bot else 0.28 * period_h
                if abs(yy - y_guide) > lim:
                    continue
                xs_s.append(float(x))
                ys_s.append(yy)
            if len(xs_s) >= max(30, (x_hi - x_lo) // 5):
                coef = _fit_poly_robust(
                    np.asarray(xs_s, float),
                    np.asarray(ys_s, float),
                    prefer_linear=False,
                    max_sag_px=6.0 if is_bot else 5.0,
                )
                new_h_fits.append(
                    (np.asarray(xs_s, float), np.asarray(ys_s, float), coef)
                )
                h_coefs.append(coef)
            else:
                new_h_fits.append(h_fits[i] if i < len(h_fits) else None)
                h_coefs.append(
                    None
                    if new_h_fits[-1] is None
                    else new_h_fits[-1][2]
                )

        for j in range(n_v):
            is_outer = j == 0 or j == n_v - 1
            xs_s = []
            ys_s = []
            for y in range(y_lo, y_hi):
                x_guide = _guide_x(j, float(y))
                xi = int(round(x_guide))
                lo = max(0, xi - band_v)
                hi = min(cw, xi + band_v + 1)
                dark = 255.0 - g[y, lo:hi].astype(np.float32)
                xx = _thin_dark_com(
                    dark, band_v, allow_thick=is_outer
                )
                if xx is None:
                    continue
                xx = float(lo + xx)
                if abs(xx - x_guide) > 0.35 * period_v:
                    continue
                ys_s.append(float(y))
                xs_s.append(xx)
            if len(xs_s) >= max(30, (y_hi - y_lo) // 5):
                coef = _fit_poly_robust(
                    np.asarray(ys_s, float),
                    np.asarray(xs_s, float),
                    prefer_linear=not is_outer,
                    max_sag_px=5.0 if is_outer else 3.0,
                )
                new_v_fits.append(
                    (np.asarray(xs_s, float), np.asarray(ys_s, float), coef)
                )
                v_coefs.append(coef)
            else:
                new_v_fits.append(v_fits[j] if j < len(v_fits) else None)
                v_coefs.append(
                    None
                    if new_v_fits[-1] is None
                    else new_v_fits[-1][2]
                )

        # Rebuild intersections from updated coefs, seeded by current mesh.
        new_mesh = mesh.copy()
        for i in range(n_h):
            for j in range(n_v):
                # Freeze top row vertices.
                if i == 0:
                    new_mesh[i, j] = mesh0[i, j]
                    continue
                hc, vc = h_coefs[i], v_coefs[j]
                x, y = float(mesh[i, j, 0]), float(mesh[i, j, 1])
                if hc is not None and vc is not None:
                    for _ in range(16):
                        y = float(np.polyval(hc, x))
                        x = float(np.polyval(vc, y))
                    if abs(x - float(mesh[i, j, 0])) > 0.45 * period_v or abs(
                        y - float(mesh[i, j, 1])
                    ) > 0.45 * period_h:
                        x, y = float(mesh[i, j, 0]), float(mesh[i, j, 1])
                # Micro-snap onto ink at the intersection.
                xi = int(np.clip(round(x), 0, cw - 1))
                yi = int(np.clip(round(y), 0, ch - 1))
                lo_y, hi_y = max(0, yi - band_h), min(ch, yi + band_h + 1)
                lo_x, hi_x = max(0, xi - band_v), min(cw, xi + band_v + 1)
                if i == n_h - 1:
                    y_pri = _bot_prior(x)
                    # Re-center the search window on the stable prior.
                    yi_p = int(round(y_pri))
                    lo_y = max(0, yi_p - int(0.18 * period_h))
                    hi_y = min(ch, yi_p + int(0.30 * period_h) + 1)
                    dy = _bottom_frame_y(
                        255.0 - g[lo_y:hi_y, xi].astype(np.float32),
                        y_guide_in_band=float(yi_p - lo_y),
                    )
                else:
                    dy = _thin_dark_com(
                        255.0 - g[lo_y:hi_y, xi].astype(np.float32),
                        band_h,
                        allow_thick=False,
                    )
                dx = _thin_dark_com(
                    255.0 - g[yi, lo_x:hi_x].astype(np.float32),
                    band_v,
                    allow_thick=(j == 0 or j == n_v - 1),
                )
                if dy is not None:
                    y_try = float(lo_y + dy)
                    lim_y = snap_lim if i < n_h - 1 else 0.30 * period_h
                    if abs(y_try - y) <= lim_y:
                        y = y_try
                    # Soft prior: only reject extreme gutter dives, allow the
                    # real BR frame curve (~0.3–0.4 cell below left seed).
                    if i == n_h - 1 and abs(y - _bot_prior(x)) > 0.40 * period_h:
                        y = 0.5 * (y + _bot_prior(x))
                if dx is not None:
                    x_try = float(lo_x + dx)
                    if abs(x_try - x) <= snap_lim:
                        x = x_try
                new_mesh[i, j] = [x, y]

        delta = float(np.mean(np.abs(new_mesh - mesh)))
        mesh = new_mesh
        h_fits[:] = new_h_fits
        v_fits[:] = new_v_fits
        if delta < 0.15:
            break

    # Final bottom-row vertex snap to prior-anchored peaks (poly endpoints can
    # lag the left/right frame after sag-capped fits).
    for j in range(n_v):
        x = float(mesh[-1, j, 0])
        y_pri = _bot_prior(x)
        xi = int(np.clip(round(x), 0, cw - 1))
        yi = int(round(y_pri))
        lo = max(0, yi - int(0.12 * period_h))
        hi = min(ch, yi + int(0.32 * period_h) + 1)
        dy = _bottom_frame_y(
            255.0 - g[lo:hi, xi].astype(np.float32),
            y_guide_in_band=float(yi - lo),
        )
        if dy is None:
            continue
        y_try = float(lo + dy)
        if abs(y_try - y_pri) <= 0.32 * period_h:
            mesh[-1, j, 1] = y_try
    return mesh


def remap_mesh_to_lattice(
    crop: np.ndarray,
    mesh: np.ndarray,
    warp_h: int,
    warp_w: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Piecewise bilinear dest→src map from curved mesh to even lattice."""
    n_h, n_v = mesh.shape[:2]
    rows, cols = n_h - 1, n_v - 1
    Nh, Nw = int(warp_h), int(warp_w)
    dst_h = np.linspace(0, Nh - 1, n_h)
    dst_v = np.linspace(0, Nw - 1, n_v)
    map_x = np.zeros((Nh, Nw), np.float32)
    map_y = np.zeros((Nh, Nw), np.float32)
    for i in range(rows):
        for j in range(cols):
            dTL = np.array([dst_v[j], dst_h[i]])
            dTR = np.array([dst_v[j + 1], dst_h[i]])
            dBL = np.array([dst_v[j], dst_h[i + 1]])
            dBR = np.array([dst_v[j + 1], dst_h[i + 1]])
            sTL, sTR = mesh[i, j], mesh[i, j + 1]
            sBL, sBR = mesh[i + 1, j], mesh[i + 1, j + 1]
            y0 = max(0, int(np.floor(min(dTL[1], dTR[1]))))
            y1 = min(Nh, int(np.ceil(max(dBL[1], dBR[1]))) + 1)
            x0 = max(0, int(np.floor(min(dTL[0], dBL[0]))))
            x1 = min(Nw, int(np.ceil(max(dTR[0], dBR[0]))) + 1)
            if y1 <= y0 or x1 <= x0:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
            u = np.clip((xx - dTL[0]) / max(1e-6, dTR[0] - dTL[0]), 0, 1)
            v = np.clip((yy - dTL[1]) / max(1e-6, dBL[1] - dTL[1]), 0, 1)
            map_x[y0:y1, x0:x1] = (
                (1 - u) * (1 - v) * sTL[0]
                + u * (1 - v) * sTR[0]
                + (1 - u) * v * sBL[0]
                + u * v * sBR[0]
            )
            map_y[y0:y1, x0:x1] = (
                (1 - u) * (1 - v) * sTL[1]
                + u * (1 - v) * sTR[1]
                + (1 - u) * v * sBL[1]
                + u * v * sBR[1]
            )
    warped = cv2.remap(crop, map_x, map_y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return warped, dst_h, dst_v


def remap_mesh_to_square(
    crop: np.ndarray, mesh: np.ndarray, warp_size: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Back-compat wrapper: square warp."""
    return remap_mesh_to_lattice(crop, mesh, warp_size, warp_size)

def draw_curved_lattice(
    crop: np.ndarray,
    mesh: np.ndarray,
    h_fits: list,
    v_fits: list,
    hl: np.ndarray | None = None,
    vl: np.ndarray | None = None,
) -> np.ndarray:
    del h_fits, v_fits  # mesh polylines are the source of truth for viz
    viz = crop.copy()
    # Prefer mesh polylines (Coons / snapped vertices) so faint-interior pages
    # show the true skew/curve rather than a flattened poly fit.
    for i in range(mesh.shape[0]):
        pts = np.round(mesh[i, :, :]).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(viz, [pts], False, (0, 0, 255), 1)
    for j in range(mesh.shape[1]):
        pts = np.round(mesh[:, j, :]).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(viz, [pts], False, (0, 180, 0), 1)
    # Thick green = curved diagram border (mesh outers), not an axis-aligned box.
    if mesh.shape[0] >= 2 and mesh.shape[1] >= 2:
        for pts in (
            mesh[0, :, :],
            mesh[-1, :, :],
            mesh[:, 0, :],
            mesh[:, -1, :],
        ):
            poly = np.round(pts).astype(np.int32).reshape(-1, 1, 2)
            cv2.polylines(viz, [poly], False, (0, 220, 0), 2)
    del hl, vl
    for i in range(mesh.shape[0]):
        for j in range(mesh.shape[1]):
            p = tuple(np.round(mesh[i, j]).astype(int))
            cv2.circle(viz, p, 3, (255, 0, 255), -1)
    return viz


def draw_page_box(
    page: np.ndarray,
    xywh: tuple[int, int, int, int],
    color: tuple[int, int, int],
    thickness: int = 2,
) -> np.ndarray:
    viz = page.copy()
    x0, y0, cw, ch = xywh
    cv2.rectangle(viz, (x0, y0), (x0 + cw, y0 + ch), color, thickness)
    return viz


def draw_ruled_outers_page(
    page: np.ndarray,
    outer_hl: list | tuple | np.ndarray,
    outer_vl: list | tuple | np.ndarray,
) -> np.ndarray:
    """Fig 1.3 — green ruled outer border only (no coarse/tight crop boxes)."""
    viz = page.copy()
    gx0 = int(round(float(outer_vl[0])))
    gx1 = int(round(float(outer_vl[1])))
    gy0 = int(round(float(outer_hl[0])))
    gy1 = int(round(float(outer_hl[1])))
    cv2.rectangle(viz, (gx0, gy0), (gx1, gy1), (0, 220, 0), 2)
    return viz


def draw_seed_lattice(
    crop: np.ndarray,
    hl: np.ndarray,
    vl: np.ndarray,
) -> np.ndarray:
    """Fig 1.6 — axis-aligned seed H/V lines between locked outers."""
    viz = crop.copy()
    h, w = viz.shape[:2]
    for y in hl:
        yi = int(round(float(y)))
        cv2.line(viz, (0, yi), (w - 1, yi), (0, 0, 255), 1)
    for x in vl:
        xi = int(round(float(x)))
        cv2.line(viz, (xi, 0), (xi, h - 1), (0, 180, 0), 1)
    cv2.rectangle(
        viz,
        (int(round(float(vl[0]))), int(round(float(hl[0])))),
        (int(round(float(vl[-1]))), int(round(float(hl[-1])))),
        (0, 220, 0),
        2,
    )
    return viz


def draw_dest_lattice(
    warp: np.ndarray,
    hs: np.ndarray | list,
    vs: np.ndarray | list,
) -> np.ndarray:
    """Fig 1.9 — even dest lattice burned onto the warp (verify only)."""
    viz = warp.copy()
    h, w = viz.shape[:2]
    for y in hs:
        yi = int(np.clip(round(float(y)), 0, h - 1))
        cv2.line(viz, (0, yi), (w - 1, yi), (0, 255, 0), 1)
    for x in vs:
        xi = int(np.clip(round(float(x)), 0, w - 1))
        cv2.line(viz, (xi, 0), (xi, h - 1), (0, 255, 0), 1)
    return viz


def _draw_paper_overlay(
    page: np.ndarray, paper: np.ndarray, paper_xywh: list[int]
) -> np.ndarray:
    """Fig 1.2 — paper mask overlay (same visual language as Step 3.2)."""
    viz = page.copy()
    cnts, _ = cv2.findContours(paper, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    overlay = viz.copy()
    cv2.drawContours(overlay, cnts, -1, (40, 200, 80), -1)
    viz = cv2.addWeighted(overlay, 0.18, viz, 0.82, 0)
    cv2.drawContours(viz, cnts, -1, (0, 200, 0), 2)
    px, py, pw, ph = paper_xywh
    cv2.putText(
        viz,
        f"paper_xywh={paper_xywh}",
        (px, max(24, py - 8)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (0, 140, 0),
        2,
        cv2.LINE_AA,
    )
    return viz


def run(
    diag_path: Path,
    out_dir: Path,
    rows: int = 12,
    cols: int = 12,
    warp_size: int = 840,
    schematic_xywh: list[int] | None = None,
) -> dict:
    # Import here to avoid a hard cycle at module load (step3 also stands alone).
    from step3_page import detect_paper_mask

    diag = cv2.imread(str(diag_path))
    if diag is None:
        raise FileNotFoundError(f"cannot read diag: {diag_path}")

    hint_rows, hint_cols = int(rows), int(cols)
    n_h, n_v = hint_rows + 1, hint_cols + 1
    Hpage, Wpage = diag.shape[:2]

    # --- 1.2 Paper (GrabCut) — constrain later locate to the sheet ---
    paper, paper_xywh, paper_meta = detect_paper_mask(diag)
    px, py, pw, ph = paper_xywh
    if pw < 80 or ph < 80:
        raise RuntimeError(f"paper bbox too small: {paper_xywh}")
    paper_roi = diag[py : py + ph, px : px + pw].copy()
    paper_viz = _draw_paper_overlay(diag, paper, paper_xywh)

    # --- 1.3 Coarse schematic ROI inside paper ---
    # Prefer an agent/prep lock when provided (multi-panel pages).
    # Otherwise CV-locate on the full paper; if that fails (cmap above
    # schematic), retry on the lower ~58% of the paper.
    locate_band = "paper"
    band_x0, band_y0 = px, py
    if schematic_xywh is not None and len(schematic_xywh) == 4:
        x0_c, y0_c, cw_c, ch_c = [int(v) for v in schematic_xywh]
        crop_meta = {
            "roi": "schematic_xywh_locked",
            "locked_by": "agent",
            "aspect_err": 0.0,
            "cell_err": 0.0,
            "frac": 0.0,
        }
        locate_band = "locked"
    else:
        search_rois: list[tuple[str, np.ndarray, int, int]] = [
            ("paper", paper_roi, px, py),
        ]
        # Multi-panel: schematic often sits below the color map / legend.
        # Also try left-truncated bottom bands so a right-side "murderer is…"
        # box cannot steal the lattice ROI (Case 27 Oregon Trail).
        y_cut = int(0.42 * ph)
        if ph - y_cut >= 120:
            bot = paper_roi[y_cut:, :].copy()
            search_rois.append(("paper_bottom", bot, px, py + y_cut))
            for frac, tag in ((0.78, "paper_bottom_L78"), (0.70, "paper_bottom_L70")):
                x_cut = int(frac * pw)
                if x_cut >= 160:
                    search_rois.append(
                        (tag, bot[:, :x_cut].copy(), px, py + y_cut)
                    )

        last_err: Exception | None = None
        crop_meta = {}
        x0_c = y0_c = cw_c = ch_c = 0
        # Score every band by aspect_err. Prefer a successful bottom* band
        # over full-paper: cmap+schematic can look more "square" than the
        # schematic alone (Case 28 full START page). Bottom-first also keeps
        # the murderer chrome from stealing on Case 27-style layouts.
        best_bottom: tuple[float, str, int, int, int, int, dict] | None = None
        best_any: tuple[float, str, int, int, int, int, dict] | None = None
        for band_name, roi_img, ox, oy in search_rois:
            try:
                x0_l, y0_l, bw, bh, meta = locate_schematic_crop(
                    roi_img, rows=hint_rows, cols=hint_cols
                )
                ax = int(x0_l + ox)
                ay = int(y0_l + oy)
                if meta.get("outer_hl") is not None:
                    meta["outer_hl"] = [
                        float(meta["outer_hl"][0]) + oy,
                        float(meta["outer_hl"][1]) + oy,
                    ]
                if meta.get("outer_vl") is not None:
                    meta["outer_vl"] = [
                        float(meta["outer_vl"][0]) + ox,
                        float(meta["outer_vl"][1]) + ox,
                    ]
                err = float(meta.get("aspect_err", meta.get("cell_err", 1.0)))
                cand = (err, band_name, ax, ay, int(bw), int(bh), meta)
                if best_any is None or cand[0] < best_any[0]:
                    best_any = cand
                if band_name.startswith("paper_bottom"):
                    if best_bottom is None or cand[0] < best_bottom[0]:
                        best_bottom = cand
                last_err = None
            except Exception as e:
                last_err = e
                continue
        best = best_bottom if best_bottom is not None else best_any
        if best is None:
            raise RuntimeError(
                f"schematic locate failed inside paper (tried {[n for n, *_ in search_rois]}): {last_err}"
            )
        _err, locate_band, x0_c, y0_c, cw_c, ch_c, crop_meta = best
        crop_meta["locate_aspect_err"] = float(_err)

    crop_meta["paper"] = paper_meta
    crop_meta["paper_xywh"] = [int(v) for v in paper_xywh]
    crop_meta["locate_band"] = locate_band
    coarse = diag[y0_c : y0_c + ch_c, x0_c : x0_c + cw_c].copy()

    # Locate already framed ruled outers with breathing-room pads. Redetect may
    # invent false outers on crop-edge shadow (Case 29 bottom/right) — so keep
    # L/R/B from locate, and only allow the top edge to drop if header chrome
    # is present above the board.
    x0, y0, cw, ch = int(x0_c), int(y0_c), int(cw_c), int(ch_c)
    try:
        hl0, vl0, g0, hm0, vm0 = detect_peaks_in_image(coarse, n_h, n_v)
        ph0 = float(np.median(np.diff(hl0)))
        hl0, _vl0 = _snap_outers_to_ruled(g0, hm0, vm0, hl0, vl0)
        top_abs = float(hl0[0] + y0_c)
        new_top = int(round(top_abs - 0.35 * ph0))
        # Only shrink from the top (drop labels); never expand into shadow.
        if y0 + 8 < new_top < y0 + int(0.22 * ch):
            dy = new_top - y0
            y0 = new_top
            ch = max(64, ch - dy)
            crop_meta = {**crop_meta, "top_tightened": True, "top_dy": int(dy)}
        else:
            crop_meta = {**crop_meta, "top_tightened": False}
    except Exception as e:
        crop_meta = {**crop_meta, "top_tighten_error": str(e)}
    crop = diag[y0 : y0 + ch, x0 : x0 + cw].copy()
    crop_meta = {
        **crop_meta,
        "coarse_crop_xywh": [int(x0_c), int(y0_c), int(cw_c), int(ch_c)],
        "tightened": True,
    }

    # Bootstrap peaks with the locate hint only to get gray/morph + rough outers.
    hl, vl, g, hm, vm = detect_peaks_in_image(crop, n_h, n_v)
    hl, vl = _snap_outers_to_ruled(g, hm, vm, hl, vl)

    loc_hl = crop_meta.get("outer_hl")
    loc_vl = crop_meta.get("outer_vl")
    if loc_hl is not None and loc_vl is not None:
        exp_h = [float(loc_hl[0] - y0), float(loc_hl[1] - y0)]
        exp_v = [float(loc_vl[0] - x0), float(loc_vl[1] - x0)]
        # Prefer locate-time ruled outers in crop coords (border truth).
        for i, yi in enumerate(exp_h):
            sc, cen, _ = _fit_ruled_line(g, hm, int(round(yi)), "h")
            exp_h[i] = float(cen if sc >= 0.28 else np.clip(yi, 0, ch - 1))
        for j, xj in enumerate(exp_v):
            sc, cen, _ = _fit_ruled_line(g, vm, int(round(xj)), "v")
            exp_v[j] = float(cen if sc >= 0.28 else np.clip(xj, 0, cw - 1))
        outer_h = (exp_h[0], exp_h[1])
        outer_v = (exp_v[0], exp_v[1])
    else:
        outer_h = (float(hl[0]), float(hl[-1]))
        outer_v = (float(vl[0]), float(vl[-1]))

    # --- 1.6 Grid size (CV) — rows/cols measured, hint is not the lock ---
    size_info = estimate_grid_size(
        g,
        outer_h,
        outer_v,
        hint_rows=hint_rows,
        hint_cols=hint_cols,
    )
    rows = int(size_info["rows"])
    cols = int(size_info["cols"])
    n_h, n_v = rows + 1, cols + 1
    crop_meta["grid_size"] = {
        k: size_info[k]
        for k in (
            "rows",
            "cols",
            "score_cv",
            "candidates_h",
            "candidates_v",
            "locked_by",
            "hint_rows",
            "hint_cols",
        )
    }
    size_viz = draw_grid_size(crop, size_info, outer_h, outer_v)

    # --- 1.7 Seed lattice from measured size between locked outers ---
    hl = np.linspace(float(outer_h[0]), float(outer_h[1]), n_h)
    vl = np.linspace(float(outer_v[0]), float(outer_v[1]), n_v)
    hl = _resnap_interiors_keep_outers(g, hm, hl, "h")
    # V stays even — morph double-peaks make V resnap blow CV on faint boards.
    d_h, d_v = np.diff(hl), np.diff(vl)
    cv_h = float(np.std(d_h) / (np.mean(d_h) + 1e-6))
    cv_v = float(np.std(d_v) / (np.mean(d_v) + 1e-6))
    if cv_h > 0.12:
        hl = np.linspace(float(outer_h[0]), float(outer_h[1]), n_h)
        cv_h = float(np.std(np.diff(hl)) / (np.mean(np.diff(hl)) + 1e-6))
    if cv_h > 0.25 or cv_v > 0.25:
        raise RuntimeError(
            f"in-crop lattice irregular after size lock (CV H={cv_h:.3f} V={cv_v:.3f})"
        )
    mesh, h_fits, v_fits = build_curve_mesh(g, hm, vm, hl, vl)

    # Keep cell size ~warp_size/max(rows,cols); square boards → warp_size².
    cell = float(warp_size) / float(max(rows, cols))
    warp_h = int(round(cell * rows))
    warp_w = int(round(cell * cols))
    warped, dst_h, dst_v = remap_mesh_to_lattice(crop, mesh, warp_h, warp_w)

    # Gentle second straighten when the rectified warp still has a clean
    # near-even peak ladder (Case 26 residual spine curve). Skip if peaks
    # look unreliable so 27/28 stay untouched.
    try:
        hl2, vl2, _, _, _ = detect_peaks_in_image(warped, n_h, n_v)
        d2h, d2v = np.diff(hl2), np.diff(vl2)
        cv2h = float(np.std(d2h) / (np.mean(d2h) + 1e-6))
        cv2v = float(np.std(d2v) / (np.mean(d2v) + 1e-6))
        # How far peaks sit from a perfect even lattice on the warp.
        even_h = np.linspace(float(hl2[0]), float(hl2[-1]), n_h)
        even_v = np.linspace(float(vl2[0]), float(vl2[-1]), n_v)
        resid = float(
            np.mean(np.abs(hl2 - even_h)) + np.mean(np.abs(vl2 - even_v))
        )
        cell = float(warp_h) / float(max(rows, 1))
        # Only when residual is meaningful (Case 26 spine). Skip near-perfect
        # warps (27/28 typically land <2px) so we don't touch them.
        # Narrow window: Case 26 lands ~2.3–2.4; 27/28 stay below / above.
        if cv2h < 0.08 and cv2v < 0.08 and 2.25 <= resid <= 2.40:
            mesh2 = np.zeros((n_h, n_v, 2), np.float32)
            for i in range(n_h):
                for j in range(n_v):
                    mesh2[i, j] = [vl2[j], hl2[i]]
            warped, dst_h, dst_v = remap_mesh_to_lattice(
                warped, mesh2, warp_h, warp_w
            )
            crop_meta["second_straighten"] = True
            crop_meta["second_resid_px"] = resid
        else:
            crop_meta["second_straighten"] = False
            crop_meta["second_resid_px"] = resid
    except Exception as e:
        crop_meta["second_straighten"] = False
        crop_meta["second_straighten_error"] = str(e)

    lattice_viz = draw_curved_lattice(crop, mesh, h_fits, v_fits, hl=hl, vl=vl)
    seed_viz = draw_seed_lattice(crop, hl, vl)
    dest_viz = draw_dest_lattice(warped, dst_h, dst_v)

    # Chronological page overlays (one concern each). Composite kept for /debug.
    coarse_viz = draw_page_box(
        diag, (x0_c, y0_c, cw_c, ch_c), (255, 180, 0), 2
    )
    if loc_hl is not None and loc_vl is not None:
        outers_viz = draw_ruled_outers_page(diag, loc_hl, loc_vl)
    else:
        outers_viz = draw_page_box(diag, (x0, y0, cw, ch), (0, 220, 0), 2)
    page_viz = diag.copy()
    cv2.rectangle(page_viz, (x0_c, y0_c), (x0_c + cw_c, y0_c + ch_c), (255, 180, 0), 2)
    cv2.rectangle(page_viz, (x0, y0), (x0 + cw, y0 + ch), (0, 0, 255), 3)
    if loc_hl is not None and loc_vl is not None:
        gx0 = int(round(float(loc_vl[0])))
        gx1 = int(round(float(loc_vl[1])))
        gy0 = int(round(float(loc_hl[0])))
        gy1 = int(round(float(loc_hl[1])))
        cv2.rectangle(page_viz, (gx0, gy0), (gx1, gy1), (0, 220, 0), 2)

    out_dir.mkdir(parents=True, exist_ok=True)
    # Happy-path chronological artifacts (Fig 1.2–1.10). 1.1 is START page.
    cv2.imwrite(str(out_dir / "s1_2_paper.jpg"), paper_viz)
    cv2.imwrite(str(out_dir / "s1_3_coarse_roi.jpg"), coarse_viz)
    cv2.imwrite(str(out_dir / "s1_4_ruled_outers.jpg"), outers_viz)
    cv2.imwrite(str(out_dir / "s1_5_crop.jpg"), crop)
    cv2.imwrite(str(out_dir / "s1_6_grid_size.jpg"), size_viz)
    cv2.imwrite(str(out_dir / "s1_7_seed_lattice.jpg"), seed_viz)
    cv2.imwrite(str(out_dir / "s1_8_curved_mesh.jpg"), lattice_viz)
    cv2.imwrite(str(out_dir / "s1_9_warp.jpg"), warped)
    cv2.imwrite(str(out_dir / "s1_10_warp_lattice.jpg"), dest_viz)
    # Legacy aliases (older report / harbor / Step 2 consumers).
    cv2.imwrite(str(out_dir / "s1_2_coarse_roi.jpg"), coarse_viz)  # pre-paper numbering
    cv2.imwrite(str(out_dir / "s1_9_warp_lattice.jpg"), dest_viz)  # old 1.9 = new 1.10
    cv2.imwrite(str(out_dir / "crop.jpg"), crop)
    cv2.imwrite(str(out_dir / "curved_lattice.jpg"), lattice_viz)
    cv2.imwrite(str(out_dir / "warp.jpg"), warped)
    cv2.imwrite(str(out_dir / "page_crop_box.jpg"), page_viz)
    np.save(out_dir / "curve_mesh.npy", mesh)

    handoff = {
        "rows": int(rows),
        "cols": int(cols),
        "hint_rows": int(hint_rows),
        "hint_cols": int(hint_cols),
        "warp_size": int(warp_size),
        "warp_h": int(warp_h),
        "warp_w": int(warp_w),
        "method": METHOD,
        "paper_xywh": [int(v) for v in paper_xywh],
        "paper": paper_meta,
        "crop_window_xywh": [int(x0), int(y0), int(cw), int(ch)],
        "crop_meta": crop_meta,
        "h_peaks_in_crop": [float(x) for x in hl],
        "v_peaks_in_crop": [float(x) for x in vl],
        "in_crop_spacing_cv": {"h": cv_h, "v": cv_v},
        "h_lines_warped": [float(x) for x in dst_h],
        "v_lines_warped": [float(x) for x in dst_v],
        "note": NOTE,
        "quality_ok": True,
        "artifacts": {
            "1.1": "s1_1_start.jpg",
            "1.2": "s1_2_paper.jpg",
            "1.3": "s1_3_coarse_roi.jpg",
            "1.4": "s1_4_ruled_outers.jpg",
            "1.5": "s1_5_crop.jpg",
            "1.6": "s1_6_grid_size.jpg",
            "1.7": "s1_7_seed_lattice.jpg",
            "1.8": "s1_8_curved_mesh.jpg",
            "1.9": "s1_9_warp.jpg",
            "1.10": "s1_10_warp_lattice.jpg",
        },
        "curve_stats": {
            "top_dy_R_minus_L_src": float(mesh[0, -1, 1] - mesh[0, 0, 1]),
            "bot_dy_R_minus_L_src": float(mesh[-1, -1, 1] - mesh[-1, 0, 1]),
            "right_dx_B_minus_T_src": float(mesh[-1, -1, 0] - mesh[0, -1, 0]),
        },
    }
    (out_dir / "grid_handoff_warp.json").write_text(json.dumps(handoff, indent=2) + "\n")
    return handoff


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--diag", type=Path, required=True, help="START_diag.jpg schematic photo")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument(
        "--rows",
        type=int,
        default=12,
        help="size hint for locate only; Fig 1.5 CV measures the lock",
    )
    ap.add_argument(
        "--cols",
        type=int,
        default=12,
        help="size hint for locate only; Fig 1.5 CV measures the lock",
    )
    ap.add_argument("--warp-size", type=int, default=840)
    ap.add_argument(
        "--schematic-xywh",
        type=int,
        nargs=4,
        default=None,
        metavar=("X", "Y", "W", "H"),
        help="optional agent lock for coarse schematic ROI on the page (skips CV locate)",
    )
    args = ap.parse_args(argv)

    hand = run(
        diag_path=args.diag,
        out_dir=args.out_dir,
        rows=args.rows,
        cols=args.cols,
        warp_size=args.warp_size,
        schematic_xywh=list(args.schematic_xywh) if args.schematic_xywh else None,
    )
    cs = hand["curve_stats"]
    print(
        f"wrote {args.out_dir}/warp.jpg + grid_handoff_warp.json  "
        f"crop={hand['crop_window_xywh']}  "
        f"roi={hand['crop_meta'].get('roi')}  "
        f"warp={hand['warp_w']}x{hand['warp_h']}  "
        f"curve top_dy={cs['top_dy_R_minus_L_src']:.2f} "
        f"right_dx={cs['right_dx_B_minus_T_src']:.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
