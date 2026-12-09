
"""Deterministic grid ladder from morph covers.

1. Peak-pick morph cover
2. Robust cell period = median of main gap cluster
3. Maximal period-consistent peak chain (desk/crop-edge gap rejects trailing peak)
4. Refine outers:
   - Both endpoints → darkness COM inside morph island (stroke center).
   Crop must include the real top wall (fit on parchment, not a clipped isolate).
5. Place n_cells+1 lines: exact chain if length matches, else even lattice between outers
"""
from __future__ import annotations
import numpy as np
import cv2


def morph_covers(crop):
    H, W = crop.shape[:2]
    g = cv2.createCLAHE(3.0, (8, 8)).apply(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY))
    bw = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 8)
    Hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(50, W // 10), 1))
    Vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(50, H // 10)))
    h_m = cv2.morphologyEx(bw, cv2.MORPH_OPEN, Hk)
    v_m = cv2.morphologyEx(bw, cv2.MORPH_OPEN, Vk)
    cover_h = (h_m[:, W // 12 : W - W // 12] > 0).mean(axis=1).astype(np.float64)
    cover_v = (v_m[H // 12 : H - H // 12, :] > 0).mean(axis=0).astype(np.float64)
    dark_h = (255.0 - g[:, W // 12 : W - W // 12].astype(np.float64)).mean(axis=1)
    dark_v = (255.0 - g[H // 12 : H - H // 12, :].astype(np.float64)).mean(axis=0)
    return cover_h, cover_v, dark_h, dark_v


def local_maxima(arr, thr, min_sep):
    peaks = []
    for i in range(1, len(arr) - 1):
        if arr[i] >= thr and arr[i] >= arr[i - 1] and arr[i] >= arr[i + 1]:
            if not peaks or i - peaks[-1] >= min_sep:
                peaks.append(i)
            elif arr[i] > arr[peaks[-1]]:
                peaks[-1] = i
    return peaks


def robust_period(gaps, min_p=20, max_p=120):
    gaps = np.asarray(gaps, float)
    gaps = gaps[(gaps >= min_p) & (gaps <= max_p)]
    if len(gaps) == 0:
        return None
    med = float(np.median(gaps))
    good = gaps[(gaps >= 0.75 * med) & (gaps <= 1.25 * med)]
    return float(np.median(good if len(good) else gaps))


def maximal_periodic_chain(peaks, period, gap_tol=0.28):
    if not peaks:
        return []
    best, cur = [peaks[0]], [peaks[0]]
    for a, b in zip(peaks, peaks[1:]):
        if abs((b - a) - period) <= gap_tol * period:
            cur.append(b)
        else:
            if len(cur) > len(best):
                best = cur
            cur = [b]
    if len(cur) > len(best):
        best = cur
    return best


def cover_island(cover, peak, thr=None):
    if thr is None:
        thr = max(0.15, 0.5 * float(cover[peak]))
    a = b = int(peak)
    while a > 0 and cover[a - 1] >= thr:
        a -= 1
    while b < len(cover) - 1 and cover[b + 1] >= thr:
        b += 1
    return a, b


def refine_outer_com(cover, dark, peak):
    """Darkness COM inside the morph island."""
    a, b = cover_island(cover, peak)
    ys = np.arange(a, b + 1)
    w = np.clip(dark[a:b + 1], 0, None)
    if float(w.sum()) <= 1e-6:
        return int(peak), (a, b)
    return int(round(float(np.average(ys, weights=w)))), (a, b)


def refine_top_outer(cover, dark, peak):
    """Top outer = half-max darkness crossing from above into the stroke.

    COM sits mid/low on a thick top border; half-max from the upper side
    lands on the visible outer edge. Bottom stays on COM.
    """
    a, b = cover_island(cover, peak, thr=max(0.08, 0.25 * float(cover[peak])))
    lo = max(0, a - 8)
    base = float(np.percentile(dark[lo:peak], 20))
    half = base + 0.5 * (float(dark[peak]) - base)
    ys = np.where(dark[lo:peak + 1] >= half)[0]
    y = int(lo + ys[0]) if len(ys) else int(a)
    return y, (a, b)


def even_lattice(top, bot, n_cells):
    n_lines = n_cells + 1
    ph = (bot - top) / n_cells
    return [int(top if k == 0 else bot if k == n_lines - 1 else round(top + k * ph))
            for k in range(n_lines)]


def fit_ladder(cover, dark, n_cells, axis_name='H'):
    thr = float(np.clip(np.percentile(cover, 70) * 0.45, 0.12, 0.28))
    peaks = local_maxima(cover, thr, min_sep=8)
    if len(peaks) < 3:
        peaks = local_maxima(cover, thr * 0.7, min_sep=6)
    period = robust_period(np.diff(peaks))
    if period is None:
        raise RuntimeError(f'{axis_name}: no period')
    chain = maximal_periodic_chain(peaks, period, gap_tol=0.28)
    if len(chain) < max(3, n_cells - 1):
        chain = maximal_periodic_chain(peaks, period, gap_tol=0.35)
    rejected = [p for p in peaks if chain and p > chain[-1]]

    top_raw, bot_raw = int(chain[0]), int(chain[-1])
    # Axis-aware: for V, "top" is left (leading edge) and "bot" is right (COM)
    top, top_isl = refine_outer_com(cover, dark, top_raw)
    bot, bot_isl = refine_outer_com(cover, dark, bot_raw)
    if bot <= top:
        top, bot = top_raw, bot_raw

    if len(chain) == n_cells + 1:
        # Keep interior peaks; only replace endpoints with refined outers.
        lines = [int(p) for p in chain]
        lines[0], lines[-1] = top, bot
        # Guard monotone if refine moved an outer past a neighbor
        if lines[1] <= lines[0]:
            lines[0] = min(lines[0], lines[1] - 1)
        if lines[-1] <= lines[-2]:
            lines[-1] = max(lines[-1], lines[-2] + 1)
        mode = 'chain_exact_endpoints_refined'
    else:
        lines = even_lattice(top, bot, n_cells)
        mode = 'chain_outers_even_lattice'

    return lines, {
        'axis': axis_name, 'thr': thr, 'peaks': peaks, 'period': period,
        'chain': chain, 'rejected_after_chain': rejected, 'mode': mode,
        'top_raw': top_raw, 'bot_raw': bot_raw, 'top': top, 'bot': bot,
        'top_island': list(top_isl), 'bot_island': list(bot_isl),
        'lines': lines, 'n_cells': n_cells,
    }


def fit_grid_lines(crop, n_cells=9):
    cover_h, cover_v, dark_h, dark_v = morph_covers(crop)
    h_lines, h_meta = fit_ladder(cover_h, dark_h, n_cells, 'H')
    v_lines, v_meta = fit_ladder(cover_v, dark_v, n_cells, 'V')
    return h_lines, v_lines, {'H': h_meta, 'V': v_meta}
