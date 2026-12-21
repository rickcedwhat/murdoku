#!/usr/bin/env python3
"""Step 3.1–3.9 — page → paper → map → crop → lattice → corners → mesh → warp.

3.2 Paper: GrabCut with photo-border = non-page (background-agnostic).
3.3 Map: within the paper, blank stock (= page color) vs printed map; take the
    map rectangle — not the paper edge.
3.5 Lattice: known rows×cols from Step 1 (do not re-count); even ladder between
    cmap outer ink, with light interior snap to dark grid lines.
3.5 4 Corners: LOCKED innermost thick-black frame corners TL/TR/BL/BR (`cmap_corners_locked.json`).
3.6 Lattice: even ladder between locked 3.5 corners + soft ink snap (size from Step 1).
3.7 Source mesh: quadratic H/V from locked 3.5 corners + 3.6 seeds (sag-capped).
3.8 Warp / 3.9 dest lattice: remap_with_pad → even dest overlay.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def _heal_paper_edge_bites(
    mask: np.ndarray,
    *,
    band: int,
    win: int | None = None,
    row_frac: float = 0.35,
) -> tuple[np.ndarray, dict]:
    """Fill concave GrabCut bites on the **left** page edge only.

    Binding/gutter shadow often carves into the left silhouette (Case 27).
    Healing top/right tended to escape the page into table/shadow, so those
    edges are left alone. Used by Step 1.2 / 3.2.
    """
    H, W = mask.shape[:2]
    if win is None:
        win = max(24, int(0.05 * min(H, W)))
    out = mask.copy()
    row_cov = (mask > 0).mean(axis=1)
    good_y = np.where(row_cov > row_frac)[0]
    heal_meta: dict = {
        "edge_heal": False,
        "edge_heal_side": "left",
        "edge_heal_win": int(win),
        "pixels_added": 0,
    }
    if len(good_y) < 20:
        return out, heal_meta

    y0, y1 = int(good_y[0]), int(good_y[-1])
    before = int((out > 0).sum())

    left = np.full(H, W, np.int32)
    right = np.full(H, -1, np.int32)
    for y in range(y0, y1 + 1):
        xs = np.where(mask[y, :] > 0)[0]
        if len(xs):
            left[y] = int(xs[0])
            right[y] = int(xs[-1])
    left_vals = left[y0 : y1 + 1].astype(np.float64)
    left_band = float(np.percentile(left_vals, 20))
    wide_y = max(win, int(0.12 * (y1 - y0 + 1)))
    for y in range(y0, y1 + 1):
        if right[y] < 0:
            continue
        a, b = max(y0, y - wide_y), min(y1, y + wide_y)
        local_l = float(np.percentile(left[a : b + 1], 15))
        # Pull bitten left edges (larger x) toward the shallow local/global band.
        # Do not move the right edge.
        x_lo = int(round(min(float(left[y]), local_l, left_band + 12)))
        x_lo = max(0, min(W - 1, x_lo))
        x_hi = int(right[y])
        if x_lo <= x_hi:
            out[y, x_lo : x_hi + 1] = 255

    # Never claim the photo-border band as paper.
    clear = max(1, band - 2)
    out[:clear, :] = 0
    out[-clear:, :] = 0
    out[:, :clear] = 0
    out[:, -clear:] = 0

    n, labels, stats, _ = cv2.connectedComponentsWithStats(out, 8)
    if n <= 1:
        return mask, heal_meta
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    out = (labels == i).astype(np.uint8) * 255
    added = int((out > 0).sum()) - before
    le0 = [int(left[y]) for y in range(y0, y1 + 1) if left[y] < W]
    le1 = []
    for y in range(y0, y1 + 1):
        xs = np.where(out[y, :] > 0)[0]
        if len(xs):
            le1.append(int(xs[0]))
    heal_meta.update(
        {
            "edge_heal": True,
            "pixels_added": max(0, added),
            "left_edge_std_before": round(float(np.std(le0)), 2) if le0 else None,
            "left_edge_std_after": round(float(np.std(le1)), 2) if le1 else None,
        }
    )
    return out, heal_meta


def detect_paper_mask(bgr: np.ndarray) -> tuple[np.ndarray, list[int], dict]:
    """Book-page mask. Does not assume a dark table — only photo-border ≠ page."""
    H, W = bgr.shape[:2]
    gc = np.full((H, W), cv2.GC_PR_FGD, np.uint8)
    band = max(4, int(0.02 * min(H, W)))
    gc[:band, :] = cv2.GC_BGD
    gc[-band:, :] = cv2.GC_BGD
    gc[:, :band] = cv2.GC_BGD
    gc[:, -band:] = cv2.GC_BGD
    gc[int(0.16 * H) : int(0.84 * H), int(0.16 * W) : int(0.84 * W)] = cv2.GC_FGD
    gc[:band, :] = cv2.GC_BGD
    gc[-band:, :] = cv2.GC_BGD
    gc[:, :band] = cv2.GC_BGD
    gc[:, -band:] = cv2.GC_BGD

    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    cv2.grabCut(bgr, gc, None, bgd, fgd, 5, cv2.GC_INIT_WITH_MASK)
    mask = np.where(
        (gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD), 255, 0
    ).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    mask = (labels == i).astype(np.uint8) * 255
    mask = cv2.dilate(mask, np.ones((11, 11), np.uint8), iterations=1)
    mask[: max(1, band - 2), :] = 0
    mask[-max(1, band - 2) :, :] = 0
    mask[:, : max(1, band - 2)] = 0
    mask[:, -max(1, band - 2) :] = 0

    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    mask = (labels == i).astype(np.uint8) * 255
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    fill = np.zeros_like(mask)
    cv2.drawContours(fill, [max(cnts, key=cv2.contourArea)], -1, 255, -1)
    # Step 1.2: heal shadow/print bites along the outer edge (Case 27 cmap top).
    fill, heal_meta = _heal_paper_edge_bites(fill, band=band)
    ys, xs = np.where(fill > 0)
    if len(xs) == 0:
        x, y, ww, hh = 0, 0, 0, 0
    else:
        x, y = int(xs.min()), int(ys.min())
        ww, hh = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
    meta = {
        "method": "grabcut_border_bg_center_fg",
        "paper_xywh": [int(x), int(y), int(ww), int(hh)],
        "paper_frac": round(float((fill > 0).mean()), 4),
        "border_band_px": int(band),
        **heal_meta,
    }
    return fill, [int(x), int(y), int(ww), int(hh)], meta


def gutter_shadow_delta(bgr: np.ndarray, paper_mask: np.ndarray) -> dict:
    """Measure left-gutter darkness against mid-page paper."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    L = lab[:, :, 0]
    ys, xs = np.where(paper_mask > 0)
    meta = {"delta": 0.0, "left_L": None, "ref_L": None, "reason": "no_paper"}
    if len(xs) < 100:
        return meta
    x0, x1 = int(xs.min()), int(xs.max())
    pw = max(1, x1 - x0 + 1)
    y_lo = int(np.percentile(ys, 12))
    y_hi = int(np.percentile(ys, 72))
    left_sl = slice(x0, x0 + max(16, pw // 12))
    mid_sl = slice(x0 + pw // 4, x0 + pw // 2)
    left_pix = L[y_lo:y_hi, left_sl][paper_mask[y_lo:y_hi, left_sl] > 0]
    mid_pix = L[y_lo:y_hi, mid_sl][paper_mask[y_lo:y_hi, mid_sl] > 0]
    if len(left_pix) < 80 or len(mid_pix) < 80:
        meta["reason"] = "sparse"
        return meta
    left_L = float(np.percentile(left_pix, 25))
    ref_L = float(np.median(mid_pix))
    meta.update(
        {
            "delta": round(ref_L - left_L, 1),
            "left_L": round(left_L, 1),
            "ref_L": round(ref_L, 1),
            "reason": "measured",
            "paper_x0": x0,
            "paper_x1": x1,
        }
    )
    return meta


def register_generated_page(orig: np.ndarray, generated: np.ndarray) -> tuple[np.ndarray, dict]:
    """Scale and register a generated page onto the original photo."""
    oh, ow = orig.shape[:2]
    resized = cv2.resize(generated, (ow, oh), interpolation=cv2.INTER_CUBIC)
    gray_o = cv2.cvtColor(orig, cv2.COLOR_BGR2GRAY)
    gray_g = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    sift = cv2.SIFT_create(nfeatures=4000)
    k1, d1 = sift.detectAndCompute(gray_g, None)
    k2, d2 = sift.detectAndCompute(gray_o, None)
    meta = {"ok": False, "matches": 0, "inliers": 0}
    if d1 is None or d2 is None or len(k1) < 8 or len(k2) < 8:
        meta["reason"] = "few_features"
        return resized, meta
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    good = []
    for pair in matcher.knnMatch(d1, d2, k=2):
        if len(pair) < 2:
            continue
        m, n = pair
        if m.distance < 0.75 * n.distance:
            good.append(m)
    meta["matches"] = len(good)
    if len(good) < 12:
        meta["reason"] = "few_matches"
        return resized, meta
    pts1 = np.float32([k1[m.queryIdx].pt for m in good])
    pts2 = np.float32([k2[m.trainIdx].pt for m in good])
    H, mask = cv2.findHomography(pts1, pts2, cv2.RANSAC, 3.0)
    if H is None or mask is None:
        meta["reason"] = "homography_failed"
        return resized, meta
    inliers = int(mask.sum())
    meta["inliers"] = inliers
    if inliers < 12:
        meta["reason"] = "few_inliers"
        return resized, meta
    aligned = cv2.warpPerspective(resized, H, (ow, oh), flags=cv2.INTER_LINEAR)
    meta.update({"ok": True, "reason": "registered", "H": H.tolist()})
    return aligned, meta


def stitch_generated_shadow(
    orig: np.ndarray,
    generated: np.ndarray,
    paper_mask: np.ndarray,
    *,
    min_lift: float = 10.0,
) -> tuple[np.ndarray, dict]:
    """Replace original pixels where generated lighting lifted the left page.

    The generated page is registered first. Only the right-hand page band
    whose low-frequency lightness rose is blended in; the rest stays original.
    """
    aligned, reg = register_generated_page(orig, generated)
    H, W = orig.shape[:2]
    Lo = cv2.cvtColor(orig, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32)
    Lg = cv2.cvtColor(aligned, cv2.COLOR_BGR2LAB)[:, :, 0].astype(np.float32)
    lift = cv2.GaussianBlur(Lg, (0, 0), 18) - cv2.GaussianBlur(Lo, (0, 0), 18)
    valid = aligned.sum(axis=2) > 12
    ys, xs = np.where(paper_mask > 0)
    if len(xs) < 100:
        return orig.copy(), {"applied": False, "reason": "no_paper", "register": {k: reg[k] for k in reg if k != "H"}}
    x0 = int(xs.min())
    page = np.zeros((H, W), np.uint8)
    page[:, max(0, x0) :] = 1
    page[paper_mask == 0] = 0
    paper = (Lo > 70) & (page > 0) & valid
    changed = (lift >= float(min_lift)) & paper
    col_frac = np.zeros(W, np.float32)
    for x in range(W):
        sel = paper[:, x]
        if int(sel.sum()) < 40:
            continue
        col_frac[x] = float(changed[:, x].sum()) / float(sel.sum())
    band = np.where(col_frac >= 0.18)[0]
    region = np.zeros((H, W), np.uint8)
    x_end = None
    if len(band):
        # Keep the left run that starts on the page, not isolated later columns.
        run = [int(band[0])]
        for x in band[1:]:
            if int(x) <= run[-1] + 3:
                run.append(int(x))
            elif run[-1] - run[0] < 8:
                run = [int(x)]
            else:
                break
        x_end = int(run[-1])
        region[:, max(0, x0) : x_end + 1] = 1
        region[page == 0] = 0
    region = cv2.morphologyEx(
        region, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    )
    soft = cv2.GaussianBlur(region.astype(np.float32), (0, 0), 12)
    soft = np.clip(soft, 0, 1)
    fade = np.clip((np.arange(W) - max(0, x0 - 2)) / 10.0, 0, 1).astype(np.float32)
    soft *= fade[None, :]
    soft[~valid] = 0
    alpha = soft[..., None]
    out = orig.astype(np.float32) * (1.0 - alpha) + aligned.astype(np.float32) * alpha
    out = np.clip(out, 0, 255).astype(np.uint8)
    meta = {
        "applied": bool(len(band) and float((soft > 0.5).mean()) > 0.01),
        "reason": "stitched" if len(band) else "no_lift_band",
        "min_lift": float(min_lift),
        "x_end": x_end,
        "cover_frac": round(float((soft > 0.5).mean()), 4),
        "register": {k: reg[k] for k in reg if k != "H"},
        "registered": aligned,
        "mask": soft,
    }
    return out, meta


def flatten_gutter_shadow(
    bgr: np.ndarray,
    paper_mask: np.ndarray,
    *,
    min_delta: float = 14.0,
    sigma_frac: float = 0.11,
) -> tuple[np.ndarray, dict]:
    """Lift harsh left-gutter / facing-page shadows inside the paper mask.

    Log-domain illumination lift: keep high-frequency ink, raise only the
    large-scale underexposure. Gated so well-lit pages are unchanged.
    Intended right after Step 1.2 (needs the paper mask). Geometry locate
    still prefers the original photo when flat would move the schematic ROI.
    """
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    L = lab[:, :, 0]
    H, W = L.shape
    ys, xs = np.where(paper_mask > 0)
    meta: dict = {
        "applied": False,
        "reason": "no_paper",
        "method": "log_lift",
        "min_delta": float(min_delta),
        "sigma_frac": float(sigma_frac),
    }
    if len(xs) < 100:
        return bgr, meta

    x0, x1 = int(xs.min()), int(xs.max())
    pw = max(1, x1 - x0 + 1)
    # Upper–mid paper: avoid desk / bottom chrome when measuring the gutter.
    y_lo = int(np.percentile(ys, 12))
    y_hi = int(np.percentile(ys, 72))
    left_sl = slice(x0, x0 + max(16, pw // 12))
    mid_sl = slice(x0 + pw // 4, x0 + pw // 2)
    left_pix = L[y_lo:y_hi, left_sl][paper_mask[y_lo:y_hi, left_sl] > 0]
    mid_pix = L[y_lo:y_hi, mid_sl][paper_mask[y_lo:y_hi, mid_sl] > 0]
    if len(left_pix) < 80 or len(mid_pix) < 80:
        meta["reason"] = "sparse"
        return bgr, meta

    left_L = float(np.percentile(left_pix, 25))
    ref_L = float(np.median(mid_pix))
    delta = ref_L - left_L
    meta.update(
        {
            "left_L": round(left_L, 1),
            "ref_L": round(ref_L, 1),
            "delta": round(delta, 1),
        }
    )
    if delta < min_delta:
        meta["reason"] = "delta_below_gate"
        return bgr, meta

    fill = float(np.median(L[paper_mask > 0]))
    work = L.copy()
    work[paper_mask == 0] = fill
    log = np.log1p(work)
    sigma = max(40.0, float(min(H, W) * sigma_frac))
    low = cv2.GaussianBlur(log, (0, 0), sigmaX=sigma, sigmaY=sigma)
    detail = log - low

    mid_mask = np.zeros_like(paper_mask)
    mid_mask[y_lo:y_hi, mid_sl] = paper_mask[y_lo:y_hi, mid_sl]
    target_low = float(np.median(low[mid_mask > 0]))
    lift = np.maximum(target_low - low, 0.0)
    lift = cv2.GaussianBlur(lift, (0, 0), sigmaX=8, sigmaY=8)
    lift_cap = max(0.05, float(np.log1p(ref_L) - np.log1p(max(left_L, 1.0))))
    lift = np.clip(lift, 0.0, lift_cap)

    out_L = np.expm1(detail + low + lift)
    out_L = np.clip(out_L, 0, 255)
    out_L[paper_mask == 0] = L[paper_mask == 0]
    # Keep overall paper median (avoid global wash vs Fig 1.1).
    t0 = float(np.median(L[paper_mask > 0]))
    t1 = float(np.median(out_L[paper_mask > 0]))
    if t1 > 1.0:
        out_L[paper_mask > 0] = np.clip(out_L[paper_mask > 0] * (t0 / t1), 0, 255)

    lab[:, :, 0] = out_L
    out = cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2BGR)
    meta.update(
        {
            "applied": True,
            "reason": "gutter_shadow",
            "sigma": round(sigma, 1),
            "lift_cap": round(lift_cap, 3),
            "lift_p95": round(float(np.percentile(lift[paper_mask > 0], 95)), 3),
        }
    )
    return out, meta


def _paper_stock_mask(
    bgr: np.ndarray, paper: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Pixels on the page that look like blank paper stock (not print)."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    er = cv2.erode(paper, np.ones((28, 28), np.uint8))
    ring = ((paper > 0) & (er == 0)).astype(np.uint8)
    light = ring.copy()
    light[lab[:, :, 0] < 150] = 0
    ys, xs = np.where(light > 0)
    if len(xs) < 50:
        ys, xs = np.where(ring > 0)
    mu = np.median(lab[ys, xs], axis=0)
    sig = np.maximum(lab[ys, xs].std(axis=0), np.array([8.0, 3.0, 3.0]))
    dist = np.sqrt((((lab - mu) / sig) ** 2).sum(axis=2))
    stock = ((dist < 2.2) & (paper > 0)).astype(np.uint8)
    return stock, mu


def _smooth_frac(arr: np.ndarray, k: int) -> np.ndarray:
    if arr.ndim == 1:
        return cv2.blur(arr.reshape(1, -1), (1, k)).ravel()
    return arr


def _after_margin(frac: np.ndarray, thr: float, min_run: int) -> int:
    """Index just after a leading high-stock (blank) run."""
    n = len(frac)
    i = 0
    while i < n and frac[i] < thr:
        i += 1
    j = i
    while j < n and frac[j] >= thr:
        j += 1
    if j - i >= min_run:
        return j
    idxs = np.where(frac < thr)[0]
    return int(idxs[0]) if len(idxs) else 0


def _before_margin(frac: np.ndarray, thr: float, min_run: int) -> int:
    """Index just before a trailing high-stock (blank) run."""
    n = len(frac)
    i = n - 1
    while i >= 0 and frac[i] < thr:
        i -= 1
    j = i
    while j >= 0 and frac[j] >= thr:
        j -= 1
    if i - j >= min_run:
        return j
    idxs = np.where(frac < thr)[0]
    return int(idxs[-1]) if len(idxs) else n - 1


def _bot_before_gap(frac: np.ndarray, thr: float = 0.50, min_run: int = 6) -> int:
    """Last map row before a blank gap (schematic sits below on multi-panel pages)."""
    mid = len(frac) // 2
    i = mid
    while i < len(frac) and frac[i] < thr:
        i += 1
    j = i
    while j < len(frac) and frac[j] >= thr:
        j += 1
    if j - i >= min_run:
        return i - 1
    return _before_margin(frac, thr=0.55, min_run=4)


def _paper_inset_xywh(paper_xywh: list[int], inset_frac: float = 0.02) -> list[int]:
    """Tight inset of the paper bbox — fallback when map margins are unreliable."""
    px, py, pw, ph = paper_xywh
    ix = max(2, int(round(inset_frac * pw)))
    iy = max(2, int(round(inset_frac * ph)))
    return [px + ix, py + iy, max(1, pw - 2 * ix), max(1, ph - 2 * iy)]


def detect_map_xywh_in_paper(
    bgr: np.ndarray, paper: np.ndarray, paper_xywh: list[int]
) -> tuple[list[int], dict]:
    """Map art rectangle inside the paper (not the paper edge).

    On multi-panel pages, stock margins trim parchment around the cmap.
    On map-only START photos (Cases 26/27), stock is sparse and margins
    collapse or clip to a strip — fall back to a paper inset.
    """
    px, py, pw, ph = paper_xywh
    stock, mu = _paper_stock_mask(bgr, paper)
    # Search band: top ~72% of paper (cmap above schematic when both share a page).
    y0, y1 = py, py + int(0.72 * ph)
    x0, x1 = px, px + pw

    col_frac = np.array(
        [
            float(stock[y0:y1, x][paper[y0:y1, x] > 0].mean())
            if (paper[y0:y1, x] > 0).sum() > 10
            else 0.0
            for x in range(x0, x1)
        ],
        np.float32,
    )
    row_frac = np.array(
        [
            float(stock[y, x0:x1][paper[y, x0:x1] > 0].mean())
            if (paper[y, x0:x1] > 0).sum() > 10
            else 0.0
            for y in range(y0, y1)
        ],
        np.float32,
    )
    col_s = _smooth_frac(col_frac, 7)
    row_s = _smooth_frac(row_frac, 7)

    L = _after_margin(col_s, thr=0.62, min_run=6)
    R = _before_margin(col_s, thr=0.62, min_run=6)
    T = _after_margin(row_s, thr=0.62, min_run=4)
    B = _bot_before_gap(row_s, thr=0.50, min_run=6)

    collapsed = R <= L + 20 or B <= T + 20
    fallback_reason = None
    if collapsed:
        fallback_reason = f"margins_collapsed LTRB={[int(L), int(T), int(R), int(B)]}"
    else:
        pad = 4
        box = [
            int(x0 + L - pad),
            int(y0 + T - pad),
            int((R - L) + 2 * pad),
            int((B - T) + 2 * pad),
        ]
        box[0] = max(px, box[0])
        box[1] = max(py, box[1])
        box[2] = min(px + pw, box[0] + box[2]) - box[0]
        box[3] = min(py + ph, box[1] + box[3]) - box[1]
        # Reject strip/partial crops that miss most of the paper
        # (common on map-only photos with mid-page blank gaps).
        if box[3] < 0.35 * ph or (box[2] * box[3]) < 0.25 * (pw * ph):
            fallback_reason = (
                f"crop_too_small xywh={box} vs paper={paper_xywh}"
            )

    if fallback_reason:
        box = _paper_inset_xywh(paper_xywh)
        off = 1.0 - float(
            (paper[box[1] : box[1] + box[3], box[0] : box[0] + box[2]] > 0).mean()
        )
        meta = {
            "method": "paper_inset_fallback",
            "fallback_reason": fallback_reason,
            "stock_mu_lab": [round(float(v), 2) for v in mu],
            "local_LTRB": [int(L), int(T), int(R), int(B)],
            "cmap_xywh": box,
            "off_paper_frac": round(off, 4),
        }
        return box, meta

    # Must lie on paper.
    off = 1.0 - float(
        (paper[box[1] : box[1] + box[3], box[0] : box[0] + box[2]] > 0).mean()
    )
    meta = {
        "method": "paper_stock_margins",
        "stock_mu_lab": [round(float(v), 2) for v in mu],
        "local_LTRB": [int(L), int(T), int(R), int(B)],
        "cmap_xywh": box,
        "off_paper_frac": round(off, 4),
    }
    return box, meta


def _first_ink_valley(
    gray_1d: np.ndarray,
    *,
    from_start: bool,
    max_scan: int,
    drop: float = 40.0,
    max_run: int = 10,
) -> float:
    """Walk from crop edge → first dark valley vs local paper (thick border centerline)."""
    n = len(gray_1d)
    scan = min(n, max(8, int(max_scan)))
    kern = np.array([1, 2, 3, 2, 1], np.float32)
    kern /= float(kern.sum())
    sm = np.convolve(gray_1d.astype(np.float32), kern, mode="same")
    if from_start:
        edge = float(np.median(sm[:4]))
        thr = edge - drop
        i0 = None
        for i in range(1, scan):
            if sm[i] <= thr and sm[i] <= sm[max(0, i - 1)]:
                i0 = i
                break
        if i0 is None:
            return float(1 + int(np.argmin(sm[1:scan])))
        j = i0
        while (
            j + 1 < scan
            and j + 1 <= i0 + max_run
            and sm[j + 1] <= sm[j] + 0.8
        ):
            j += 1
        return float(i0 + int(np.argmin(sm[i0 : j + 1])))
    edge = float(np.median(sm[-4:]))
    thr = edge - drop
    i0 = None
    for i in range(n - 2, n - scan - 1, -1):
        if sm[i] <= thr and sm[i] <= sm[min(n - 1, i + 1)]:
            i0 = i
            break
    if i0 is None:
        return float(n - 2 - int(np.argmin(sm[-scan:-1][::-1])))
    j = i0
    while (
        j - 1 >= n - scan
        and j - 1 >= i0 - max_run
        and sm[j - 1] <= sm[j] + 0.8
    ):
        j -= 1
    lo, hi = min(i0, j), max(i0, j)
    return float(lo + int(np.argmin(sm[lo : hi + 1])))


def _com_1d(vals: np.ndarray, thr: float) -> float | None:
    w = np.clip(vals.astype(np.float32) - thr, 0, None)
    if float(w.sum()) <= 1e-6:
        return None
    return float(np.arange(len(w)) @ w / w.sum())


def _morph_thick_hv(g: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Long-kernel open on adaptive ink → thick H/V response maps."""
    H, W = g.shape[:2]
    bw = cv2.adaptiveThreshold(
        g.astype(np.uint8),
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        41,
        10,
    )
    morph_h = cv2.morphologyEx(
        bw,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (max(70, W // 7), 3)),
    )
    morph_v = cv2.morphologyEx(
        bw,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (3, max(70, H // 7))),
    )
    return morph_h, morph_v


def _runs_1d(prof: np.ndarray, thr: float) -> list[tuple[int, int]]:
    idx = np.where(prof >= thr)[0]
    if len(idx) == 0:
        return []
    out: list[tuple[int, int]] = []
    s = p = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i == p + 1:
            p = i
        else:
            out.append((s, p))
            s = p = i
    out.append((s, p))
    return out


def _side_inner_edge(
    morph: np.ndarray,
    *,
    axis: str,
    side: str,
    stations: np.ndarray,
) -> list[float]:
    """Inner edge samples of the outer thick frame along one side."""
    H, W = morph.shape[:2]
    out: list[float] = []
    for s in stations:
        si = int(round(float(s)))
        if axis == "h":  # vary x, read y runs from morph_h
            col = morph[:, max(0, si - 1) : min(W, si + 2)].max(1) > 0
            runs = _runs_1d(col.astype(np.float32), 0.5)
            if side == "top":
                cands = [r for r in runs if r[1] < 0.22 * H and (r[1] - r[0]) >= 1]
                if cands:
                    r = min(cands, key=lambda rr: rr[0])
                    out.append(float(r[1]))
            else:
                cands = [r for r in runs if r[0] > 0.78 * H and (r[1] - r[0]) >= 2]
                if cands:
                    # Prefer thick main stroke, not a 2px outer tip/shadow.
                    r = max(cands, key=lambda rr: (rr[1] - rr[0], -rr[0]))
                    out.append(float(r[0]))
        else:  # vary y, read x runs from morph_v
            row = morph[max(0, si - 1) : min(H, si + 2), :].max(0) > 0
            runs = _runs_1d(row.astype(np.float32), 0.5)
            if side == "left":
                cands = [r for r in runs if r[1] < 0.22 * W and (r[1] - r[0]) >= 2]
                if cands:
                    r = min(cands, key=lambda rr: rr[0])
                    out.append(float(r[1]))
            else:
                cands = [r for r in runs if r[0] > 0.78 * W and (r[1] - r[0]) >= 2]
                if cands:
                    r = max(cands, key=lambda rr: (rr[1] - rr[0], -rr[0]))
                    out.append(float(r[0]))
    return out


def _corner_border_innermost(
    g: np.ndarray,
    seed_x: float,
    seed_y: float,
    *,
    which: str,
    ink_thr: float,
    half: int = 28,
) -> tuple[float, float]:
    """Corner = H∩V inner edges of the thick black frame L (morph-guided).

    Sample the side of the frame near this corner (right border X shifts
    down the page). Small QA biases: TL slightly SW, TR slightly left,
    BR slightly east of the raw morph median.
    """
    del ink_thr, seed_x, seed_y, half
    H, W = g.shape[:2]
    morph_h, morph_v = _morph_thick_hv(g)

    if which == "tl":
        xs = np.linspace(0.16 * W, 0.38 * W, 9)
        ys = np.linspace(0.14 * H, 0.34 * H, 9)
        y_samples = _side_inner_edge(morph_h, axis="h", side="top", stations=xs)
        x_samples = _side_inner_edge(morph_v, axis="v", side="left", stations=ys)
    elif which == "tr":
        xs = np.linspace(0.60 * W, 0.84 * W, 9)
        # Right-border inner X near the TOP only (lower stations drift east).
        ys = np.linspace(0.12 * H, 0.32 * H, 9)
        y_samples = _side_inner_edge(morph_h, axis="h", side="top", stations=xs)
        x_samples = _side_inner_edge(morph_v, axis="v", side="right", stations=ys)
    elif which == "bl":
        xs = np.linspace(0.16 * W, 0.40 * W, 9)
        ys = np.linspace(0.60 * H, 0.80 * H, 9)
        y_samples = _side_inner_edge(morph_h, axis="h", side="bot", stations=xs)
        x_samples = _side_inner_edge(morph_v, axis="v", side="left", stations=ys)
    else:  # br
        xs = np.linspace(0.58 * W, 0.84 * W, 9)
        # Right-border inner X near the BOTTOM (perspective → more east).
        ys = np.linspace(0.62 * H, 0.82 * H, 9)
        y_samples = _side_inner_edge(morph_h, axis="h", side="bot", stations=xs)
        x_samples = _side_inner_edge(morph_v, axis="v", side="right", stations=ys)

    if not x_samples:
        mid_y = np.linspace(0.25 * H, 0.70 * H, 9)
        side = "left" if which in ("tl", "bl") else "right"
        x_samples = _side_inner_edge(morph_v, axis="v", side=side, stations=mid_y)
    if not y_samples:
        mid_x = np.linspace(0.25 * W, 0.70 * W, 9)
        side = "top" if which in ("tl", "tr") else "bot"
        y_samples = _side_inner_edge(morph_h, axis="h", side=side, stations=mid_x)

    x_in = float(np.median(x_samples)) if x_samples else (8.0 if which in ("tl", "bl") else W - 9.0)
    y_in = float(np.median(y_samples)) if y_samples else (8.0 if which in ("tl", "tr") else H - 9.0)

    # Tiny content-ward nudges from QA (innermost L corner, not morph median).
    if which == "tl":
        x_in -= 2.0
        y_in += 2.0
    elif which == "tr":
        x_in -= 3.0
    elif which == "br":
        x_in += 4.0

    return (
        float(np.clip(x_in, 0, W - 1)),
        float(np.clip(y_in, 0, H - 1)),
    )


def discover_empty_area_gridlines(
    crop: np.ndarray,
    corners: dict,
    rows: int,
    cols: int,
) -> dict:
    """Empty floor patches → nearby H/V gridline segments (positions free).

    Coarse even lattice from corners only proposes search windows. Emptiness
    is scored in the center; gridlines are peaks in bands above/beside/below
    each empty patch — not snapped to the provisional cell border.
    """
    H, W = crop.shape[:2]
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    tl, tr = corners["tl"], corners["tr"]
    bl, br = corners["bl"], corners["br"]
    hs = np.array(
        [
            0.5
            * (
                ((1.0 - t) * tl + t * bl)[1]
                + ((1.0 - t) * tr + t * br)[1]
            )
            for t in np.linspace(0.0, 1.0, rows + 1)
        ],
        float,
    )
    vs = np.array(
        [
            0.5
            * (
                ((1.0 - t) * tl + t * tr)[0]
                + ((1.0 - t) * bl + t * br)[0]
            )
            for t in np.linspace(0.0, 1.0, cols + 1)
        ],
        float,
    )
    period = float(np.median(np.diff(hs))) if len(hs) > 1 else 50.0

    clahe = cv2.createCLAHE(2.2, (8, 8)).apply(g.astype(np.uint8))
    bw = cv2.adaptiveThreshold(
        clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 7
    )
    Hk = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(22, int(0.55 * period)), 1)
    )
    Vk = cv2.getStructuringElement(
        cv2.MORPH_RECT, (1, max(22, int(0.55 * period)))
    )
    h_ink = cv2.morphologyEx(bw, cv2.MORPH_OPEN, Hk).astype(np.float32)
    v_ink = cv2.morphologyEx(bw, cv2.MORPH_OPEN, Vk).astype(np.float32)
    dark = np.maximum(0.0, 145.0 - g)
    h_resp = dark + 1.2 * h_ink
    v_resp = dark + 1.2 * v_ink

    empty: list[dict] = []
    for r in range(rows):
        for c in range(cols):
            y0, y1 = int(round(hs[r])), int(round(hs[r + 1]))
            x0, x1 = int(round(vs[c])), int(round(vs[c + 1]))
            y0, y1 = max(0, y0), min(H, y1)
            x0, x1 = max(0, x0), min(W, x1)
            if y1 - y0 < 10 or x1 - x0 < 10:
                continue
            cy0 = y0 + int(0.18 * (y1 - y0))
            cy1 = y1 - int(0.18 * (y1 - y0))
            cx0 = x0 + int(0.18 * (x1 - x0))
            cx1 = x1 - int(0.18 * (x1 - x0))
            roi = g[cy0:cy1, cx0:cx1]
            hard = float((roi < 95).mean())
            dark_frac = float((roi < 125).mean())
            std = float(roi.std())
            mean = float(roi.mean())
            ok = hard < 0.035 and dark_frac < 0.22 and std < 28 and mean > 100
            if not ok and hard < 0.02 and std < 12 and 105 < mean < 180:
                ok = True
            if not ok:
                continue
            empty.append(
                {
                    "r": r,
                    "c": c,
                    "xyxy": (x0, y0, x1, y1),
                    "center": (0.5 * (x0 + x1), 0.5 * (y0 + y1)),
                }
            )

    def find_h(x0: float, x1: float, search_lo: float, search_hi: float) -> dict | None:
        lo, hi = int(max(1, search_lo)), int(min(H - 2, search_hi))
        if hi - lo < 3:
            return None
        xa, xb = int(max(0, x0)), int(min(W - 1, x1))
        if xb - xa < 6:
            return None
        prof = h_resp[lo : hi + 1, xa : xb + 1].mean(1)
        k = int(np.argmax(prof))
        if float(prof[k]) < 12:
            return None
        y = lo + k
        xs_k: list[int] = []
        ys_k: list[int] = []
        for x in range(xa, xb + 1, 2):
            strip = h_resp[
                max(1, y - 3) : min(H - 1, y + 4), max(0, x - 1) : min(W, x + 2)
            ].mean(1)
            if float(strip.max()) < 10:
                continue
            yi = max(1, y - 3) + int(np.argmax(strip))
            if abs(yi - y) <= 3:
                xs_k.append(x)
                ys_k.append(yi)
        cov = len(xs_k) / max(1, (xb - xa) // 2 + 1)
        if cov < 0.25 or len(xs_k) < 4:
            return None
        return {
            "y": float(np.median(ys_k)),
            "x0": float(min(xs_k)),
            "x1": float(max(xs_k)),
            "cov": float(cov),
            "xs": np.asarray(xs_k, float),
            "ys": np.asarray(ys_k, float),
        }

    def find_v(y0: float, y1: float, search_lo: float, search_hi: float) -> dict | None:
        lo, hi = int(max(1, search_lo)), int(min(W - 2, search_hi))
        if hi - lo < 3:
            return None
        ya, yb = int(max(0, y0)), int(min(H - 1, y1))
        if yb - ya < 6:
            return None
        prof = v_resp[ya : yb + 1, lo : hi + 1].mean(0)
        k = int(np.argmax(prof))
        if float(prof[k]) < 12:
            return None
        x = lo + k
        xs_k: list[int] = []
        ys_k: list[int] = []
        for y in range(ya, yb + 1, 2):
            strip = v_resp[
                max(0, y - 1) : min(H, y + 2), max(1, x - 3) : min(W - 1, x + 4)
            ].mean(0)
            if float(strip.max()) < 10:
                continue
            xi = max(1, x - 3) + int(np.argmax(strip))
            if abs(xi - x) <= 3:
                xs_k.append(xi)
                ys_k.append(y)
        cov = len(ys_k) / max(1, (yb - ya) // 2 + 1)
        if cov < 0.25 or len(ys_k) < 4:
            return None
        return {
            "x": float(np.median(xs_k)),
            "y0": float(min(ys_k)),
            "y1": float(max(ys_k)),
            "cov": float(cov),
            "xs": np.asarray(xs_k, float),
            "ys": np.asarray(ys_k, float),
        }

    reach = 0.85 * period
    pad = 0.15 * period
    h_segs: list[dict] = []
    v_segs: list[dict] = []
    for s in empty:
        x0, y0, x1, y1 = s["xyxy"]
        cx, cy = s["center"]
        xa, xb = x0 - pad, x1 + pad
        ya, yb = y0 - pad, y1 + pad
        for seg, side in (
            (find_h(xa, xb, cy - reach, cy - 0.12 * period), "above"),
            (find_h(xa, xb, cy + 0.12 * period, cy + reach), "below"),
            (find_v(ya, yb, cx - reach, cx - 0.12 * period), "left"),
            (find_v(ya, yb, cx + 0.12 * period, cx + reach), "right"),
        ):
            if seg is None:
                continue
            seg = dict(seg)
            seg["side"] = side
            seg["from_cell"] = [int(s["r"]), int(s["c"])]
            if side in ("above", "below"):
                h_segs.append(seg)
            else:
                v_segs.append(seg)

    return {
        "empty_cells": [[e["r"], e["c"]] for e in empty],
        "n_empty": len(empty),
        "h_segs": h_segs,
        "v_segs": v_segs,
        "period": period,
    }


def detect_cmap_label_pills(crop: np.ndarray) -> list[dict]:
    """Room-name pills: bright rounded labels with nearly-horizontal body edges.

    Each pill yields a local H-slope clue (top/bot body) and a V-slope clue
    (perpendicular to that H). Used as distance-weighted straightness priors.
    """
    H, W = crop.shape[:2]
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    mask = (g > 195).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((11, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    n_lab, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    pills: list[dict] = []
    for i in range(1, n_lab):
        x, y, w, h, area = map(int, stats[i])
        if not (80 <= area <= 6000 and 28 <= w <= 180 and 10 <= h <= 36 and w >= h * 1.7):
            continue
        if x < 6 or y < 6 or x + w > W - 6 or y + h > H - 6:
            continue
        roi = g[y : y + h, x : x + w]
        if float(roi.mean()) < 148:
            continue
        if float(roi.std()) < 10 and float((roi < 150).mean()) < 0.008:
            continue
        local = labels[y : y + h, x : x + w] == i
        xs: list[float] = []
        yt: list[float] = []
        yb: list[float] = []
        for dx in range(w):
            col = np.where(local[:, dx])[0]
            if len(col) < 2:
                continue
            xs.append(float(x + dx))
            yt.append(float(y + col[0]))
            yb.append(float(y + col[-1]))
        if len(xs) < 6:
            continue
        xs_a = np.asarray(xs, float)
        yt_a = np.asarray(yt, float)
        yb_a = np.asarray(yb, float)
        lo = int(0.18 * len(xs_a))
        hi = max(lo + 5, int(0.82 * len(xs_a)))
        mt, _bt = np.polyfit(xs_a[lo:hi], yt_a[lo:hi], 1)
        mb, _bb = np.polyfit(xs_a[lo:hi], yb_a[lo:hi], 1)
        if float(np.std(yt_a[lo:hi] - (mt * xs_a[lo:hi] + _bt))) > 2.6:
            continue
        if float(np.std(yb_a[lo:hi] - (mb * xs_a[lo:hi] + _bb))) > 2.6:
            continue
        m_h = float(0.5 * (mt + mb))
        if abs(m_h) > 0.28:
            continue
        cx = float(xs_a.mean())
        cy = float(0.5 * (yt_a.mean() + yb_a.mean()))
        pills.append(
            {
                "xywh": [x, y, w, h],
                "cx": cx,
                "cy": cy,
                "m_h": m_h,
                "m_v": float(-m_h),  # dx/dy of H-perp ≈ -m_h for small m
                "area": int(area),
            }
        )
    pills.sort(key=lambda p: -int(p["area"]))
    return pills


def _blend_ab_clues(
    clues: list[tuple[float, float, float]],
    *,
    fallback: tuple[float, float],
) -> tuple[float, float]:
    """Weighted blend of (a,b) clues. Each clue is (weight, a, b)."""
    if not clues:
        return fallback
    wsum = float(sum(max(0.0, c[0]) for c in clues))
    if wsum <= 1e-9:
        return fallback
    a = float(sum(max(0.0, c[0]) * c[1] for c in clues) / wsum)
    b = float(sum(max(0.0, c[0]) * c[2] for c in clues) / wsum)
    return a, b


def find_cmap_corners(crop: np.ndarray) -> dict:
    """Find 4 thick-black frame corners on innermost H∩V edges (cmap-only).

    Each corner is the content-side corner of the thick frame L — not the
    outermost tip and not the stroke centerline.
    """
    H, W = crop.shape[:2]
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)

    ys_safe = np.linspace(0.12 * H, 0.72 * H, 11)
    xs_safe = np.linspace(0.12 * W, 0.72 * W, 11)

    def side_x(y: float, from_left: bool, drop: float) -> float:
        yi = int(round(y))
        prof = g[max(0, yi - 2) : min(H, yi + 3), :].mean(0)
        return _first_ink_valley(
            prof, from_start=from_left, max_scan=int(0.12 * W), drop=drop
        )

    def side_y(x: float, from_top: bool, drop: float) -> float:
        xi = int(round(x))
        prof = g[:, max(0, xi - 2) : min(W, xi + 3)].mean(1)
        return _first_ink_valley(
            prof, from_start=from_top, max_scan=int(0.12 * H), drop=drop
        )

    inset = 16.0
    tl_seed = (
        side_x(0.10 * H + inset, True, 45.0),
        side_y(0.10 * W + inset, True, 45.0),
    )
    tr_x = side_x(0.10 * H + inset, False, 35.0)
    tr_y = float(
        np.median([side_y(x, True, 45.0) for x in np.linspace(0.55 * W, 0.82 * W, 9)])
    )
    tr_seed = (tr_x, tr_y)
    bl_seed = (
        side_x(0.90 * H - inset, True, 45.0),
        side_y(0.10 * W + inset, False, 40.0),
    )
    br_seed = (
        float(np.median([side_x(y, False, 35.0) for y in ys_safe])),
        float(np.median([side_y(x, False, 40.0) for x in xs_safe])),
    )

    tl = _corner_border_innermost(g, *tl_seed, which="tl", ink_thr=150.0)
    tr = _corner_border_innermost(
        g, *tr_seed, which="tr", ink_thr=130.0, half=30
    )
    bl = _corner_border_innermost(g, *bl_seed, which="bl", ink_thr=100.0)
    br = _corner_border_innermost(
        g, br_seed[0], br_seed[1], which="br", ink_thr=95.0, half=32
    )

    corners = {
        "tl": np.array(tl, np.float32),
        "tr": np.array(tr, np.float32),
        "bl": np.array(bl, np.float32),
        "br": np.array(br, np.float32),
    }
    outers = {
        "left": float(0.5 * (tl[0] + bl[0])),
        "right": float(0.5 * (tr[0] + br[0])),
        "top": float(0.5 * (tl[1] + tr[1])),
        "bot": float(0.5 * (bl[1] + br[1])),
        "method": "border_innermost",
        "seeds": {
            "tl": [round(tl_seed[0], 2), round(tl_seed[1], 2)],
            "tr": [round(tr_seed[0], 2), round(tr_seed[1], 2)],
            "bl": [round(bl_seed[0], 2), round(bl_seed[1], 2)],
            "br": [round(br_seed[0], 2), round(br_seed[1], 2)],
        },
        "corners": {
            k: [round(float(v[0]), 2), round(float(v[1]), 2)]
            for k, v in corners.items()
        },
    }
    return {"outers": outers, "corners": corners}


def detect_cmap_outers(crop: np.ndarray) -> dict:
    """Thick black map frame → top/bot/left/right from 4 corners."""
    return find_cmap_corners(crop)["outers"]


def _snap_line_to_ink(
    prof: np.ndarray,
    seed: float,
    *,
    half_band: int,
    min_shift: float,
    max_shift: float | None = None,
) -> float:
    """Pull a seed line to the darkest nearby ridge (projection profile)."""
    n = len(prof)
    c = int(np.clip(round(seed), 0, n - 1))
    lo = max(0, c - half_band)
    hi = min(n, c + half_band + 1)
    if hi - lo < 3:
        return float(seed)
    seg = prof[lo:hi]
    # Prefer a local max of darkness near the seed.
    peak = lo + int(np.argmax(seg))
    delta = abs(peak - seed)
    if delta < min_shift:
        return float(seed)
    # Size/shape heuristic: refuse furniture/wall pulls that break period.
    if max_shift is not None and delta > max_shift:
        return float(seed)
    # Reject weak peaks (blank cell interiors).
    if float(seg.max()) < float(np.median(prof)) + 0.02 * 255:
        return float(seed)
    return float(peak)


def _outers_from_corners(corners: dict) -> dict:
    tl, tr, bl, br = corners["tl"], corners["tr"], corners["bl"], corners["br"]
    return {
        "left": float(0.5 * (tl[0] + bl[0])),
        "right": float(0.5 * (tr[0] + br[0])),
        "top": float(0.5 * (tl[1] + tr[1])),
        "bot": float(0.5 * (bl[1] + br[1])),
        "method": "locked_3.5_corners",
        "corners": {
            k: [round(float(v[0]), 2), round(float(v[1]), 2)]
            for k, v in corners.items()
        },
    }


def dump_corners(corners: dict) -> dict:
    return {k: [float(v[0]), float(v[1])] for k, v in corners.items()}


def load_corners_file(path: Path) -> dict:
    raw = json.loads(path.read_text())
    return {k: np.array(v, np.float32) for k, v in raw.items() if k in ("tl", "tr", "bl", "br")}


def ensure_locked_corners(out_dir: Path, detected: dict | None = None) -> dict:
    """Prefer cmap_corners_locked.json; seed it once from detected/current."""
    locked_path = out_dir / "cmap_corners_locked.json"
    live_path = out_dir / "cmap_corners.json"
    if locked_path.exists():
        corners = load_corners_file(locked_path)
    elif live_path.exists():
        corners = load_corners_file(live_path)
        locked_path.write_text(json.dumps(dump_corners(corners), indent=2) + "\n")
    elif detected is not None:
        corners = {k: np.array(v, np.float32) for k, v in detected.items()}
        locked_path.write_text(json.dumps(dump_corners(corners), indent=2) + "\n")
    else:
        raise FileNotFoundError(f"no locked/live corners under {out_dir}")
    # Keep live mirror in sync for tooling that still reads cmap_corners.json.
    live_path.write_text(json.dumps(dump_corners(corners), indent=2) + "\n")
    return corners


def fit_cmap_seed_lattice(
    crop: np.ndarray,
    rows: int,
    cols: int,
    *,
    corners: dict | None = None,
) -> tuple[np.ndarray, np.ndarray, dict, dict]:
    """Even (rows+1)/(cols+1) lattice between cmap corner box; light ink snap.

    Count comes from Step 1 — never re-estimated here.
    When `corners` is provided (locked 3.5), outers come from those tips.
    Returns hs, vs, meta, corners.
    """
    H, W = crop.shape[:2]
    if corners is None:
        found = find_cmap_corners(crop)
        outers = found["outers"]
        corners = found["corners"]
    else:
        outers = _outers_from_corners(corners)
    y0, y1 = float(outers["top"]), float(outers["bot"])
    x0, x1 = float(outers["left"]), float(outers["right"])
    if y1 - y0 < 0.45 * H or x1 - x0 < 0.45 * W:
        raise RuntimeError(
            f"cmap outers collapsed: LTRB={[x0, y0, x1, y1]} crop={W}x{H}"
        )
    hs = np.linspace(y0, y1, rows + 1)
    vs = np.linspace(x0, x1, cols + 1)

    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    ink = 255.0 - g
    blur = cv2.GaussianBlur(g, (5, 5), 0)
    ink = np.maximum(ink, (blur - g) * 2.0)
    row_prof = ink.mean(1)
    col_prof = ink.mean(0)
    period_h = float((y1 - y0) / max(1, rows))
    period_v = float((x1 - x0) / max(1, cols))
    band_h = max(3, int(0.22 * period_h))
    band_v = max(3, int(0.22 * period_v))
    # Soft snap only — refuse shifts that would break near-square cells.
    max_shift_h = 0.18 * period_h
    max_shift_v = 0.18 * period_v

    for i in range(1, rows):
        hs[i] = _snap_line_to_ink(
            row_prof,
            float(hs[i]),
            half_band=band_h,
            min_shift=0.8,
            max_shift=max_shift_h,
        )
    for j in range(1, cols):
        vs[j] = _snap_line_to_ink(
            col_prof,
            float(vs[j]),
            half_band=band_v,
            min_shift=0.8,
            max_shift=max_shift_v,
        )
    hs = np.maximum.accumulate(hs)
    vs = np.maximum.accumulate(vs)
    hs[0], hs[-1] = y0, y1
    vs[0], vs[-1] = x0, x1
    # Re-even residual gap outliers vs median period (size heuristic).
    hs = _regularize_1d_chain(hs, max_rel=0.15)
    vs = _regularize_1d_chain(vs, max_rel=0.15)

    meta = {
        "rows": int(rows),
        "cols": int(cols),
        "size_from": "step1",
        "outers": {
            k: (round(float(v), 2) if isinstance(v, (int, float)) else v)
            for k, v in outers.items()
        },
        "period_h": round(period_h, 2),
        "period_v": round(period_v, 2),
        "hs": [round(float(v), 2) for v in hs],
        "vs": [round(float(v), 2) for v in vs],
        "method": "corners_box + soft_ink_snap + gap_cap",
        "corners_locked": bool(outers.get("method") == "locked_3.5_corners"),
    }
    return hs, vs, meta, corners


def _regularize_1d_chain(chain: np.ndarray, *, max_rel: float) -> np.ndarray:
    """Keep outers; pull interior gaps toward median if any exceed max_rel."""
    out = np.asarray(chain, float).copy()
    if len(out) < 3:
        return out
    d = np.diff(out)
    med = float(np.median(d))
    if med <= 1e-6:
        return out
    if float(np.max(np.abs(d - med) / med)) <= max_rel:
        return out
    # Blend toward even gaps between fixed ends.
    even = np.linspace(out[0], out[-1], len(out))
    # Keep soft snaps that are within budget; replace outliers.
    for i in range(1, len(out) - 1):
        if abs(d[i - 1] - med) / med > max_rel or abs(d[i] - med) / med > max_rel:
            out[i] = 0.35 * out[i] + 0.65 * even[i]
    out = np.maximum.accumulate(out)
    out[0], out[-1] = float(chain[0]), float(chain[-1])
    return out


def draw_cmap_lattice(
    crop: np.ndarray, hs: np.ndarray, vs: np.ndarray
) -> np.ndarray:
    """Fig 3.6 — seed H/V lines (Step 1.6 parallel)."""
    ov = crop.copy()
    H, W = ov.shape[:2]
    for y in hs:
        yi = int(round(float(y)))
        cv2.line(ov, (0, yi), (W - 1, yi), (0, 200, 0), 1, cv2.LINE_AA)
    for x in vs:
        xi = int(round(float(x)))
        cv2.line(ov, (xi, 0), (xi, H - 1), (0, 200, 0), 1, cv2.LINE_AA)
    # Outer frame thicker.
    y0, y1 = int(round(float(hs[0]))), int(round(float(hs[-1])))
    x0, x1 = int(round(float(vs[0]))), int(round(float(vs[-1])))
    cv2.rectangle(ov, (x0, y0), (x1, y1), (0, 220, 0), 2, cv2.LINE_AA)
    return ov


def draw_cmap_corners(crop: np.ndarray, corners: dict) -> np.ndarray:
    """Fig 3.5 — 4 Corners only (small yellow tips + thin connecting quad)."""
    viz = crop.copy()
    order = ("tl", "tr", "br", "bl")
    pts = np.array([corners[k] for k in order], np.float32)
    poly = np.round(pts).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(viz, [poly], True, (0, 220, 0), 1, cv2.LINE_AA)
    for k in order:
        xy = tuple(np.round(corners[k]).astype(int))
        cv2.circle(viz, xy, 3, (0, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(viz, xy, 5, (0, 180, 0), 1, cv2.LINE_AA)
        cv2.putText(
            viz,
            k.upper(),
            (xy[0] + 6, xy[1] - 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 180, 0),
            1,
            cv2.LINE_AA,
        )
    return viz


def draw_dest_lattice(
    warp: np.ndarray, hs: np.ndarray, vs: np.ndarray
) -> np.ndarray:
    """Fig 3.9 — even dest lattice on warp (Step 1.9 parallel)."""
    viz = warp.copy()
    H, W = viz.shape[:2]
    for y in hs:
        yi = int(np.clip(round(float(y)), 0, H - 1))
        cv2.line(viz, (0, yi), (W - 1, yi), (0, 200, 0), 1, cv2.LINE_AA)
    for x in vs:
        xi = int(np.clip(round(float(x)), 0, W - 1))
        cv2.line(viz, (xi, 0), (xi, H - 1), (0, 200, 0), 1, cv2.LINE_AA)
    return viz


def load_step1_size(step1_handoff: Path) -> tuple[int, int]:
    """rows/cols from locked Step 1 — never hardcode case size here."""
    hand = json.loads(step1_handoff.read_text())
    rows = int(hand["rows"])
    cols = int(hand["cols"])
    if rows < 2 or cols < 2:
        raise ValueError(f"bad Step 1 size rows={rows} cols={cols} in {step1_handoff}")
    return rows, cols


def mesh_from_hs_vs(hs: np.ndarray, vs: np.ndarray) -> np.ndarray:
    """Axis-aligned source mesh at lattice intersections (from Fig 3.6)."""
    n_h, n_v = len(hs), len(vs)
    mesh = np.zeros((n_h, n_v, 2), np.float32)
    for i, y in enumerate(hs):
        for j, x in enumerate(vs):
            mesh[i, j] = [float(x), float(y)]
    return mesh


def build_cmap_src_mesh(
    crop: np.ndarray,
    hs: np.ndarray,
    vs: np.ndarray,
    corners: dict | None = None,
) -> np.ndarray:
    """Seed mesh from locked 3.6 corners + even 3.5 lattice (Coons fill)."""
    del crop
    if corners is None:
        return mesh_from_hs_vs(hs, vs)

    n_h, n_v = len(hs), len(vs)
    mesh = np.zeros((n_h, n_v, 2), np.float32)
    tl, tr = corners["tl"], corners["tr"]
    bl, br = corners["bl"], corners["br"]

    for j in range(n_v):
        t = j / max(1, n_v - 1)
        mesh[0, j] = (1.0 - t) * tl + t * tr
        mesh[-1, j] = (1.0 - t) * bl + t * br
    for i in range(n_h):
        s = i / max(1, n_h - 1)
        mesh[i, 0] = (1.0 - s) * tl + s * bl
        mesh[i, -1] = (1.0 - s) * tr + s * br
    mesh[0, 0], mesh[0, -1] = tl, tr
    mesh[-1, 0], mesh[-1, -1] = bl, br

    for i in range(1, n_h - 1):
        s = i / max(1, n_h - 1)
        for j in range(1, n_v - 1):
            t = j / max(1, n_v - 1)
            mesh[i, j] = (
                (1.0 - s) * mesh[0, j]
                + s * mesh[-1, j]
                + (1.0 - t) * mesh[i, 0]
                + t * mesh[i, -1]
                - (
                    (1.0 - s) * (1.0 - t) * tl
                    + (1.0 - s) * t * tr
                    + s * (1.0 - t) * bl
                    + s * t * br
                )
            )
    return mesh


def _cmap_quad_fit(
    indep: np.ndarray,
    dep: np.ndarray,
    *,
    max_sag_px: float,
    prefer_linear: bool = False,
) -> np.ndarray:
    """Single quadratic with sag cap → fall back to linear (Step 1 heuristic)."""
    indep = np.asarray(indep, float)
    dep = np.asarray(dep, float)
    if len(indep) < 3 or prefer_linear:
        c1 = np.polyfit(indep, dep, 1)
        return np.array([0.0, float(c1[0]), float(c1[1])], float)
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


def _reject_samples_far_from_chord(
    indep: np.ndarray,
    dep: np.ndarray,
    *,
    end0: tuple[float, float],
    end1: tuple[float, float],
    max_dev: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Drop samples that stray from the corner–corner chord (furniture traps)."""
    indep = np.asarray(indep, float)
    dep = np.asarray(dep, float)
    if len(indep) == 0:
        return indep, dep
    # Caller passes ends as (indep, dep) — H: (x,y), V: (y,x).
    i0, d0 = end0
    i1, d1 = end1
    if abs(i1 - i0) < 1e-6:
        return indep, dep
    t = (indep - i0) / (i1 - i0)
    chord = d0 + t * (d1 - d0)
    keep = np.abs(dep - chord) <= max_dev
    if int(keep.sum()) < 3:
        return indep, dep
    return indep[keep], dep[keep]


def _cmap_hv_intersect(
    hc: np.ndarray, vc: np.ndarray, x0: float, y0: float
) -> tuple[float, float]:
    x, y = float(x0), float(y0)
    for _ in range(12):
        y = float(np.polyval(hc, x))
        x = float(np.polyval(vc, y))
    return x, y


def _snap_y_at_x(
    ink: np.ndarray,
    x: float,
    y_seed: float,
    *,
    half: int,
    max_shift: float | None = None,
) -> float:
    H, W = ink.shape[:2]
    xi = int(np.clip(round(x), 0, W - 1))
    lo = max(0, int(round(y_seed)) - half)
    hi = min(H - 1, int(round(y_seed)) + half)
    strip = ink[lo : hi + 1, max(0, xi - 1) : min(W, xi + 2)].mean(1)
    y = float(lo + int(np.argmax(strip)))
    if max_shift is not None and abs(y - y_seed) > max_shift:
        return float(y_seed)
    return y


def _snap_x_at_y(
    ink: np.ndarray,
    y: float,
    x_seed: float,
    *,
    half: int,
    max_shift: float | None = None,
) -> float:
    H, W = ink.shape[:2]
    yi = int(np.clip(round(y), 0, H - 1))
    lo = max(0, int(round(x_seed)) - half)
    hi = min(W - 1, int(round(x_seed)) + half)
    strip = ink[max(0, yi - 1) : min(H, yi + 2), lo : hi + 1].mean(0)
    x = float(lo + int(np.argmax(strip)))
    if max_shift is not None and abs(x - x_seed) > max_shift:
        return float(x_seed)
    return x


def _cmap_regularize_neighbor_spacings(
    mesh: np.ndarray,
    *,
    alpha: float = 0.55,
    n_iters: int = 2,
) -> np.ndarray:
    """Pull cell spacings toward row/col medians (Step 1 size/shape heuristic).

    Stops one column's cell from going tall and eating the cell below while
    neighbors stay near-square. Outers per column/row stay fixed.
    """
    mesh = mesh.copy()
    n_h, n_v = mesh.shape[:2]
    alpha = float(np.clip(alpha, 0.0, 1.0))

    def _smooth_axis(coords: np.ndarray, axis: int) -> np.ndarray:
        out = coords.copy()
        for _ in range(max(1, n_iters)):
            if axis == 0:
                d = np.diff(out, axis=0)
                d_tgt = d.copy()
                for i in range(d.shape[0]):
                    med = float(np.median(d[i]))
                    d_tgt[i] = (1.0 - alpha) * d[i] + alpha * med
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
                d = np.diff(out, axis=1)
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


def load_step2_wall_masks(
    walls_handoff: Path,
) -> tuple[np.ndarray, np.ndarray, dict]:
    """Locked Step 2 Hb/Vb — same rows×cols, schematic thick-wall prior."""
    raw = json.loads(walls_handoff.read_text())
    Hb = np.asarray(raw["Hb"], dtype=np.uint8)
    Vb = np.asarray(raw["Vb"], dtype=np.uint8)
    meta = {
        "path": str(walls_handoff),
        "thr": raw.get("thr"),
        "rows": int(raw.get("rows") or (Hb.shape[0] - 1)),
        "cols": int(raw.get("cols") or (Vb.shape[1] - 1)),
        "Hb_shape": list(Hb.shape),
        "Vb_shape": list(Vb.shape),
    }
    return Hb, Vb, meta


def find_default_walls_handoff(out_dir: Path) -> Path | None:
    """Prefer sibling step2_border/walls_handoff.json next to step3_cells."""
    cand = out_dir.parent / "step2_border" / "walls_handoff.json"
    return cand if cand.exists() else None


def _vertex_h_thick(Hb: np.ndarray | None, i: int, j: int) -> bool:
    """True if H-line i is a thick wall near V-index j (segment left and/or right)."""
    if Hb is None:
        return False
    n_h, n_seg = Hb.shape
    if i < 0 or i >= n_h:
        return False
    left = bool(Hb[i, j - 1]) if j - 1 >= 0 else False
    right = bool(Hb[i, j]) if j < n_seg else False
    return left or right


def _vertex_v_thick(Vb: np.ndarray | None, i: int, j: int) -> bool:
    """True if V-line j is a thick wall near H-index i (segment above and/or below)."""
    if Vb is None:
        return False
    n_seg, n_v = Vb.shape
    if j < 0 or j >= n_v:
        return False
    above = bool(Vb[i - 1, j]) if i - 1 >= 0 else False
    below = bool(Vb[i, j]) if i < n_seg else False
    return above or below


def _sample_gray_patch(g: np.ndarray, x: float, y: float, r: int = 1) -> float:
    ch, cw = g.shape[:2]
    xi = int(np.clip(round(x), 0, cw - 1))
    yi = int(np.clip(round(y), 0, ch - 1))
    lo_x, hi_x = max(0, xi - r), min(cw, xi + r + 1)
    lo_y, hi_y = max(0, yi - r), min(ch, yi + r + 1)
    return float(g[lo_y:hi_y, lo_x:hi_x].mean())


def _sandwich_score(
    g: np.ndarray, mx: float, my: float, nx: float, ny: float, side_px: float
) -> float:
    ge = _sample_gray_patch(g, mx, my, r=1)
    ga = _sample_gray_patch(g, mx - side_px * nx, my - side_px * ny, r=1)
    gb = _sample_gray_patch(g, mx + side_px * nx, my + side_px * ny, r=1)
    ie, ia, ib = 255.0 - ge, 255.0 - ga, 255.0 - gb
    both = 1.0 if (ie > ia + 2.0 and ie > ib + 2.0) else 0.35
    return both * (ie - 0.5 * (ia + ib))


def _cmap_nudge_edge_sandwich(
    g: np.ndarray,
    mesh: np.ndarray,
    period_h: float,
    period_v: float,
    *,
    Hb: np.ndarray | None = None,
    Vb: np.ndarray | None = None,
) -> np.ndarray:
    """Step 1 edge-sandwich nudge; bias search toward thick-wall segments."""
    mesh = mesh.copy()
    n_h, n_v = mesh.shape[:2]
    ch, cw = g.shape[:2]
    side_h = max(3.0, 0.16 * period_h)
    side_v = max(3.0, 0.16 * period_v)
    lim_h = 0.20 * period_h
    lim_v = 0.20 * period_v
    acc = np.zeros((n_h, n_v, 2), np.float64)
    wts = np.zeros((n_h, n_v), np.float64)

    def _unit(dx: float, dy: float) -> tuple[float, float]:
        n = float(np.hypot(dx, dy)) + 1e-9
        return dx / n, dy / n

    for i in range(1, n_h - 1):
        for j in range(n_v - 1):
            thick = _vertex_h_thick(Hb, i, j) or _vertex_h_thick(Hb, i, j + 1)
            # Thin interior lines: smaller search (furniture). Thick: fuller band.
            lim = lim_h if thick else 0.12 * period_h
            x0, y0 = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            x1, y1 = float(mesh[i, j + 1, 0]), float(mesh[i, j + 1, 1])
            mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
            tx, ty = _unit(x1 - x0, y1 - y0)
            nx, ny = -ty, tx
            best_t, best_s = 0.0, _sandwich_score(g, mx, my, nx, ny, side_h)
            for t in np.linspace(-lim, lim, 17):
                if abs(t) < 1e-6:
                    continue
                s = _sandwich_score(g, mx + t * nx, my + t * ny, nx, ny, side_h)
                # Prefer thick-wall edges when score ties.
                if thick:
                    s += 0.5
                if s > best_s:
                    best_s, best_t = s, float(t)
            if abs(best_t) < 0.25:
                continue
            dx, dy = best_t * nx, best_t * ny
            w = 1.4 if thick else 1.0
            for jj in (j, j + 1):
                acc[i, jj, 0] += dx * w
                acc[i, jj, 1] += dy * w
                wts[i, jj] += w

    for j in range(1, n_v - 1):
        for i in range(n_h - 1):
            thick = _vertex_v_thick(Vb, i, j) or _vertex_v_thick(Vb, i + 1, j)
            lim = lim_v if thick else 0.12 * period_v
            x0, y0 = float(mesh[i, j, 0]), float(mesh[i, j, 1])
            x1, y1 = float(mesh[i + 1, j, 0]), float(mesh[i + 1, j, 1])
            mx, my = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
            tx, ty = _unit(x1 - x0, y1 - y0)
            nx, ny = -ty, tx
            best_t, best_s = 0.0, _sandwich_score(g, mx, my, nx, ny, side_v)
            for t in np.linspace(-lim, lim, 17):
                if abs(t) < 1e-6:
                    continue
                s = _sandwich_score(g, mx + t * nx, my + t * ny, nx, ny, side_v)
                if thick:
                    s += 0.5
                if s > best_s:
                    best_s, best_t = s, float(t)
            if abs(best_t) < 0.25:
                continue
            dx, dy = best_t * nx, best_t * ny
            w = 1.4 if thick else 1.0
            for ii in (i, i + 1):
                acc[ii, j, 0] += dx * w
                acc[ii, j, 1] += dy * w
                wts[ii, j] += w

    for i in range(n_h):
        for j in range(n_v):
            if wts[i, j] < 1e-6:
                continue
            if i == 0 or i == n_h - 1 or j == 0 or j == n_v - 1:
                continue
            mesh[i, j, 0] = float(
                np.clip(mesh[i, j, 0] + acc[i, j, 0] / wts[i, j], 0, cw - 1)
            )
            mesh[i, j, 1] = float(
                np.clip(mesh[i, j, 1] + acc[i, j, 1] / wts[i, j], 0, ch - 1)
            )
    return mesh


def _cmap_project_quad(
    mesh: np.ndarray,
    *,
    interior_sag: float,
    border_sag: float,
    n_iters: int = 2,
    bounds: tuple[int, int] | None = None,
) -> np.ndarray:
    """Single-quadratic per H/V → rebuild H∩V (corners left alone by caller)."""
    mesh = mesh.copy()
    n_h, n_v = mesh.shape[:2]
    Himg = bounds[0] if bounds else None
    Wimg = bounds[1] if bounds else None
    for _ in range(n_iters):
        h_coefs = [
            _cmap_quad_fit(
                mesh[i, :, 0],
                mesh[i, :, 1],
                max_sag_px=(border_sag if i in (0, n_h - 1) else interior_sag),
            )
            for i in range(n_h)
        ]
        v_coefs = [
            _cmap_quad_fit(
                mesh[:, j, 1],
                mesh[:, j, 0],
                max_sag_px=(border_sag if j in (0, n_v - 1) else interior_sag),
            )
            for j in range(n_v)
        ]
        for i in range(n_h):
            for j in range(n_v):
                x, y = _cmap_hv_intersect(
                    h_coefs[i],
                    v_coefs[j],
                    float(mesh[i, j, 0]),
                    float(mesh[i, j, 1]),
                )
                if Wimg is not None and Himg is not None:
                    x = float(np.clip(x, 0, Wimg - 1))
                    y = float(np.clip(y, 0, Himg - 1))
                mesh[i, j] = [float(x), float(y)]
    return mesh


def _thick_h_response(g: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Horizontal morph + soft H-blur ink — room borders are extra-thick H."""
    H, W = g.shape[:2]
    dark = ((g < 145).astype(np.uint8)) * 255
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (max(48, W // 7), 3))
    morph = cv2.morphologyEx(dark, cv2.MORPH_OPEN, k).astype(np.float32)
    ink = 255.0 - g
    hblur = cv2.blur(ink, (max(31, W // 10), 1))
    return morph, hblur


def _global_thick_h_peaks(
    morph: np.ndarray, *, min_sep: float, min_score: float = 60.0
) -> list[float]:
    """Strong morph-H ridge centers (full-width mean), spaced by ~min_sep."""
    row = morph.mean(1)
    H = len(row)
    cands: list[tuple[float, int]] = []
    for i in range(2, H - 2):
        if row[i] >= row[i - 1] and row[i] >= row[i + 1] and row[i] >= min_score:
            cands.append((float(row[i]), i))
    cands.sort(reverse=True)
    kept: list[float] = []
    for _s, y in cands:
        if all(abs(y - yy) >= min_sep for yy in kept):
            kept.append(float(y))
    return sorted(kept)


def _snap_y_to_thick_h(
    morph: np.ndarray,
    hblur: np.ndarray,
    x: float,
    y_seed: float,
    *,
    half: int,
    peaks: list[float] | None = None,
) -> float | None:
    """Y center of thick-H ridge near seed (COM of strong band), or None.

    If `peaks` (global morph-H centers) is provided, retarget the search window
    to the nearest peak when the even-lattice seed is far from the true ridge —
    thick lines known from Step 2 Hb need more freedom than ±0.45 period.
    """
    H, W = morph.shape[:2]
    y_guide = float(y_seed)
    if peaks:
        nearest = min(peaks, key=lambda p: abs(p - y_seed))
        # Only retarget when seed is clearly off; keep local if already close.
        if abs(nearest - y_seed) > 0.20 * max(half, 1):
            y_guide = float(nearest)

    xi = int(np.clip(round(x), 0, W - 1))
    lo = max(0, int(round(y_guide)) - half)
    hi = min(H - 1, int(round(y_guide)) + half)
    if hi - lo < 3:
        return None
    x0, x1 = max(0, xi - 3), min(W, xi + 4)
    strip_m = morph[lo : hi + 1, x0:x1].mean(1)
    strip_b = hblur[lo : hi + 1, x0:x1].mean(1)

    def _com(strip: np.ndarray, thr: float) -> float | None:
        w = np.clip(strip - thr, 0, None)
        if float(w.sum()) <= 1e-6:
            return None
        if float(strip.max()) < thr + 5.0:
            return None
        return float(lo + float(np.arange(len(w)) @ w / w.sum()))

    # Prefer morph (extra-thick H). If the band is saturated, COM still works.
    y = _com(strip_m, thr=max(30.0, 0.35 * float(strip_m.max())))
    if y is not None:
        return y
    # Fallback: soft H-blur ink (outers / lighter strokes).
    return _com(strip_b, thr=max(20.0, 0.55 * float(strip_b.max())))


def _h_line_is_thick(Hb: np.ndarray | None, i: int, n_h: int) -> bool:
    if i in (0, n_h - 1):
        return True
    if Hb is None:
        return False
    return bool(np.any(Hb[i] > 0))


def _v_response(g: np.ndarray) -> np.ndarray:
    """Soft vertical ink response (V borders are normal-thick, not extra)."""
    H, W = g.shape[:2]
    ink = 255.0 - g
    return cv2.blur(ink, (1, max(21, H // 12)))


def _sample_h_curve_samples(
    morph_h: np.ndarray,
    hblur: np.ndarray,
    *,
    y_seed: float,
    x0: float,
    x1: float,
    half: int,
    peaks: list[float] | None,
    n_samples: int = 28,
) -> tuple[np.ndarray, np.ndarray]:
    """Visible (x, y) samples along one H stroke — skip occluded columns."""
    xs: list[float] = []
    ys: list[float] = []
    for x in np.linspace(x0, x1, n_samples):
        y = _snap_y_to_thick_h(
            morph_h, hblur, float(x), y_seed, half=half, peaks=peaks
        )
        if y is None:
            continue
        xs.append(float(x))
        ys.append(float(y))
    if len(xs) < 3:
        return np.array([], float), np.array([], float)
    return np.asarray(xs, float), np.asarray(ys, float)


def _sample_v_curve_samples(
    vblur: np.ndarray,
    *,
    x_seed: float,
    y0: float,
    y1: float,
    half: int,
    n_samples: int = 28,
) -> tuple[np.ndarray, np.ndarray]:
    """Visible (y, x) samples along one V stroke — skip occluded rows."""
    H, W = vblur.shape[:2]
    ys: list[float] = []
    xs: list[float] = []
    for y in np.linspace(y0, y1, n_samples):
        yi = int(np.clip(round(float(y)), 0, H - 1))
        lo = max(0, int(round(x_seed)) - half)
        hi = min(W - 1, int(round(x_seed)) + half)
        if hi - lo < 3:
            continue
        strip = vblur[max(0, yi - 1) : min(H, yi + 2), lo : hi + 1].mean(0)
        thr = max(18.0, 0.55 * float(strip.max()))
        w = np.clip(strip - thr, 0, None)
        if float(w.sum()) <= 1e-6 or float(strip.max()) < thr + 4.0:
            continue  # occluded / no V ink here
        x = float(lo + float(np.arange(len(w)) @ w / w.sum()))
        ys.append(float(y))
        xs.append(x)
    if len(xs) < 3:
        return np.array([], float), np.array([], float)
    return np.asarray(ys, float), np.asarray(xs, float)


def _grid_arm_strength(
    resp: np.ndarray, x: float, y: float, dx: int, dy: int, length: int = 8
) -> float:
    H, W = resp.shape[:2]
    vals: list[float] = []
    for t in range(2, length + 1):
        xi = int(round(x + dx * t))
        yi = int(round(y + dy * t))
        if not (0 <= xi < W and 0 <= yi < H):
            break
        vals.append(float(resp[yi, xi]))
    return float(np.mean(vals)) if vals else 0.0


def _junction_score_at(
    h_resp: np.ndarray,
    v_resp: np.ndarray,
    x: float,
    y: float,
    *,
    border_side: str | None,
) -> float:
    H, W = h_resp.shape[:2]
    xi, yi = int(round(x)), int(round(y))
    if not (1 <= xi < W - 1 and 1 <= yi < H - 1):
        return -1.0
    e = _grid_arm_strength(h_resp, x, y, +1, 0)
    w = _grid_arm_strength(h_resp, x, y, -1, 0)
    s = _grid_arm_strength(v_resp, x, y, 0, +1)
    n = _grid_arm_strength(v_resp, x, y, 0, -1)
    arms = np.array([n, e, s, w], float)
    cen = 0.5 * float(h_resp[yi, xi] + v_resp[yi, xi])
    if border_side is None:
        # 4-way cross
        score = (
            cen
            * float(np.prod(np.clip(arms, 0.05, 1.0)) ** 0.25)
            * float(np.mean(arms))
        )
        score *= 1.0 / (1.0 + float(np.std(arms)))
    else:
        # T: ignore outward arm
        mask = {
            "top": [False, True, True, True],
            "bot": [True, True, False, True],
            "left": [True, True, True, False],
            "right": [True, False, True, True],
        }[border_side]
        use = arms[np.asarray(mask)]
        score = (
            cen
            * float(np.mean(use))
            * float(np.prod(np.clip(use, 0.05, 1.0)) ** (1.0 / 3.0))
        )
    return float(score)


def collect_junction_curve_samples(
    crop: np.ndarray,
    seed: np.ndarray,
    *,
    half: int = 9,
    max_shift: float = 10.0,
    min_improve: float = 0.02,
    min_score: float = 0.35,
) -> dict:
    """Find nearby T/+ junctions; return as H/V curve samples (not free knot moves).

    Keeps quadratic mesh structure: samples feed line fits; knots stay H∩V.
    """
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    n_h, n_v = seed.shape[:2]
    period = float(np.median(np.diff(seed[:, n_v // 2, 1]))) if n_h > 1 else 50.0
    clahe = cv2.createCLAHE(2.0, (8, 8)).apply(g.astype(np.uint8))
    bw = cv2.adaptiveThreshold(
        clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 7
    )
    Hk = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(16, int(0.45 * period)), 1)
    )
    Vk = cv2.getStructuringElement(
        cv2.MORPH_RECT, (1, max(16, int(0.45 * period)))
    )
    h_ink = cv2.morphologyEx(bw, cv2.MORPH_OPEN, Hk).astype(np.float32) / 255.0
    v_ink = cv2.morphologyEx(bw, cv2.MORPH_OPEN, Vk).astype(np.float32) / 255.0
    dark = np.maximum(0.0, 140.0 - g) / 140.0
    h_resp = np.clip(0.55 * dark + 0.9 * h_ink, 0, 1)
    v_resp = np.clip(0.55 * dark + 0.9 * v_ink, 0, 1)

    h_samples: list[list[tuple[float, float]]] = [[] for _ in range(n_h)]
    v_samples: list[list[tuple[float, float]]] = [[] for _ in range(n_v)]
    n_hit = 0

    def side_for(i: int, j: int) -> str | None:
        if i == 0:
            return "top"
        if i == n_h - 1:
            return "bot"
        if j == 0:
            return "left"
        if j == n_v - 1:
            return "right"
        return None

    for i in range(n_h):
        for j in range(n_v):
            x0 = float(seed[i, j, 0])
            y0 = float(seed[i, j, 1])
            side = side_for(i, j)
            sc0 = _junction_score_at(h_resp, v_resp, x0, y0, border_side=side)
            best = (x0, y0, sc0)
            for dy in range(-half, half + 1):
                for dx in range(-half, half + 1):
                    x = x0 + dx
                    y = y0 + dy
                    sc = _junction_score_at(
                        h_resp, v_resp, x, y, border_side=side
                    )
                    if sc > best[2]:
                        best = (float(x), float(y), float(sc))
            x1, y1, sc1 = best
            shift = float(np.hypot(x1 - x0, y1 - y0))
            ok = (
                sc1 >= min_score
                and sc1 >= sc0 + min_improve
                and 0.25 < shift <= max_shift
            )
            if not ok:
                continue
            n_hit += 1
            # Junction lies on both H_i and V_j → samples for both curves.
            h_samples[i].append((x1, y1))
            v_samples[j].append((y1, x1))  # V fit is x(y)

    return {
        "h_samples": h_samples,
        "v_samples": v_samples,
        "n_hit": n_hit,
        "half_px": half,
        "max_shift_px": max_shift,
    }


def load_mesh_feedback_samples(
    feedback_path: Path | None, n_h: int, n_v: int
) -> dict:
    """Interactive pins → strong H/V curve samples (still H∩V mesh)."""
    h_samples: list[list[tuple[float, float]]] = [[] for _ in range(n_h)]
    v_samples: list[list[tuple[float, float]]] = [[] for _ in range(n_v)]
    pins: list[dict] = []
    if feedback_path is None or not Path(feedback_path).exists():
        return {
            "h_samples": h_samples,
            "v_samples": v_samples,
            "n_pins": 0,
            "pins": pins,
            "path": None,
        }
    raw = json.loads(Path(feedback_path).read_text())
    for p in raw.get("corrections") or []:
        i, j = int(p["i"]), int(p["j"])
        if not (0 <= i < n_h and 0 <= j < n_v):
            continue
        x, y = float(p["to"][0]), float(p["to"][1])
        h_samples[i].append((x, y))
        v_samples[j].append((y, x))
        pins.append({"i": i, "j": j, "to": [x, y]})
    return {
        "h_samples": h_samples,
        "v_samples": v_samples,
        "n_pins": len(pins),
        "pins": pins,
        "path": str(feedback_path),
    }


def build_cmap_quadratic_mesh(
    crop: np.ndarray,
    hs: np.ndarray,
    vs: np.ndarray,
    corners: dict,
    *,
    Hb: np.ndarray | None = None,
    Vb: np.ndarray | None = None,
    walls_meta: dict | None = None,
    feedback_path: Path | None = None,
) -> tuple[np.ndarray, dict]:
    """Fig 3.7 — mesh vertices = H∩V of fitted curves (not ink at the knot).

    Furniture hides many grid *points*. Instead: sample visible ink along each
    H and V stroke → single quadratic per line → mesh[i,j] = intersection.
    Thick H room borders (Step 2 Hb) use morph-H centerline samples; thin H
    interpolate between neighboring thick curves; V uses normal-thick ink.
    """
    del Vb  # V room borders not extra-thick on cmap yet
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    morph_h, hblur = _thick_h_response(g)
    vblur = _v_response(g)
    Himg, Wimg = g.shape[:2]

    seed = build_cmap_src_mesh(crop, hs, vs, corners=corners)
    n_h, n_v = seed.shape[:2]
    junc = collect_junction_curve_samples(crop, seed)
    fb_samp = load_mesh_feedback_samples(feedback_path, n_h, n_v)
    if Hb is not None and Hb.shape != (n_h, n_v - 1):
        raise ValueError(f"Hb shape {Hb.shape} != {(n_h, n_v - 1)}")

    period_h = float(np.median(np.diff(hs))) if len(hs) > 1 else 20.0
    period_v = float(np.median(np.diff(vs))) if len(vs) > 1 else 20.0
    half_h = max(12, int(0.65 * period_h))
    half_v = max(10, int(0.45 * period_v))
    # Outer frame search stays near the stroke — don't wander into furniture.
    half_h_border = max(8, int(0.28 * period_h))
    half_v_border = max(8, int(0.28 * period_v))
    peaks_h = _global_thick_h_peaks(morph_h, min_sep=0.40 * period_h)
    retarget_gate = 0.65 * period_h
    interior_sag = max(4.0, 0.10 * period_h)
    # Outer frame is nearly straight on the page — large sag made borders
    # look too concave. Prefer almost-linear (tiny sag) / linear fallback.
    border_sag = max(2.0, 0.04 * period_h)
    chord_dev = max(6.0, 0.14 * period_h)

    tl, tr = corners["tl"], corners["tr"]
    bl, br = corners["bl"], corners["br"]
    thick_idx = [i for i in range(n_h) if _h_line_is_thick(Hb, i, n_h)]

    peak_for_h: dict[int, float] = {}
    unused = list(peaks_h)
    for i in sorted(
        thick_idx,
        key=lambda ii: min([abs(p - float(hs[ii])) for p in peaks_h] or [0]),
    ):
        y_seed = float(hs[i])
        if not unused:
            break
        k = int(np.argmin([abs(p - y_seed) for p in unused]))
        if abs(unused[k] - y_seed) <= retarget_gate:
            peak_for_h[i] = float(unused.pop(k))

    # --- H/V shape from distance-weighted straightness clues ---
    # Clues: outer borders, room-name pills (H edges + V perpendiculars),
    # and each fitted line itself for nearby lines. Closer → stronger.
    # Empty-area gridlines (separate): trusted ink samples for line *position*.
    pills = detect_cmap_label_pills(crop)
    empty_gl = discover_empty_area_gridlines(
        crop, corners, rows=n_h - 1, cols=n_v - 1
    )
    sigma_pill = max(28.0, 1.35 * period_h)
    sigma_line = 1.65  # in line-index units
    sigma_empty = max(10.0, 0.28 * period_h)
    outer_w = 3.0
    pill_w = 2.2
    neighbor_w = 2.0
    empty_w = 3.4  # strong position prior from empty-neighborhood ink

    def _empty_h_samples_near(y_ref: float) -> tuple[np.ndarray, np.ndarray]:
        xs_a: list[float] = []
        ys_a: list[float] = []
        for seg in empty_gl["h_segs"]:
            if abs(float(seg["y"]) - y_ref) > sigma_empty * 1.8:
                continue
            xs_a.extend(float(x) for x in seg["xs"])
            ys_a.extend(float(y) for y in seg["ys"])
        if not xs_a:
            return np.array([], float), np.array([], float)
        return np.asarray(xs_a, float), np.asarray(ys_a, float)

    def _empty_v_samples_near(x_ref: float) -> tuple[np.ndarray, np.ndarray]:
        ys_a: list[float] = []
        xs_a: list[float] = []
        for seg in empty_gl["v_segs"]:
            if abs(float(seg["x"]) - x_ref) > sigma_empty * 1.8:
                continue
            ys_a.extend(float(y) for y in seg["ys"])
            xs_a.extend(float(x) for x in seg["xs"])
        if not xs_a:
            return np.array([], float), np.array([], float)
        return np.asarray(ys_a, float), np.asarray(xs_a, float)

    def _empty_y_target(y_ref: float) -> float | None:
        ys = [
            float(seg["y"])
            for seg in empty_gl["h_segs"]
            if abs(float(seg["y"]) - y_ref) <= sigma_empty * 1.8
        ]
        return float(np.median(ys)) if ys else None

    def _empty_x_target(x_ref: float) -> float | None:
        xs = [
            float(seg["x"])
            for seg in empty_gl["v_segs"]
            if abs(float(seg["x"]) - x_ref) <= sigma_empty * 1.8
        ]
        return float(np.median(xs)) if xs else None

    h_coefs: list[np.ndarray | None] = [None] * n_h
    h_nsamp = [0] * n_h
    x_lo = float(min(tl[0], bl[0]))
    x_hi = float(max(tr[0], br[0]))

    def _fit_outer_h(i: int, end0: np.ndarray, end1: np.ndarray) -> np.ndarray:
        y_seed = float(0.5 * (end0[1] + end1[1]))
        xs, ys = _sample_h_curve_samples(
            morph_h,
            hblur,
            y_seed=y_seed,
            x0=x_lo,
            x1=x_hi,
            half=half_h_border,
            peaks=None,
            n_samples=32,
        )
        xs = np.concatenate([xs, [end0[0], end1[0]]]) if len(xs) else np.array(
            [end0[0], end1[0]], float
        )
        ys = np.concatenate([ys, [end0[1], end1[1]]]) if len(ys) else np.array(
            [end0[1], end1[1]], float
        )
        xs, ys = _reject_samples_far_from_chord(
            xs,
            ys,
            end0=(float(end0[0]), float(end0[1])),
            end1=(float(end1[0]), float(end1[1])),
            max_dev=chord_dev,
        )
        h_nsamp[i] = int(len(xs))
        return _cmap_quad_fit(xs, ys, max_sag_px=border_sag, prefer_linear=True)

    h_top = _fit_outer_h(0, tl, tr)
    h_bot = _fit_outer_h(n_h - 1, bl, br)
    # Fold junction/feedback into outer H offsets (keep outer a,b shape).
    for ii, coef in ((0, h_top), (n_h - 1, h_bot)):
        a, b, c = float(coef[0]), float(coef[1]), float(coef[2])
        xs_e = [p[0] for p in junc["h_samples"][ii]] + [p[0] for p in fb_samp["h_samples"][ii]] * 5
        ys_e = [p[1] for p in junc["h_samples"][ii]] + [p[1] for p in fb_samp["h_samples"][ii]] * 5
        if len(xs_e) >= 2:
            c = float(np.median(np.asarray(ys_e) - (a * np.asarray(xs_e) ** 2 + b * np.asarray(xs_e))))
            coef = np.array([a, b, c], float)
        if ii == 0:
            h_top = coef
        else:
            h_bot = coef
    h_coefs[0], h_coefs[n_h - 1] = h_top, h_bot

    def _c_from_samples(a: float, b: float, xs: np.ndarray, ys: np.ndarray, y_fb: float) -> float:
        if len(xs) >= 3:
            return float(np.median(ys - (a * xs * xs + b * xs)))
        x_m = 0.5 * (x_lo + x_hi)
        return float(y_fb - (a * x_m * x_m + b * x_m))

    def _h_ab_clues(i: int, y_ref: float, neighbor_ab: dict[int, tuple[float, float]] | None = None) -> tuple[float, float]:
        t = i / max(1, n_h - 1)
        fb = (
            (1.0 - t) * float(h_top[0]) + t * float(h_bot[0]),
            (1.0 - t) * float(h_top[1]) + t * float(h_bot[1]),
        )
        clues: list[tuple[float, float, float]] = [
            (outer_w * max(0.15, 1.0 - t), float(h_top[0]), float(h_top[1])),
            (outer_w * max(0.15, t), float(h_bot[0]), float(h_bot[1])),
        ]
        for p in pills:
            d = abs(float(p["cy"]) - y_ref)
            w = pill_w * float(np.exp(-(d * d) / (2.0 * sigma_pill * sigma_pill)))
            if w < 0.05:
                continue
            # Nearly-linear local H: a≈0, b≈m_h
            clues.append((w, 0.0, float(p["m_h"])))
        if neighbor_ab:
            for k, (ak, bk) in neighbor_ab.items():
                if k == i:
                    continue
                d = float(i - k)
                w = neighbor_w * float(np.exp(-(d * d) / (2.0 * sigma_line * sigma_line)))
                if w < 0.05:
                    continue
                clues.append((w, float(ak), float(bk)))
        return _blend_ab_clues(clues, fallback=fb)

    # Pass 1: thick interior H under outer+pill clues only.
    provisional_h: dict[int, tuple[float, float]] = {
        0: (float(h_top[0]), float(h_top[1])),
        n_h - 1: (float(h_bot[0]), float(h_bot[1])),
    }
    for i in thick_idx:
        if i in (0, n_h - 1):
            continue
        y_seed = float(peak_for_h.get(i, hs[i]))
        a, b = _h_ab_clues(i, y_seed, None)
        provisional_h[i] = (a, b)

    # Pass 2: neighbor shape clues + empty-area gridline position samples.
    for i in thick_idx:
        if i in (0, n_h - 1):
            continue
        y_seed = float(peak_for_h.get(i, hs[i]))
        y_empty = _empty_y_target(y_seed)
        if y_empty is not None:
            y_seed = 0.35 * y_seed + 0.65 * y_empty
        guide = [peak_for_h[i]] if i in peak_for_h else None
        a, b = _h_ab_clues(i, y_seed, provisional_h)
        xs, ys = _sample_h_curve_samples(
            morph_h,
            hblur,
            y_seed=y_seed,
            x0=x_lo,
            x1=x_hi,
            half=half_h,
            peaks=guide,
            n_samples=32,
        )
        ex, ey = _empty_h_samples_near(y_seed)
        if len(ex) >= 3:
            reps = max(1, int(round(empty_w)))
            xs = np.concatenate([xs] + [ex] * reps) if len(xs) else np.concatenate([ex] * reps)
            ys = np.concatenate([ys] + [ey] * reps) if len(ys) else np.concatenate([ey] * reps)
        # Junction + human feedback as curve samples (preserve quadratic H∩V).
        jx = [p[0] for p in junc["h_samples"][i]]
        jy = [p[1] for p in junc["h_samples"][i]]
        if jx:
            xs = np.concatenate([xs, np.asarray(jx, float)]) if len(xs) else np.asarray(jx, float)
            ys = np.concatenate([ys, np.asarray(jy, float)]) if len(ys) else np.asarray(jy, float)
        fx = [p[0] for p in fb_samp["h_samples"][i]]
        fy = [p[1] for p in fb_samp["h_samples"][i]]
        if fx:
            reps_f = 5
            xs = np.concatenate([xs] + [np.asarray(fx, float)] * reps_f) if len(xs) else np.concatenate([np.asarray(fx, float)] * reps_f)
            ys = np.concatenate([ys] + [np.asarray(fy, float)] * reps_f) if len(ys) else np.concatenate([np.asarray(fy, float)] * reps_f)
        if len(xs) >= 3:
            pred0 = a * xs * xs + b * xs
            c0 = float(np.median(ys - pred0))
            keep = np.abs(ys - (pred0 + c0)) <= max(8.0, 0.20 * period_h)
            if int(keep.sum()) >= 3:
                xs, ys = xs[keep], ys[keep]
        h_nsamp[i] = int(len(xs))
        c = _c_from_samples(a, b, xs, ys, y_seed)
        h_coefs[i] = np.array([a, b, c], float)
        provisional_h[i] = (a, b)

    # Thin H: distance-weighted (a,b); c between neighboring thick heights.
    anchors = sorted(thick_idx)
    c_at = {i: float(h_coefs[i][2]) for i in anchors if h_coefs[i] is not None}
    for i in range(n_h):
        if h_coefs[i] is not None:
            continue
        y_ref = float(hs[i])
        a, b = _h_ab_clues(i, y_ref, provisional_h)
        prev = max([a_ for a_ in anchors if a_ < i], default=None)
        nxt = min([a_ for a_ in anchors if a_ > i], default=None)
        if prev is None or nxt is None or prev not in c_at or nxt not in c_at:
            c = _c_from_samples(a, b, np.array([]), np.array([]), y_ref)
        else:
            t = (i - prev) / float(nxt - prev)
            c = (1.0 - t) * c_at[prev] + t * c_at[nxt]
        ex, ey = _empty_h_samples_near(y_ref)
        jx = [p[0] for p in junc["h_samples"][i]]
        jy = [p[1] for p in junc["h_samples"][i]]
        fx = [p[0] for p in fb_samp["h_samples"][i]]
        fy = [p[1] for p in fb_samp["h_samples"][i]]
        xs_e = list(ex) + jx + fx * 3
        ys_e = list(ey) + jy + fy * 3
        if len(xs_e) >= 3:
            c_extra = _c_from_samples(
                a, b, np.asarray(xs_e, float), np.asarray(ys_e, float), y_ref
            )
            c = 0.35 * c + 0.65 * c_extra
        h_coefs[i] = np.array([a, b, c], float)
        h_nsamp[i] = int(len(xs_e))

    # --- V curves: outer + pill perpendiculars + neighbor lines ---
    v_coefs: list[np.ndarray | None] = [None] * n_v
    v_nsamp = [0] * n_v
    y_lo = float(min(tl[1], tr[1]))
    y_hi = float(max(bl[1], br[1]))
    sigma_pill_v = max(28.0, 1.35 * period_v)

    def _fit_outer_v(j: int, end0: np.ndarray, end1: np.ndarray) -> np.ndarray:
        x_seed = float(0.5 * (end0[0] + end1[0]))
        ys, xs = _sample_v_curve_samples(
            vblur,
            x_seed=x_seed,
            y0=y_lo,
            y1=y_hi,
            half=half_v_border,
            n_samples=32,
        )
        ys = np.concatenate([ys, [end0[1], end1[1]]]) if len(ys) else np.array(
            [end0[1], end1[1]], float
        )
        xs = np.concatenate([xs, [end0[0], end1[0]]]) if len(xs) else np.array(
            [end0[0], end1[0]], float
        )
        ys, xs = _reject_samples_far_from_chord(
            ys,
            xs,
            end0=(float(end0[1]), float(end0[0])),
            end1=(float(end1[1]), float(end1[0])),
            max_dev=chord_dev,
        )
        v_nsamp[j] = int(len(xs))
        return _cmap_quad_fit(ys, xs, max_sag_px=border_sag, prefer_linear=True)

    v_left = _fit_outer_v(0, tl, bl)
    v_right = _fit_outer_v(n_v - 1, tr, br)
    for jj, coef in ((0, v_left), (n_v - 1, v_right)):
        a, b, c = float(coef[0]), float(coef[1]), float(coef[2])
        ys_e = [p[0] for p in junc["v_samples"][jj]] + [p[0] for p in fb_samp["v_samples"][jj]] * 5
        xs_e = [p[1] for p in junc["v_samples"][jj]] + [p[1] for p in fb_samp["v_samples"][jj]] * 5
        if len(xs_e) >= 2:
            c = float(np.median(np.asarray(xs_e) - (a * np.asarray(ys_e) ** 2 + b * np.asarray(ys_e))))
            coef = np.array([a, b, c], float)
        if jj == 0:
            v_left = coef
        else:
            v_right = coef
    v_coefs[0], v_coefs[n_v - 1] = v_left, v_right

    def _v_ab_clues(j: int, x_ref: float, neighbor_ab: dict[int, tuple[float, float]] | None = None) -> tuple[float, float]:
        t = j / max(1, n_v - 1)
        fb = (
            (1.0 - t) * float(v_left[0]) + t * float(v_right[0]),
            (1.0 - t) * float(v_left[1]) + t * float(v_right[1]),
        )
        clues: list[tuple[float, float, float]] = [
            (outer_w * max(0.15, 1.0 - t), float(v_left[0]), float(v_left[1])),
            (outer_w * max(0.15, t), float(v_right[0]), float(v_right[1])),
        ]
        for p in pills:
            d = abs(float(p["cx"]) - x_ref)
            w = pill_w * float(np.exp(-(d * d) / (2.0 * sigma_pill_v * sigma_pill_v)))
            if w < 0.05:
                continue
            clues.append((w, 0.0, float(p["m_v"])))
        if neighbor_ab:
            for k, (ak, bk) in neighbor_ab.items():
                if k == j:
                    continue
                d = float(j - k)
                w = neighbor_w * float(np.exp(-(d * d) / (2.0 * sigma_line * sigma_line)))
                if w < 0.05:
                    continue
                clues.append((w, float(ak), float(bk)))
        return _blend_ab_clues(clues, fallback=fb)

    provisional_v: dict[int, tuple[float, float]] = {
        0: (float(v_left[0]), float(v_left[1])),
        n_v - 1: (float(v_right[0]), float(v_right[1])),
    }
    for j in range(1, n_v - 1):
        provisional_v[j] = _v_ab_clues(j, float(vs[j]), None)

    for j in range(1, n_v - 1):
        x_seed = float(vs[j])
        x_empty = _empty_x_target(x_seed)
        if x_empty is not None:
            x_seed = 0.35 * x_seed + 0.65 * x_empty
        a, b = _v_ab_clues(j, x_seed, provisional_v)
        ys, xs = _sample_v_curve_samples(
            vblur,
            x_seed=x_seed,
            y0=y_lo,
            y1=y_hi,
            half=half_v,
            n_samples=32,
        )
        ey, ex = _empty_v_samples_near(x_seed)
        if len(ex) >= 3:
            reps = max(1, int(round(empty_w)))
            ys = np.concatenate([ys] + [ey] * reps) if len(ys) else np.concatenate([ey] * reps)
            xs = np.concatenate([xs] + [ex] * reps) if len(xs) else np.concatenate([ex] * reps)
        jy = [p[0] for p in junc["v_samples"][j]]
        jx = [p[1] for p in junc["v_samples"][j]]
        if jx:
            ys = np.concatenate([ys, np.asarray(jy, float)]) if len(ys) else np.asarray(jy, float)
            xs = np.concatenate([xs, np.asarray(jx, float)]) if len(xs) else np.asarray(jx, float)
        fy = [p[0] for p in fb_samp["v_samples"][j]]
        fx = [p[1] for p in fb_samp["v_samples"][j]]
        if fx:
            reps_f = 5
            ys = np.concatenate([ys] + [np.asarray(fy, float)] * reps_f) if len(ys) else np.concatenate([np.asarray(fy, float)] * reps_f)
            xs = np.concatenate([xs] + [np.asarray(fx, float)] * reps_f) if len(xs) else np.concatenate([np.asarray(fx, float)] * reps_f)
        if len(xs) >= 3:
            pred0 = a * ys * ys + b * ys
            c0 = float(np.median(xs - pred0))
            keep = np.abs(xs - (pred0 + c0)) <= max(8.0, 0.20 * period_v)
            if int(keep.sum()) >= 3:
                ys, xs = ys[keep], xs[keep]
        v_nsamp[j] = int(len(xs))
        if len(xs) >= 3:
            c = float(np.median(xs - (a * ys * ys + b * ys)))
        else:
            y_m = 0.5 * (y_lo + y_hi)
            c = float(x_seed - (a * y_m * y_m + b * y_m))
        v_coefs[j] = np.array([a, b, c], float)
        provisional_v[j] = (a, b)

    # --- Mesh vertices = H∩V (intersection of curves; ink at knot not required) ---
    mesh = np.zeros((n_h, n_v, 2), np.float32)
    for i in range(n_h):
        for j in range(n_v):
            x0 = float(seed[i, j, 0])
            y0 = float(seed[i, j, 1])
            x, y = _cmap_hv_intersect(h_coefs[i], v_coefs[j], x0, y0)  # type: ignore[arg-type]
            mesh[i, j] = [
                float(np.clip(x, 0, Wimg - 1)),
                float(np.clip(y, 0, Himg - 1)),
            ]
    mesh[0, 0], mesh[0, -1] = tl, tr
    mesh[-1, 0], mesh[-1, -1] = bl, br

    h_gaps = [
        float(np.linalg.norm(mesh[i + 1, n_v // 2] - mesh[i, n_v // 2]))
        for i in range(n_h - 1)
    ]
    v_gaps = [
        float(np.linalg.norm(mesh[n_h // 2, j + 1] - mesh[n_h // 2, j]))
        for j in range(n_v - 1)
    ]
    meta = {
        "method": "visible_line_samples → quadratic H/V → mesh=H∩V",
        "period_h_seed": round(period_h, 2),
        "period_v_seed": round(period_v, 2),
        "gap_h_med": round(float(np.median(h_gaps)), 2),
        "gap_v_med": round(float(np.median(v_gaps)), 2),
        "gap_h_cv": round(
            float(np.std(h_gaps) / max(1e-6, np.mean(h_gaps))), 3
        ),
        "gap_v_cv": round(
            float(np.std(v_gaps) / max(1e-6, np.mean(v_gaps))), 3
        ),
        "thick_h_indices": thick_idx,
        "h_samples": h_nsamp,
        "v_samples": v_nsamp,
        "thick_h_peak_assign": {
            str(i): round(peak_for_h[i], 1) for i in sorted(peak_for_h)
        },
        "half_h_px": int(half_h),
        "half_v_px": int(half_v),
        "border_sag_px": round(border_sag, 2),
        "border_prefer_linear": True,
        "walls_prior": bool(Hb is not None),
        "walls_meta": walls_meta or None,
        "corners_locked": True,
        "h_shape": "quadratic H∩V; shape=outers+pills+neighbors; pos=empty+junctions+feedback samples",
        "label_pills": [
            {"cx": round(p["cx"], 1), "cy": round(p["cy"], 1), "m_h": round(p["m_h"], 4)} for p in pills
        ],
        "n_label_pills": len(pills),
        "label_pills_raw": pills,
        "n_empty_cells": int(empty_gl["n_empty"]),
        "n_junction_samples": int(junc["n_hit"]),
        "feedback_pins": int(fb_samp["n_pins"]),
        "feedback_path": fb_samp.get("path"),
        "n_empty_h_segs": len(empty_gl["h_segs"]),
        "n_empty_v_segs": len(empty_gl["v_segs"]),
        "empty_cells": empty_gl["empty_cells"],
        "empty_h_segs_draw": [
            {"y": round(float(s["y"]), 1), "x0": round(float(s["x0"]), 1), "x1": round(float(s["x1"]), 1)} for s in empty_gl["h_segs"]
        ],
        "empty_v_segs_draw": [
            {"x": round(float(s["x"]), 1), "y0": round(float(s["y0"]), 1), "y1": round(float(s["y1"]), 1)} for s in empty_gl["v_segs"]
        ],
        "note": (
            "Shape: outers + pills + neighbor lines. Position samples: empty "
            "gridlines + T/+ junctions + feedback pins; mesh remains H∩V of quads"
        ),
    }
    return mesh, meta


def draw_cmap_src_mesh(
    crop: np.ndarray,
    mesh: np.ndarray,
    *,
    Hb: np.ndarray | None = None,
    Vb: np.ndarray | None = None,
    pills: list[dict] | None = None,
) -> np.ndarray:
    """Fig 3.7 — H red / V green; thick-H room borders orange; yellow corners."""
    del Vb
    viz = crop.copy()
    del pills  # shape clues only — never draw on 3.7
    n_h, n_v = mesh.shape[:2]
    for i in range(n_h):
        thick = _h_line_is_thick(Hb, i, n_h)
        for j in range(n_v - 1):
            p0 = tuple(np.round(mesh[i, j]).astype(int))
            p1 = tuple(np.round(mesh[i, j + 1]).astype(int))
            color = (0, 140, 255) if thick else (0, 0, 255)
            cv2.line(viz, p0, p1, color, 2 if thick else 1, cv2.LINE_AA)
    for j in range(n_v):
        for i in range(n_h - 1):
            p0 = tuple(np.round(mesh[i, j]).astype(int))
            p1 = tuple(np.round(mesh[i + 1, j]).astype(int))
            cv2.line(viz, p0, p1, (0, 180, 0), 1, cv2.LINE_AA)
    for i in range(n_h):
        for j in range(n_v):
            p = tuple(np.round(mesh[i, j]).astype(int))
            if i in (0, n_h - 1) and j in (0, n_v - 1):
                cv2.circle(viz, p, 3, (0, 255, 255), -1, cv2.LINE_AA)
                cv2.circle(viz, p, 5, (0, 180, 0), 1, cv2.LINE_AA)
            else:
                cv2.circle(viz, p, 2, (255, 0, 255), -1, cv2.LINE_AA)
    return viz


def fixed_dest_lattice(
    size: int, rows: int, cols: int, pad_frac: float = 0.035
) -> tuple[np.ndarray, np.ndarray]:
    span = (size - 1) / (1.0 + pad_frac)
    off = 0.5 * ((size - 1) - span)
    hs = np.linspace(off, off + span, rows + 1)
    vs = np.linspace(off, off + span, cols + 1)
    return hs, vs


def warp_cmap_from_lattice(
    crop: np.ndarray,
    hs: np.ndarray,
    vs: np.ndarray,
    *,
    size: int = 840,
    pad_frac: float = 0.035,
    corners: dict | None = None,
    mesh: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict]:
    """Remap crop via 3.7 quadratic mesh → square dest lattice (Fig 3.8)."""
    # Local import keeps step3_page usable without pulling crop export path.
    from step3_cmap import remap_with_pad

    rows = len(hs) - 1
    cols = len(vs) - 1
    mesh_meta: dict = {}
    if mesh is None:
        if corners is None:
            mesh = build_cmap_src_mesh(crop, hs, vs, corners=None)
            mesh_meta = {"method": "axis_aligned_hs_vs"}
        else:
            mesh, mesh_meta = build_cmap_quadratic_mesh(crop, hs, vs, corners)
    dst_hs, dst_vs = fixed_dest_lattice(size, rows, cols, pad_frac=pad_frac)
    warp = remap_with_pad(crop, mesh, dst_hs, dst_vs, size)
    meta = {
        "rows": rows,
        "cols": cols,
        "size_from": "step1",
        "warp_size": int(size),
        "pad_frac": float(pad_frac),
        "dst_hs": [round(float(v), 2) for v in dst_hs],
        "dst_vs": [round(float(v), 2) for v in dst_vs],
        "method": "quadratic_mesh → remap_with_pad",
        "outer_from": "locked_3.5_corners",
        "mesh": mesh_meta,
    }
    return warp, mesh, dst_hs, dst_vs, meta


def run_corners_on_crop(
    crop_path: Path,
    out_dir: Path,
    *,
    relock: bool = False,
) -> dict:
    """Fig 3.5 — lock / redraw 4 Corners on innermost border edges."""
    crop = cv2.imread(str(crop_path))
    if crop is None:
        raise FileNotFoundError(crop_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    locked_path = out_dir / "cmap_corners_locked.json"
    if relock or not locked_path.exists():
        found = find_cmap_corners(crop)
        dump = dump_corners(found["corners"])
        locked_path.write_text(json.dumps(dump, indent=2) + "\n")
        (out_dir / "cmap_corners.json").write_text(json.dumps(dump, indent=2) + "\n")
        corners = {k: np.array(v, np.float32) for k, v in dump.items()}
    else:
        corners = load_corners_file(locked_path)
        dump = dump_corners(corners)
        (out_dir / "cmap_corners.json").write_text(json.dumps(dump, indent=2) + "\n")

    corner_viz = draw_cmap_corners(crop, corners)
    cv2.putText(
        corner_viz,
        "3.5 4 Corners LOCKED (innermost)",
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out_dir / "s3_5_corners.jpg"), corner_viz)
    return {
        "corners": dump,
        "locked": True,
        "method": "border_innermost",
        "locked_path": "cmap_corners_locked.json",
        "artifacts": {"3.5": "s3_5_corners.jpg"},
    }


def run_lattice_on_crop(
    crop_path: Path,
    out_dir: Path,
    rows: int,
    cols: int,
    *,
    relock_corners: bool = False,
) -> dict:
    """Fig 3.6 — seed lattice from locked 3.5 corners (does not wipe 3.1–3.5)."""
    crop = cv2.imread(str(crop_path))
    if crop is None:
        raise FileNotFoundError(crop_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Ensure 3.5 exists / is locked before seeding the lattice.
    cmeta = run_corners_on_crop(crop_path, out_dir, relock=relock_corners)
    corners = {k: np.array(v, np.float32) for k, v in cmeta["corners"].items()}
    hs, vs, meta, _ = fit_cmap_seed_lattice(
        crop, rows=rows, cols=cols, corners=corners
    )
    viz = draw_cmap_lattice(crop, hs, vs)
    cv2.putText(
        viz,
        f"3.6 lattice {rows}x{cols} from Step 1",
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out_dir / "s3_6_lattice.jpg"), viz)
    np.save(out_dir / "cmap_hs.npy", hs)
    np.save(out_dir / "cmap_vs.npy", vs)
    meta["corners"] = cmeta["corners"]
    meta["artifacts"] = {"3.5": "s3_5_corners.jpg", "3.6": "s3_6_lattice.jpg"}
    # Drop stale pre-switch names.
    for stale in ("s3_5_lattice.jpg", "s3_6_corners.jpg"):
        p = out_dir / stale
        if p.exists():
            p.unlink()
    return meta


def run_warp_from_lattice(
    crop_path: Path,
    out_dir: Path,
    *,
    rows: int | None = None,
    cols: int | None = None,
    step1_handoff: Path | None = None,
    walls_handoff: Path | None = None,
    warp_size: int = 840,
    relock_corners: bool = False,
) -> dict:
    """Figs 3.5–3.9: corners → lattice → quadratic mesh → warp → dest lattice."""
    if step1_handoff is not None:
        rows, cols = load_step1_size(step1_handoff)
    if rows is None or cols is None:
        raise ValueError("need Step 1 size via --step1-handoff or --rows/--cols")

    crop = cv2.imread(str(crop_path))
    if crop is None:
        raise FileNotFoundError(crop_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    lat = run_lattice_on_crop(
        crop_path, out_dir, rows, cols, relock_corners=relock_corners
    )
    hs = np.asarray(lat["hs"], float)
    vs = np.asarray(lat["vs"], float)
    corners = ensure_locked_corners(out_dir)

    Hb = Vb = None
    walls_meta = None
    wh = walls_handoff or find_default_walls_handoff(out_dir)
    if wh is not None:
        Hb, Vb, walls_meta = load_step2_wall_masks(wh)

    fb_path = out_dir / "mesh_feedback_case29.json"
    mesh, mesh_meta = build_cmap_quadratic_mesh(
        crop,
        hs,
        vs,
        corners,
        Hb=Hb,
        Vb=Vb,
        walls_meta=walls_meta,
        feedback_path=fb_path if fb_path.exists() else None,
    )
    np.save(out_dir / "cmap_src_mesh.npy", mesh)
    mesh_viz = draw_cmap_src_mesh(crop, mesh, Hb=Hb, Vb=Vb)
    label = "3.7 mesh = H∩V of fitted curves"
    cv2.putText(
        mesh_viz,
        label,
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out_dir / "s3_7_src_mesh.jpg"), mesh_viz)
    np.save(out_dir / "cmap_src_mesh.npy", mesh)
    (out_dir / "cmap_src_mesh.json").write_text(
        json.dumps(mesh_meta, indent=2) + "\n"
    )

    warp, mesh, dst_hs, dst_vs, meta = warp_cmap_from_lattice(
        crop, hs, vs, size=warp_size, corners=corners, mesh=mesh
    )
    meta["mesh"] = mesh_meta
    if lat.get("outers"):
        meta["outers"] = lat["outers"]
    meta["corners"] = dump_corners(corners)

    # 3.8 — bare square warp.
    cv2.imwrite(str(out_dir / "s3_8_warp.jpg"), warp)

    # 3.9 — dest lattice overlay.
    lat9 = draw_dest_lattice(warp, dst_hs, dst_vs)
    cv2.putText(
        lat9,
        f"3.9 dest lattice {rows}x{cols} from Step 1",
        (12, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (20, 20, 20),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out_dir / "s3_9_warp_lattice.jpg"), lat9)

    for stale in (
        "s3_5_lattice.jpg",
        "s3_6_corners.jpg",
        "s3_6_src_mesh.jpg",
        "s3_6_warp.jpg",
        "s3_7_warp.jpg",
        "s3_7_warp_lattice.jpg",
        "s3_8_warp_lattice.jpg",
    ):
        p = out_dir / stale
        if p.exists():
            p.unlink()

    np.save(out_dir / "cmap_dst_hs.npy", dst_hs)
    np.save(out_dir / "cmap_dst_vs.npy", dst_vs)
    meta["artifacts"] = {
        "3.5": "s3_5_corners.jpg",
        "3.6": "s3_6_lattice.jpg",
        "3.7": "s3_7_src_mesh.jpg",
        "3.8": "s3_8_warp.jpg",
        "3.9": "s3_9_warp_lattice.jpg",
    }
    return meta



def run_padded_crops_on_warp(
    out_dir: Path,
    *,
    pad_frac: float = 0.20,
    warp_path: Path | None = None,
) -> dict:
    """Fig 3.10 — padded per-cell crops + gapped mosaic from 3.8/3.9."""
    out_dir = Path(out_dir)
    warp_path = warp_path or (out_dir / "s3_8_warp.jpg")
    warp = cv2.imread(str(warp_path))
    if warp is None:
        raise FileNotFoundError(warp_path)
    hs = np.load(out_dir / "cmap_dst_hs.npy").astype(float)
    vs = np.load(out_dir / "cmap_dst_vs.npy").astype(float)
    rows, cols = len(hs) - 1, len(vs) - 1
    size = int(warp.shape[0])
    cells_dir = out_dir / "cells"
    if cells_dir.exists():
        for p in cells_dir.glob("*.jpg"):
            p.unlink()
    cells_dir.mkdir(parents=True, exist_ok=True)

    def cell_rect(r: int, c: int) -> tuple[int, int, int, int]:
        y0, y1 = float(hs[r]), float(hs[r + 1])
        x0, x1 = float(vs[c]), float(vs[c + 1])
        h, w = y1 - y0, x1 - x0
        py, px = pad_frac * h, pad_frac * w
        ya = max(0, int(np.floor(y0 - py)))
        yb = min(size, int(np.ceil(y1 + py)))
        xa = max(0, int(np.floor(x0 - px)))
        xb = min(size, int(np.ceil(x1 + px)))
        return xa, ya, xb, yb

    meta_cells: list[dict] = []
    for r in range(rows):
        for c in range(cols):
            xa, ya, xb, yb = cell_rect(r, c)
            crop = warp[ya:yb, xa:xb].copy()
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
            meta_cells.append(
                {
                    "r": r,
                    "c": c,
                    "file": name,
                    "raw": raw,
                    "xyxy": [xa, ya, xb, yb],
                    "inner": [ix0, iy0, ix1, iy1],
                }
            )

    batch_names: list[str] = []
    for r0 in range(0, rows, 3):
        r1 = min(rows - 1, r0 + 2)
        row_imgs = []
        for r in range(r0, r1 + 1):
            tiles = []
            for c in range(cols):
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
        name = f"batch_rows_{r0}_{r1}.jpg"
        cv2.imwrite(str(out_dir / name), mosaic)
        batch_names.append(name)

    gap = 2
    spacer_v = np.full((72, gap, 3), 32, np.uint8)
    gapped_rows = []
    for r in range(rows):
        parts = []
        for c in range(cols):
            im = cv2.imread(str(cells_dir / f"raw_{r:02d}_{c:02d}.jpg"))
            tile = cv2.resize(im, (72, 72), interpolation=cv2.INTER_AREA)
            parts.append(tile)
            if c < cols - 1:
                parts.append(spacer_v)
        gapped_rows.append(np.hstack(parts))
    gapped = gapped_rows[0]
    for row in gapped_rows[1:]:
        gapped = np.vstack(
            [gapped, np.full((gap, gapped.shape[1], 3), 32, np.uint8), row]
        )
    cv2.imwrite(str(out_dir / "s3_10_padded_mosaic.jpg"), gapped)
    cv2.imwrite(str(out_dir / "padded_mosaic.jpg"), gapped)

    handoff = {
        "status": "CROPS_READY",
        "rows": rows,
        "cols": cols,
        "n": rows,  # legacy alias when square
        "size": size,
        "pad_frac": float(pad_frac),
        "hs": [float(v) for v in hs],
        "vs": [float(v) for v in vs],
        "cells_dir": "cells/",
        "cells": meta_cells,
        "batches": batch_names,
        "mosaic": "s3_10_padded_mosaic.jpg",
        "note": "Padded ~20% crops from 3.8 warp + 3.9 dest lattice",
        "source": "step3_page.run_padded_crops_on_warp",
    }
    (out_dir / "crops_handoff.json").write_text(json.dumps(handoff, indent=2) + "\n")
    return {
        "rows": rows,
        "cols": cols,
        "n_cells": rows * cols,
        "pad_frac": float(pad_frac),
        "batches": batch_names,
        "mosaic": "s3_10_padded_mosaic.jpg",
        "artifacts": {"3.10": "s3_10_padded_mosaic.jpg"},
    }



def run(page_path: Path, out_dir: Path) -> dict:
    page = cv2.imread(str(page_path))
    if page is None:
        raise FileNotFoundError(page_path)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in (
        "s3_1_page.jpg",
        "s3_2_paper.jpg",
        "s3_2_coarse_roi.jpg",  # legacy name
        "s3_3_map_borders.jpg",
        "s3_3_ruled_outers.jpg",  # legacy
        "s3_4_crop.jpg",
        "s3_paper_mask_debug.jpg",
    ):
        p = out_dir / name
        if p.exists():
            p.unlink()

    paper, paper_xywh, paper_meta = detect_paper_mask(page)
    cmap_xywh, map_meta = detect_map_xywh_in_paper(page, paper, paper_xywh)

    # 3.1
    cv2.imwrite(str(out_dir / "s3_1_page.jpg"), page)

    # 3.2 paper only
    paper_viz = page.copy()
    cnts, _ = cv2.findContours(paper, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    overlay = paper_viz.copy()
    cv2.drawContours(overlay, cnts, -1, (40, 200, 80), -1)
    paper_viz = cv2.addWeighted(overlay, 0.18, paper_viz, 0.82, 0)
    cv2.drawContours(paper_viz, cnts, -1, (0, 200, 0), 2)
    px, py, pw, ph = paper_xywh
    cv2.putText(
        paper_viz,
        f"paper_xywh={paper_xywh}",
        (px, max(24, py - 8)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (0, 140, 0),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out_dir / "s3_2_paper.jpg"), paper_viz)

    # 3.3 map borders inside paper
    map_viz = page.copy()
    cv2.drawContours(map_viz, cnts, -1, (0, 180, 0), 1)
    x, y, w, h = cmap_xywh
    cv2.rectangle(map_viz, (x, y), (x + w - 1, y + h - 1), (0, 140, 255), 3)
    cv2.putText(
        map_viz,
        f"cmap_xywh={cmap_xywh} (inside paper)",
        (x, max(24, y - 8)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (0, 100, 220),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(out_dir / "s3_3_map_borders.jpg"), map_viz)

    # 3.4 crop
    crop = page[y : y + h, x : x + w].copy()
    cv2.imwrite(str(out_dir / "s3_4_crop.jpg"), crop)

    payload = {
        "status": "IN_PROGRESS",
        "paper": paper_meta,
        "map": map_meta,
        "cmap_xywh": cmap_xywh,
        "note": "3.2=paper, 3.3=map borders inside paper, 3.4=crop",
        "artifacts": {
            "3.1": "s3_1_page.jpg",
            "3.2": "s3_2_paper.jpg",
            "3.3": "s3_3_map_borders.jpg",
            "3.4": "s3_4_crop.jpg",
        },
    }
    (out_dir / "step3_progress.json").write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def _merge_progress(out_dir: Path, **fields) -> dict:
    prog_path = out_dir / "step3_progress.json"
    prog = json.loads(prog_path.read_text()) if prog_path.exists() else {}
    prog["status"] = "IN_PROGRESS"
    prog.update(fields)
    arts = dict(prog.get("artifacts") or {})
    if "corners" in fields:
        arts["3.5"] = "s3_5_corners.jpg"
    if "lattice" in fields:
        arts["3.5"] = "s3_5_corners.jpg"
        arts["3.6"] = "s3_6_lattice.jpg"
    if "warp" in fields:
        arts["3.5"] = "s3_5_corners.jpg"
        arts["3.6"] = "s3_6_lattice.jpg"
        arts["3.7"] = "s3_7_src_mesh.jpg"
        arts["3.8"] = "s3_8_warp.jpg"
        arts["3.9"] = "s3_9_warp_lattice.jpg"
    if "crops" in fields:
        arts["3.8"] = "s3_8_warp.jpg"
        arts["3.9"] = "s3_9_warp_lattice.jpg"
        arts["3.10"] = "s3_10_padded_mosaic.jpg"
    prog["artifacts"] = arts
    prog_path.write_text(json.dumps(prog, indent=2) + "\n")
    return prog


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--page", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument(
        "--corners-only",
        action="store_true",
        help="Only rebuild Fig 3.5 (locked corners) from existing s3_4_crop.jpg",
    )
    ap.add_argument(
        "--relock-corners",
        action="store_true",
        help="Re-detect 3.5 corners (innermost) and overwrite cmap_corners_locked.json",
    )
    ap.add_argument(
        "--lattice-only",
        action="store_true",
        help="Rebuild Figs 3.5–3.6 (corners + lattice) from existing s3_4_crop.jpg",
    )
    ap.add_argument(
        "--warp-only",
        action="store_true",
        help="Rebuild Figs 3.5–3.9 (corners/lattice/mesh/warp/dest) from crop",
    )
    ap.add_argument(
        "--crops-only",
        action="store_true",
        help="Fig 3.10 padded cell crops from existing s3_8_warp + dest lattice",
    )
    ap.add_argument(
        "--step1-handoff",
        type=Path,
        default=None,
        help="grid_handoff_warp.json — preferred source of rows/cols",
    )
    ap.add_argument(
        "--walls-handoff",
        type=Path,
        default=None,
        help="Step 2 walls_handoff.json (Hb/Vb). Default: ../step2_border/walls_handoff.json",
    )
    ap.add_argument("--rows", type=int, default=None, help="override; prefer --step1-handoff")
    ap.add_argument("--cols", type=int, default=None, help="override; prefer --step1-handoff")
    ap.add_argument("--warp-size", type=int, default=840)
    ap.add_argument(
        "--crop",
        type=Path,
        default=None,
        help="override crop path for --lattice-only / --warp-only",
    )
    args = ap.parse_args(argv)

    rows, cols = args.rows, args.cols
    if args.step1_handoff is not None:
        rows, cols = load_step1_size(args.step1_handoff)

    if args.crops_only:
        meta = run_padded_crops_on_warp(args.out_dir)
        _merge_progress(args.out_dir, crops=meta)
        print(
            f"s3_10_padded_mosaic.jpg  {meta['rows']}x{meta['cols']} "
            f"pad={meta['pad_frac']} cells={meta['n_cells']}"
        )
        return 0

    if args.corners_only or args.lattice_only or args.warp_only:
        crop = args.crop or (args.out_dir / "s3_4_crop.jpg")
        if args.corners_only and not args.lattice_only and not args.warp_only:
            # Always redetect on --corners-only so QA can refresh the lock.
            cmeta = run_corners_on_crop(crop, args.out_dir, relock=True)
            _merge_progress(args.out_dir, corners=cmeta)
            print(f"s3_5_corners.jpg  locked={cmeta['corners']}")
            return 0
        if rows is None or cols is None:
            ap.error("need --step1-handoff (preferred) or --rows/--cols from Step 1")
        if args.lattice_only and not args.warp_only:
            meta = run_lattice_on_crop(
                crop,
                args.out_dir,
                rows,
                cols,
                relock_corners=args.relock_corners,
            )
            _merge_progress(
                args.out_dir,
                corners={"corners": meta.get("corners"), "locked": True},
                lattice=meta,
            )
            print(
                f"s3_5_corners.jpg + s3_6_lattice.jpg  "
                f"{meta['rows']}x{meta['cols']} from Step 1  "
                f"outers={meta['outers']}"
            )
            return 0
        # warp-only (also refreshes 3.5–3.7)
        wmeta = run_warp_from_lattice(
            crop,
            args.out_dir,
            rows=rows,
            cols=cols,
            step1_handoff=args.step1_handoff,
            walls_handoff=args.walls_handoff,
            warp_size=args.warp_size,
            relock_corners=args.relock_corners,
        )
        lat = None
        if (args.out_dir / "cmap_hs.npy").exists():
            hs = np.load(args.out_dir / "cmap_hs.npy")
            vs = np.load(args.out_dir / "cmap_vs.npy")
            lat = {
                "rows": int(len(hs) - 1),
                "cols": int(len(vs) - 1),
                "size_from": "step1",
                "hs": [round(float(v), 2) for v in hs],
                "vs": [round(float(v), 2) for v in vs],
            }
        _merge_progress(
            args.out_dir,
            corners={"corners": wmeta.get("corners"), "locked": True},
            lattice=lat or {},
            warp=wmeta,
        )
        walls_on = (wmeta.get("mesh") or {}).get("walls_prior")
        print(
            f"s3_5_corners + s3_6_lattice + s3_7_src_mesh + "
            f"s3_8_warp + s3_9_warp_lattice  "
            f"{wmeta['rows']}x{wmeta['cols']} from Step 1  size={wmeta['warp_size']}  "
            f"walls_prior={walls_on}"
        )
        return 0

    if args.page is None:
        ap.error("--page is required unless --corners-only / --lattice-only / --warp-only")
    p = run(args.page, args.out_dir)
    if rows is not None and cols is not None:
        crop = args.out_dir / "s3_4_crop.jpg"
        meta = run_lattice_on_crop(crop, args.out_dir, rows, cols)
        wmeta = run_warp_from_lattice(
            crop,
            args.out_dir,
            rows=rows,
            cols=cols,
            step1_handoff=args.step1_handoff,
            walls_handoff=args.walls_handoff,
            warp_size=args.warp_size,
        )
        p["corners"] = {"corners": meta.get("corners"), "locked": True}
        p["lattice"] = meta
        p["warp"] = wmeta
        p["artifacts"].update(
            {
                "3.5": "s3_5_corners.jpg",
                "3.6": "s3_6_lattice.jpg",
                "3.7": "s3_7_src_mesh.jpg",
                "3.8": "s3_8_warp.jpg",
                "3.9": "s3_9_warp_lattice.jpg",
            }
        )
        (args.out_dir / "step3_progress.json").write_text(json.dumps(p, indent=2) + "\n")
        print(
            f"paper={p['paper']['paper_xywh']}  cmap_xywh={p['cmap_xywh']}  "
            f"lattice/warp={meta['rows']}x{meta['cols']} from Step 1"
        )
    else:
        print(
            f"paper={p['paper']['paper_xywh']}  cmap_xywh={p['cmap_xywh']}  "
            f"off_paper={p['map']['off_paper_frac']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
