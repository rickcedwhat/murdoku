#!/usr/bin/env python3
"""Step 3.1–3.3 — cmap square + fixed lattice + padded cell crops.

Locked Case 28 method:
  pad-persp → darkness outers → polyfit2 H/V → intersect
  → extrapolate pad ring → 4-pass remap to fixed lattice
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

METHOD = (
    "pad-persp → darkness outers → polyfit2 H/V → intersect "
    "→ extrapolate pad ring → 4-pass remap to fixed lattice"
)
STATUS = "FULL_HV_PAD_EXTENDED_MESH"


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def fixed_lattice(size: int, n: int, pad_frac: float) -> tuple[np.ndarray, np.ndarray]:
    """Even hs/vs spanning the content box inset by pad_frac."""
    span = (size - 1) / (1.0 + pad_frac)
    off = 0.5 * ((size - 1) - span)
    hs = np.linspace(off, off + span, n + 1)
    vs = np.linspace(off, off + span, n + 1)
    return hs, vs


def rfit(x, y, deg: int = 2, thr_list=(4.0, 7.0, 11.0)) -> np.ndarray:
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    if len(x) < deg + 2:
        return np.array([0.0] * deg + [float(np.mean(y) if len(y) else 0.0)])
    coef = np.polyfit(x, y, deg)
    for thr in thr_list:
        keep = np.abs(y - np.polyval(coef, x)) < thr
        if int(keep.sum()) >= max(deg + 3, len(x) // 3):
            coef = np.polyfit(x[keep], y[keep], deg)
            break
    return coef


def intersect_hv(h: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Intersect y=a*x+b with x=c*y+d."""
    a, b = h
    c, d = v
    x = (c * b + d) / (1 - c * a + 1e-12)
    y = a * x + b
    return np.array([x, y], np.float32)


# ---------------------------------------------------------------------------
# Board crop + outer / corner detection on START_map
# ---------------------------------------------------------------------------

def board_region(img: np.ndarray) -> np.ndarray:
    """Case 28 START_map is 900×1200 with the board in the top ~744 rows."""
    h, w = img.shape[:2]
    if h > int(w * 1.05):
        cut = int(round(w * (744 / 900)))
        return img[: min(cut, h)].copy()
    return img.copy()


def _smooth(a: np.ndarray, k: int = 9) -> np.ndarray:
    return np.convolve(a, np.ones(k) / k, mode="same")


def _peaks_1d(prof: np.ndarray, min_prom: float = 0.08, min_dist: int = 10, top_k: int = 40):
    p = prof / (prof.max() + 1e-12)
    idxs = []
    work = p.copy()
    for _ in range(top_k):
        i = int(np.argmax(work))
        if work[i] < min_prom:
            break
        idxs.append((float(p[i]), i))
        work[max(0, i - min_dist) : i + min_dist + 1] = 0
    return sorted(idxs, key=lambda t: t[1])


def detect_outers_and_corners(
    top: np.ndarray, n: int = 12
) -> tuple[dict, np.ndarray, dict]:
    """Thick/thin candidates → validated outers → linear border fits → content corners."""
    H, W = top.shape[:2]
    work = top.copy()
    work[:, int(W * 0.78) :] = (235, 230, 220)  # kill right-page clutter
    g = cv2.createCLAHE(2.4, (8, 8)).apply(cv2.cvtColor(work, cv2.COLOR_BGR2GRAY))
    g0 = cv2.createCLAHE(2.4, (8, 8)).apply(cv2.cvtColor(top, cv2.COLOR_BGR2GRAY))
    bw = cv2.adaptiveThreshold(
        g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 41, 10
    )
    thick_h = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(70, W // 7), 3))
    )
    thick_v = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, max(70, H // 7)))
    )
    bh = cv2.morphologyEx(
        cv2.GaussianBlur(g, (3, 3), 0),
        cv2.MORPH_BLACKHAT,
        cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
    )
    thin_h = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(35, W // 14), 1))
    )
    thin_v = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(35, H // 14)))
    )
    thin_h = cv2.bitwise_and(thin_h, cv2.bitwise_not(cv2.dilate(thick_h, np.ones((5, 5), np.uint8))))
    thin_v = cv2.bitwise_and(thin_v, cv2.bitwise_not(cv2.dilate(thick_v, np.ones((5, 5), np.uint8))))

    thick_h_prof = _smooth((thick_h > 0).mean(1).astype(float))
    thick_v_prof = _smooth((thick_v > 0).mean(0).astype(float))
    thick_v_prof[int(W * 0.78) :] = 0
    thin_h_prof = _smooth(
        0.65 * (thin_h > 0).mean(1) + 0.35 * (bh.sum(1) / (bh.sum(1).max() + 1e-6))
    )
    thin_v_prof = _smooth(
        0.65 * (thin_v > 0).mean(0) + 0.35 * (bh.sum(0) / (bh.sum(0).max() + 1e-6))
    )
    thin_v_prof[int(W * 0.78) :] = 0

    thick_h_peaks = _peaks_1d(thick_h_prof, 0.12, 18, 20)
    thick_v_peaks = _peaks_1d(thick_v_prof, 0.12, 18, 20)
    thin_h_peaks = _peaks_1d(thin_h_prof, 0.06, 12, 35)
    thin_v_peaks = _peaks_1d(thin_v_prof, 0.06, 12, 35)

    def validate_h(y, top_side=True, win=18):
        y = int(y)
        xs = slice(int(W * 0.18), int(W * 0.62))
        if top_side:
            outer = float(g0[max(0, y - win) : max(1, y), xs].mean())
            inner = float(g0[y + 4 : y + 4 + win, xs].mean())
            return outer >= 130, outer, inner
        outer = float(g0[min(H - 1, y + 1) : min(H, y + 1 + win), xs].mean())
        inner = float(g0[max(0, y - win) : y, xs].mean())
        return outer >= 95, outer, inner

    def validate_v(x, left_side=True, win=18):
        x = int(x)
        ys = slice(int(H * 0.18), int(H * 0.72))
        if left_side:
            outer = float(g0[ys, max(0, x - win) : max(1, x)].mean())
            inner = float(g0[ys, x + 4 : x + 4 + win].mean())
            return outer >= 120, outer, inner
        outer = float(g0[ys, min(W - 1, x + 1) : min(W, x + 1 + win)].mean())
        inner = float(g0[ys, max(0, x - win) : x].mean())
        return outer >= 120, outer, inner

    top_c, bot_c, left_c, right_c = [], [], [], []
    for s, p in thick_h_peaks:
        if p < H * 0.28:
            ok, o, i = validate_h(p, True)
            if ok:
                top_c.append((p, s))
        if p > H * 0.68:
            ok, o, i = validate_h(p, False)
            if ok:
                bot_c.append((p, s))
    for s, p in thick_v_peaks:
        if p < W * 0.28:
            ok, o, i = validate_v(p, True)
            if ok:
                left_c.append((p, s))
        if W * 0.55 < p < W * 0.78:
            ok, o, i = validate_v(p, False)
            if ok:
                right_c.append((p, s))

    top_c.sort(key=lambda t: -t[1])
    bot_c.sort(key=lambda t: -t[1])
    left_c.sort(key=lambda t: -t[1])
    right_c.sort(key=lambda t: -t[1])
    # Prefer leftmost strong left border (map edge, not inner wall)
    left_edge = sorted([t for t in left_c if t[1] > 0.5], key=lambda t: t[0])
    if left_edge:
        left_c = [left_edge[0]] + [t for t in left_c if t != left_edge[0]]

    def period_from_peaks(peaks, lo=45, hi=68):
        pos = np.array([p for s, p in peaks], float)
        diffs = []
        for i in range(len(pos)):
            for j in range(i + 1, len(pos)):
                d = pos[j] - pos[i]
                if lo <= d <= hi:
                    diffs.append(d)
                for k in (2, 3):
                    if lo <= d / k <= hi:
                        diffs.append(d / k)
        if not diffs:
            return 50.0, 0
        hist, edges = np.histogram(diffs, bins=np.arange(lo, hi + 1, 1))
        return float(edges[int(np.argmax(hist))] + 0.5), int(hist.max())

    ph = period_from_peaks(thin_h_peaks)
    pw = period_from_peaks(thin_v_peaks)
    period = int(round(0.35 * ph[0] + 0.65 * pw[0]))

    y_top = float(top_c[0][0]) if top_c else 0.08 * H
    y_bot = float(bot_c[0][0]) if bot_c else 0.92 * H
    x_left = float(left_c[0][0]) if left_c else 0.08 * W
    x_right = float(right_c[0][0]) if right_c else 0.75 * W
    outers = {"top": y_top, "bot": y_bot, "left": x_left, "right": x_right}

    # Corner fit uses unmasked thick morph (locked pad-persp script).
    bw0 = cv2.adaptiveThreshold(
        g0, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 41, 10
    )
    thick_h0 = cv2.morphologyEx(
        bw0, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(70, W // 7), 3))
    )
    thick_v0 = cv2.morphologyEx(
        bw0, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, max(70, H // 7)))
    )

    def fit_h(y_seed, x0, x1, band=10):
        y0 = int(round(y_seed))
        xs, ys = [], []
        for x in range(int(x0) + 8, int(x1) - 7):
            lo, hi = max(0, y0 - band), min(H, y0 + band + 1)
            score = thick_h0[lo:hi, x].astype(np.float32) * 3 + (
                255.0 - g0[lo:hi, x].astype(np.float32)
            )
            yy = lo + int(np.argmax(score))
            if g0[yy, x] > 110:
                continue
            xs.append(x)
            ys.append(yy)
        if len(xs) < 50:
            return np.array([0.0, float(y_seed)])
        return np.polyfit(np.array(xs, float), np.array(ys, float), 1)

    def fit_v(x_seed, y0, y1, band=10):
        x0 = int(round(x_seed))
        xs, ys = [], []
        for y in range(int(y0) + 8, int(y1) - 7):
            lo, hi = max(0, x0 - band), min(W, x0 + band + 1)
            score = thick_v0[y, lo:hi].astype(np.float32) * 3 + (
                255.0 - g0[y, lo:hi].astype(np.float32)
            )
            xx = lo + int(np.argmax(score))
            if g0[y, xx] > 110:
                continue
            ys.append(y)
            xs.append(xx)
        if len(ys) < 50:
            return np.array([0.0, float(x_seed)])
        return np.polyfit(np.array(ys, float), np.array(xs, float), 1)

    tc = fit_h(y_top, x_left, x_right)
    bc = fit_h(y_bot, x_left, x_right)
    lc = fit_v(x_left, y_top, y_bot)
    rc = fit_v(x_right, y_top, y_bot)
    content = np.stack(
        [intersect_hv(tc, lc), intersect_hv(tc, rc), intersect_hv(bc, rc), intersect_hv(bc, lc)]
    )

    candidates = {
        "thick_h_validated": {
            "top": [{"y": int(p), "strength": float(s)} for p, s in top_c],
            "bot": [{"y": int(p), "strength": float(s)} for p, s in bot_c],
        },
        "thick_v_validated": {
            "left": [{"x": int(p), "strength": float(s)} for p, s in left_c],
            "right": [{"x": int(p), "strength": float(s)} for p, s in right_c],
        },
        "thick_h_raw": [{"y": int(p), "strength": float(s)} for s, p in thick_h_peaks],
        "thick_v_raw": [{"x": int(p), "strength": float(s)} for s, p in thick_v_peaks],
        "thin_h": [{"y": int(p), "strength": float(s)} for s, p in thin_h_peaks],
        "thin_v": [{"x": int(p), "strength": float(s)} for s, p in thin_v_peaks],
        "period": period,
        "period_h": list(ph),
        "period_v": list(pw),
        "locked_outers": {
            "top": int(round(y_top)),
            "bot": int(round(y_bot)),
            "left": int(round(x_left)),
            "right": int(round(x_right)),
        },
    }
    return outers, content, candidates


def pad_corners_from_content(content: np.ndarray, pad_frac: float) -> np.ndarray:
    c = content.mean(0)
    return (c + (content - c) * (1.0 + pad_frac)).astype(np.float32)


def perspective_pad(top: np.ndarray, pad_corners: np.ndarray, size: int) -> np.ndarray:
    dst = np.array(
        [[0, 0], [size - 1, 0], [size - 1, size - 1], [0, size - 1]], np.float32
    )
    M = cv2.getPerspectiveTransform(pad_corners.astype(np.float32), dst)
    return cv2.warpPerspective(top, M, (size, size), flags=cv2.INTER_LINEAR)


# ---------------------------------------------------------------------------
# Curved mesh on padded square + pad-ring remap
# ---------------------------------------------------------------------------

def prep_maps(img: np.ndarray, cell: float):
    g = cv2.createCLAHE(2.8, (8, 8)).apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    bw = cv2.adaptiveThreshold(
        g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 9
    )
    Hm = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(32, int(0.5 * cell)), 1))
    ).astype(np.float32)
    Vm = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(32, int(0.5 * cell))))
    ).astype(np.float32)
    Ht = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(70, int(1.05 * cell)), 3))
    ).astype(np.float32)
    Vt = cv2.morphologyEx(
        bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, max(70, int(1.05 * cell))))
    ).astype(np.float32)
    inv = 255.0 - g.astype(np.float32)
    bh = cv2.morphologyEx(
        g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    ).astype(np.float32)
    return g, inv, bh, Hm, Vm, Ht, Vt


def first_peak(score, g_slice, from_start=True, cream=175):
    score = score.copy()
    score[g_slice > cream] = 0
    if score.max() <= 0:
        return None
    thr = 0.40 * score.max()
    hits = np.where(score >= thr)[0]
    if len(hits) == 0:
        k = int(np.argmax(score))
    else:
        k = int(hits[0] if from_start else hits[-1])
    lo, hi = max(0, k - 3), min(len(score), k + 4)
    return lo + int(np.argmax(score[lo:hi]))


def detect_content_mesh(
    img: np.ndarray,
    dst_hs: np.ndarray,
    dst_vs: np.ndarray,
    size: int,
    band_frac: float = 0.22,
) -> tuple[np.ndarray, tuple, tuple]:
    cell = float(np.mean(np.diff(dst_hs)))
    g, inv, bh, Hm, Vm, Ht, Vt = prep_maps(img, cell)
    band = max(5, int(band_frac * cell))

    def top_y(x):
        x = int(np.clip(round(x), 1, size - 2))
        y0, y1 = 2, min(size, int(dst_hs[0] + 1.2 * cell))
        k = first_peak(inv[y0:y1, x] + 1.5 * Ht[y0:y1, x] + 1.1 * bh[y0:y1, x], g[y0:y1, x], True)
        if k is None:
            return float(dst_hs[0])
        y = y0 + k
        lo, hi = max(0, y - 2), min(size, y + 3)
        w = np.clip(inv[lo:hi, x] - 25, 0, None)
        return lo + float(np.arange(len(w)) @ w / w.sum()) if w.sum() > 0 else float(y)

    def bot_y(x):
        x = int(np.clip(round(x), 1, size - 2))
        y1, y0 = size - 2, max(0, int(dst_hs[-1] - 1.2 * cell))
        k = first_peak(inv[y0:y1, x] + 1.5 * Ht[y0:y1, x] + 1.1 * bh[y0:y1, x], g[y0:y1, x], False)
        if k is None:
            return float(dst_hs[-1])
        y = y0 + k
        lo, hi = max(0, y - 2), min(size, y + 3)
        w = np.clip(inv[lo:hi, x] - 25, 0, None)
        return lo + float(np.arange(len(w)) @ w / w.sum()) if w.sum() > 0 else float(y)

    def left_x(y):
        y = int(np.clip(round(y), 1, size - 2))
        x0, x1 = 2, min(size, int(dst_vs[0] + 1.15 * cell))
        k = first_peak(inv[y, x0:x1] + 1.5 * Vt[y, x0:x1] + 1.1 * bh[y, x0:x1], g[y, x0:x1], True)
        if k is None:
            return float(dst_vs[0])
        x = x0 + k
        if x < dst_vs[0] - 0.2 * cell:
            return float(dst_vs[0])
        lo, hi = max(0, x - 2), min(size, x + 3)
        w = np.clip(inv[y, lo:hi] - 25, 0, None)
        return lo + float(np.arange(len(w)) @ w / w.sum()) if w.sum() > 0 else float(x)

    def right_x(y):
        y = int(np.clip(round(y), 1, size - 2))
        x1, x0 = size - 2, max(0, int(dst_vs[-1] - 1.15 * cell))
        k = first_peak(inv[y, x0:x1] + 1.5 * Vt[y, x0:x1] + 1.1 * bh[y, x0:x1], g[y, x0:x1], False)
        if k is None:
            return float(dst_vs[-1])
        x = x0 + k
        lo, hi = max(0, x - 2), min(size, x + 3)
        w = np.clip(inv[y, lo:hi] - 25, 0, None)
        return lo + float(np.arange(len(w)) @ w / w.sum()) if w.sum() > 0 else float(x)

    xs_o = np.linspace(dst_vs[0], dst_vs[-1], 81)
    top_ys = np.array([top_y(x) for x in xs_o])
    bot_ys = np.array([bot_y(x) for x in xs_o])
    ys_o = np.linspace(dst_hs[0], dst_hs[-1], 81)
    left_xs = np.array([left_x(y) for y in ys_o])
    right_xs = np.array([right_x(y) for y in ys_o])

    h_top = rfit(xs_o, top_ys, thr_list=(6, 10, 16))
    h_bot = rfit(xs_o, bot_ys, thr_list=(6, 10, 16))
    kl = (left_xs > dst_vs[0] - 0.15 * cell) & (left_xs < dst_vs[0] + 0.55 * cell)
    kr = (right_xs < dst_vs[-1] + 0.15 * cell) & (right_xs > dst_vs[-1] - 0.55 * cell)
    if int(kl.sum()) < 12:
        kl = np.ones_like(left_xs, bool)
    if int(kr.sum()) < 12:
        kr = np.ones_like(right_xs, bool)
    v_left = rfit(ys_o[kl], left_xs[kl], thr_list=(5, 8, 12))
    v_right = rfit(ys_o[kr], right_xs[kr], thr_list=(5, 8, 12))

    # Lattice line count = cells + 1 (derived from destination lattice, not hardcoded 12).
    n_h = int(len(dst_hs) - 1)
    n_v = int(len(dst_vs) - 1)
    n_hl = n_h + 1
    n_vl = n_v + 1

    yT = float(np.mean([np.polyval(h_top, x) for x in dst_vs]))
    yB = float(np.mean([np.polyval(h_bot, x) for x in dst_vs]))
    xL = float(np.mean([np.polyval(v_left, y) for y in dst_hs]))
    xR = float(np.mean([np.polyval(v_right, y) for y in dst_hs]))
    hs_seed = np.linspace(yT, yB, n_hl)
    vs_seed = np.linspace(xL, xR, n_vl)

    def sample_y(x, y_seed, outer=False):
        x = int(round(x))
        y0 = int(round(y_seed))
        lo, hi = max(0, y0 - band), min(size, y0 + band + 1)
        morph = (Ht if outer else Hm)[lo:hi, x]
        yy = np.arange(lo, hi)
        score = (
            inv[lo:hi, x]
            + (1.3 if outer else 0.75) * morph
            + 0.9 * bh[lo:hi, x]
        ) * (1.0 - 0.65 * np.abs(yy - y0) / max(1, band))
        if score.size == 0:
            return None
        k = int(np.argmax(score))
        yy = lo + k
        if g[yy, x] > (210 if not outer else 160):
            return None
        sl, sh = max(lo, yy - 2), min(hi, yy + 3)
        w = np.clip(inv[sl:sh, x] - 20, 0, None)
        return None if w.sum() <= 0 else sl + float(np.arange(len(w)) @ w / w.sum())

    def sample_x(y, x_seed, outer=False):
        y = int(round(y))
        x0 = int(round(x_seed))
        lo, hi = max(0, x0 - band), min(size, x0 + band + 1)
        morph = (Vt if outer else Vm)[y, lo:hi]
        xx = np.arange(lo, hi)
        score = (
            inv[y, lo:hi]
            + (1.3 if outer else 0.75) * morph
            + 0.9 * bh[y, lo:hi]
        ) * (1.0 - 0.65 * np.abs(xx - x0) / max(1, band))
        if score.size == 0:
            return None
        k = int(np.argmax(score))
        xx = lo + k
        if g[y, xx] > (210 if not outer else 160):
            return None
        sl, sh = max(lo, xx - 2), min(hi, xx + 3)
        w = np.clip(inv[y, sl:sh] - 20, 0, None)
        return None if w.sum() <= 0 else sl + float(np.arange(len(w)) @ w / w.sum())

    # Blind-spot skips scale with board size (Case 28 used i<=3 / i>=9 on 12×12).
    i_lo = max(1, n_h // 4)
    i_hi = n_h - i_lo
    j_lo = max(1, n_v // 6)
    v_skip_hi = min(3, max(2, n_v // 4))
    h_skip_hi = min(4, max(2, n_h // 3))

    h_coefs = [h_top]
    for i in range(1, n_h):
        xs_i, ys_i = [], []
        for x in np.linspace(vs_seed[0], vs_seed[-1], 37):
            if i <= i_lo and vs_seed[1] < x < vs_seed[v_skip_hi]:
                continue
            if i >= i_hi and vs_seed[1] < x < vs_seed[v_skip_hi]:
                continue
            y = sample_y(x, hs_seed[i], False)
            if y is None:
                continue
            xs_i.append(float(x))
            ys_i.append(y)
        h_coefs.append(
            rfit(xs_i, ys_i) if len(xs_i) >= 6 else np.array([0.0, 0.0, float(hs_seed[i])])
        )
    h_coefs.append(h_bot)

    v_coefs = [v_left]
    for j in range(1, n_v):
        ys_j, xs_j = [], []
        for y in np.linspace(hs_seed[0], hs_seed[-1], 45):
            if j <= j_lo and hs_seed[1] < y < hs_seed[h_skip_hi]:
                continue
            x = sample_x(y, vs_seed[j], False)
            if x is None:
                continue
            ys_j.append(float(y))
            xs_j.append(x)
        v_coefs.append(
            rfit(ys_j, xs_j) if len(xs_j) >= 6 else np.array([0.0, 0.0, float(vs_seed[j])])
        )
    v_coefs.append(v_right)

    mesh = np.zeros((n_hl, n_vl, 2), np.float32)
    for i in range(n_hl):
        for j in range(n_vl):
            x, y = float(vs_seed[j]), float(hs_seed[i])
            for _ in range(24):
                y = float(np.polyval(h_coefs[i], x))
                x = float(np.polyval(v_coefs[j], y))
            mesh[i, j] = [x, y]
    for i in range(n_hl):
        for j in range(1, n_vl):
            if mesh[i, j, 0] <= mesh[i, j - 1, 0] + 0.4 * cell:
                mesh[i, j, 0] = mesh[i, j - 1, 0] + (vs_seed[j] - vs_seed[j - 1])
    for j in range(n_vl):
        for i in range(1, n_hl):
            if mesh[i, j, 1] <= mesh[i - 1, j, 1] + 0.4 * cell:
                mesh[i, j, 1] = mesh[i - 1, j, 1] + (hs_seed[i] - hs_seed[i - 1])
    return mesh, (h_top, h_bot, v_left, v_right), (xs_o, top_ys, bot_ys, ys_o, left_xs)


def extrapolate_pad_mesh(mesh: np.ndarray) -> np.ndarray:
    """Pad ring around content mesh (n+1)×(m+1) → (n+3)×(m+3)."""
    rh, rv = mesh.shape[0], mesh.shape[1]
    M = np.zeros((rh + 2, rv + 2, 2), np.float32)
    M[1 : rh + 1, 1 : rv + 1] = mesh
    for j in range(rv):
        M[0, j + 1] = mesh[0, j] + (mesh[0, j] - mesh[1, j])
        M[rh + 1, j + 1] = mesh[rh - 1, j] + (mesh[rh - 1, j] - mesh[rh - 2, j])
    for i in range(rh):
        M[i + 1, 0] = mesh[i, 0] + (mesh[i, 0] - mesh[i, 1])
        M[i + 1, rv + 1] = mesh[i, rv - 1] + (mesh[i, rv - 1] - mesh[i, rv - 2])
    M[0, 0] = M[0, 1] + (M[1, 0] - M[1, 1])
    M[0, rv + 1] = M[0, rv] + (M[1, rv + 1] - M[1, rv])
    M[rh + 1, 0] = M[rh + 1, 1] + (M[rh, 0] - M[rh, 1])
    M[rh + 1, rv + 1] = M[rh + 1, rv] + (M[rh, rv + 1] - M[rh, rv])
    return M


def remap_with_pad(
    img: np.ndarray, mesh_core: np.ndarray, dst_hs: np.ndarray, dst_vs: np.ndarray, size: int
) -> np.ndarray:
    mesh = extrapolate_pad_mesh(mesh_core)
    dh = np.concatenate([[0.0], dst_hs, [float(size - 1)]])
    dv = np.concatenate([[0.0], dst_vs, [float(size - 1)]])
    assert mesh.shape[0] == len(dh) and mesh.shape[1] == len(dv), (
        f"mesh {mesh.shape[:2]} vs dst lattice pad {len(dh)}×{len(dv)}"
    )
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    map_x = xx.copy()
    map_y = yy.copy()
    for i in range(len(dh) - 1):
        for j in range(len(dv) - 1):
            dTL = np.array([dv[j], dh[i]])
            dTR = np.array([dv[j + 1], dh[i]])
            dBL = np.array([dv[j], dh[i + 1]])
            dBR = np.array([dv[j + 1], dh[i + 1]])
            sTL, sTR, sBL, sBR = mesh[i, j], mesh[i, j + 1], mesh[i + 1, j], mesh[i + 1, j + 1]
            y0 = max(0, int(np.floor(min(dTL[1], dTR[1]))))
            y1 = min(size, int(np.ceil(max(dBL[1], dBR[1]))) + 1)
            x0 = max(0, int(np.floor(min(dTL[0], dBL[0]))))
            x1 = min(size, int(np.ceil(max(dTR[0], dBR[0]))) + 1)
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
    return cv2.remap(img, map_x, map_y, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def straighten_cmap(
    persp: np.ndarray, dst_hs: np.ndarray, dst_vs: np.ndarray, size: int, passes: int = 4
) -> tuple[np.ndarray, np.ndarray]:
    img = persp.copy()
    mesh0 = None
    for p in range(passes):
        bf = 0.24 if p == 0 else (0.20 if p < 3 else 0.16)
        mesh, _outers, _samples = detect_content_mesh(img, dst_hs, dst_vs, size, band_frac=bf)
        if p == 0:
            mesh0 = mesh.copy()
        img = remap_with_pad(img, mesh, dst_hs, dst_vs, size)
    assert mesh0 is not None
    return img, mesh0


# ---------------------------------------------------------------------------
# Lattice overlay + padded crops
# ---------------------------------------------------------------------------

def draw_lattice(img: np.ndarray, hs: np.ndarray, vs: np.ndarray) -> np.ndarray:
    lat = img.copy()
    cq = np.array(
        [[vs[0], hs[0]], [vs[-1], hs[0]], [vs[-1], hs[-1]], [vs[0], hs[-1]]], np.int32
    )
    cv2.polylines(lat, [cq], True, (0, 255, 0), 2)
    for y in hs:
        cv2.line(
            lat,
            (int(vs[0]), int(round(y))),
            (int(vs[-1]), int(round(y))),
            (0, 220, 0),
            1,
            cv2.LINE_AA,
        )
    for x in vs:
        cv2.line(
            lat,
            (int(round(x)), int(hs[0])),
            (int(round(x)), int(hs[-1])),
            (0, 180, 255),
            1,
            cv2.LINE_AA,
        )
    return lat


def export_crops(
    cmap: np.ndarray,
    hs: np.ndarray,
    vs: np.ndarray,
    n: int,
    size: int,
    pad_frac: float,
    cells_dir: Path,
) -> tuple[list[dict], list[str], str]:
    cells_dir.mkdir(parents=True, exist_ok=True)

    def cell_rect(r, c):
        y0, y1 = hs[r], hs[r + 1]
        x0, x1 = vs[c], vs[c + 1]
        h, w = y1 - y0, x1 - x0
        py, px = pad_frac * h, pad_frac * w
        ya = max(0, int(np.floor(y0 - py)))
        yb = min(size, int(np.ceil(y1 + py)))
        xa = max(0, int(np.floor(x0 - px)))
        xb = min(size, int(np.ceil(x1 + px)))
        return xa, ya, xb, yb

    meta = []
    for r in range(n):
        for c in range(n):
            xa, ya, xb, yb = cell_rect(r, c)
            crop = cmap[ya:yb, xa:xb].copy()
            ix0 = int(round(vs[c] - xa))
            iy0 = int(round(hs[r] - ya))
            ix1 = int(round(vs[c + 1] - xa))
            iy1 = int(round(hs[r + 1] - ya))
            vis = crop.copy()
            cv2.rectangle(vis, (ix0, iy0), (ix1, iy1), (0, 220, 0), 1)
            cv2.putText(
                vis,
                f"{r},{c}",
                (4, 14),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.4,
                (0, 0, 200),
                1,
                cv2.LINE_AA,
            )
            name = f"cell_{r:02d}_{c:02d}.jpg"
            raw = f"raw_{r:02d}_{c:02d}.jpg"
            cv2.imwrite(str(cells_dir / name), vis)
            cv2.imwrite(str(cells_dir / raw), crop)
            meta.append(
                {
                    "r": r,
                    "c": c,
                    "file": name,
                    "raw": raw,
                    "xyxy": [xa, ya, xb, yb],
                    "inner": [ix0, iy0, ix1, iy1],
                }
            )

    batch_names = []
    out_dir = cells_dir.parent
    for rows in [(0, 1, 2), (3, 4, 5), (6, 7, 8), (9, 10, 11)]:
        if rows[-1] >= n:
            break
        row_imgs = []
        for r in rows:
            tiles = []
            for c in range(n):
                im = cv2.imread(str(cells_dir / f"cell_{r:02d}_{c:02d}.jpg"))
                tiles.append(cv2.resize(im, (96, 96), interpolation=cv2.INTER_AREA))
            strip = np.hstack(tiles)
            bar = np.full((22, strip.shape[1], 3), 245, np.uint8)
            cv2.putText(
                bar,
                f"row {r}",
                (6, 16),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (0, 0, 180),
                1,
                cv2.LINE_AA,
            )
            row_imgs.append(np.vstack([bar, strip]))
        mosaic = np.vstack(row_imgs)
        name = f"batch_rows_{rows[0]}_{rows[2]}.jpg"
        cv2.imwrite(str(out_dir / name), mosaic)
        batch_names.append(name)

    tiles = []
    for r in range(n):
        row = []
        for c in range(n):
            im = cv2.imread(str(cells_dir / f"raw_{r:02d}_{c:02d}.jpg"))
            row.append(cv2.resize(im, (72, 72), interpolation=cv2.INTER_AREA))
        tiles.append(np.hstack(row))
    full = np.vstack(tiles)
    mosaic_name = "padded_mosaic.jpg"
    cv2.imwrite(str(out_dir / mosaic_name), full)
    return meta, batch_names, mosaic_name


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def run(
    map_path: Path,
    out_dir: Path,
    n: int = 12,
    size: int = 840,
    pad_frac_lattice: float = 0.035,
    pad_frac_crops: float = 0.2,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    cells_dir = out_dir / "cells"

    raw = cv2.imread(str(map_path))
    if raw is None:
        raise SystemExit(f"failed to read map: {map_path}")
    top = board_region(raw)

    outers, content, candidates = detect_outers_and_corners(top, n=n)
    pad_corners = pad_corners_from_content(content, pad_frac_lattice)
    persp = perspective_pad(top, pad_corners, size)

    dst_hs, dst_vs = fixed_lattice(size, n, pad_frac_lattice)
    warped, mesh0 = straighten_cmap(persp, dst_hs, dst_vs, size, passes=4)

    lat = draw_lattice(warped, dst_hs, dst_vs)
    cv2.imwrite(str(out_dir / "cmap_square.jpg"), warped)
    cv2.imwrite(str(out_dir / "cmap_lattice.jpg"), lat)

    cq = np.array(
        [
            [dst_vs[0], dst_hs[0]],
            [dst_vs[-1], dst_hs[0]],
            [dst_vs[-1], dst_hs[-1]],
            [dst_vs[0], dst_hs[-1]],
        ],
        np.float32,
    )
    handoff = {
        "status": STATUS,
        "n": n,
        "size": size,
        "pad_frac": pad_frac_lattice,
        "hs": dst_hs.tolist(),
        "vs": dst_vs.tolist(),
        "content_quad_in_crop": cq.tolist(),
        "content_outers_src": outers,
        "pad_corners_src": pad_corners.tolist(),
        "content_corners_src": content.tolist(),
        "curve_stats": {
            "top_dy_src": float(mesh0[0, -1, 1] - mesh0[0, 0, 1]),
            "bot_dy_src": float(mesh0[-1, -1, 1] - mesh0[-1, 0, 1]),
            "left_dx_src": float(mesh0[-1, 0, 0] - mesh0[0, 0, 0]),
            "bot_left_y_src": float(mesh0[-1, 0, 1]),
        },
        "note": "Full H+V mesh with pad-ring extrapolation (fixes BL ghost border). Deterministic CV.",
        "method": METHOD,
        "deterministic": True,
        "candidates": candidates,
    }
    (out_dir / "cmap_square_handoff.json").write_text(json.dumps(handoff, indent=2))

    meta, batches, mosaic = export_crops(
        warped, dst_hs, dst_vs, n, size, pad_frac_crops, cells_dir
    )
    crops = {
        "status": "CROPS_READY",
        "n": n,
        "size": size,
        "pad_frac": pad_frac_crops,
        "hs": dst_hs.tolist(),
        "vs": dst_vs.tolist(),
        "cells_dir": "cells/",
        "cells": meta,
        "batches": batches,
        "mosaic": mosaic,
        "note": "20% pad so multi-cell edges visible; row mosaics for span confirm.",
        "cmap_status": STATUS,
    }
    (out_dir / "crops_handoff.json").write_text(json.dumps(crops, indent=2))

    return {
        "hs": dst_hs,
        "vs": dst_vs,
        "n_cells": len(meta),
        "outers": outers,
        "warped": warped,
        "handoff": handoff,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Step 3.1–3.3 cmap square + lattice + padded crops")
    ap.add_argument("--map", required=True, help="START_map.jpg (full page or board crop)")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--n", type=int, default=12)
    ap.add_argument("--size", type=int, default=840)
    ap.add_argument("--pad-frac-lattice", type=float, default=0.035)
    ap.add_argument("--pad-frac-crops", type=float, default=0.2)
    args = ap.parse_args()

    result = run(
        Path(args.map),
        Path(args.out_dir),
        n=args.n,
        size=args.size,
        pad_frac_lattice=args.pad_frac_lattice,
        pad_frac_crops=args.pad_frac_crops,
    )
    print(
        f"wrote {args.out_dir}  cells={result['n_cells']}  "
        f"outers={result['outers']}  "
        f"hs[0]={result['hs'][0]:.4f} hs[-1]={result['hs'][-1]:.4f}"
    )


if __name__ == "__main__":
    main()
