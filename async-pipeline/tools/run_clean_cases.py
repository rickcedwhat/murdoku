#!/usr/bin/env python3
"""Clean START→handoff runs for cases 26/27/28 with step-through HTML reports.

Uses the checked-in async-pipeline CV modules (v1). By default agent locks
(doors / inventory / clues) are re-applied from golden (28) or prior hybrid
locks (26/27) when available. Pass --harbor-agents to run Steps 2.6 / 3.4 via
Harbor (Codex) instead of replaying prior locks.

Does NOT reuse prior warp/cmap artifacts; each case gets a fresh work tree.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from html import escape
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "cv"
HARBOR_DIR = ROOT / "harbor"

PY = Path(sys.executable)
GOLD28 = ROOT / "fixtures" / "case28" / "golden"

CASES = {
    26: {
        "name": "Grave Robbers",
        "rows": 9,
        "cols": 9,
        "thr": 5.0,
        "n_cmap": 9,
        "portrait_cols": 3,
        "start": {
            "page": ROOT / "fixtures/case26/START/START_page.jpg",
            "diag": ROOT / "fixtures/case26/START/START_diag.jpg",
            "map": ROOT / "fixtures/case26/START/START_map.jpg",
            "people": ROOT / "fixtures/case26/START/START_people.jpg",
        },
        "names": [
            "Archibald",
            "Brigham",
            "Cynthia",
            "Della",
            "Elizabeth",
            "Finn",
            "Grover",
            "Hartley",
            "Valeria",
        ],
        "agent_doors": None,  # no golden doors file yet
        "agent_clues": ROOT / "fixtures/case26/golden/clues_handoff.json",
        "agent_objects": ROOT / "fixtures/case26/golden/cells_handoff.json",
    },
    27: {
        "name": "The Oregon Trail",
        "rows": 9,
        "cols": 12,
        "thr": 5.0,
        # rectangular board; Step 3 page path uses Step-1 rows×cols (not square-n)
        "n_cmap": 12,
        "portrait_cols": 3,
        "start": {
            "page": ROOT / "fixtures/case27/START/START_page.jpg",
            "diag": ROOT / "fixtures/case27/START/START_diag.jpg",
            "map": ROOT / "fixtures/case27/START/START_map.jpg",
            "people": ROOT / "fixtures/case27/START/START_people.jpg",
        },
        # Multi-panel page (cmap + legend + schematic + murderer box). CV locate
        # on full paper / right-bottom steals the answer chrome; agent locks the
        # schematic inset. Paper detect (1.2) still runs on START_page first.
        "schematic_xywh": [141, 1092, 760, 700],
        "schematic_xywh_locked_by": "agent",
        "names": [
            "Alice",
            "Buck",
            "Corianna",
            "Diane",
            "Enid",
            "Fabian",
            "Gordon",
            "Hayes",
            "Viviana",
        ],
        "agent_doors": None,
        "agent_clues": ROOT / "fixtures/case27/golden/clues_handoff.json",
        "agent_objects": ROOT / "fixtures/case27/golden/cells_handoff.json",
    },
    28: {
        "name": "The Duel",
        # The split diagram photo includes a strip of the map and an answer
        # box. These coordinates apply only to that photo, never to a full page.
        "diag_xywh": [0, 134, 578, 615],
        "rows": 12,
        "cols": 12,
        "thr": 5.1,
        "n_cmap": 12,
        "portrait_cols": 4,
        "start": {
            "page": ROOT / "fixtures/case28/START/START_page.jpg",
            "diag": ROOT / "fixtures/case28/START/START_diag.jpg",
            "map": ROOT / "fixtures/case28/START/START_map.jpg",
            "legend": ROOT / "fixtures/case28/START/START_legend.jpg",
            "people": ROOT / "fixtures/case28/START/START_people.jpg",
            "people_full": GOLD28 / "people_full.jpg",
        },
        "names": [
            "Adeline",
            "Bobby",
            "Charlotte",
            "Dalton",
            "Emil",
            "Fred",
            "Geraldine",
            "Hugo",
            "Isaac",
            "Jake",
            "Kate",
            "Vinny",
        ],
        "agent_doors": GOLD28 / "step2_handoff.json",
        "agent_clues": GOLD28 / "step4_handoff.json",
        "agent_objects": GOLD28 / "step3_handoff.json",
    },
    29: {
        "name": "The Saloon",
        # size hint for locate only — Fig 1.5 CV locks rows/cols (Saloon is 10×10)
        "rows": 10,
        "cols": 10,
        "thr": 7.0,  # Case 29: 2.5 sweep option 4 (agent/human pick)
        "n_cmap": 10,
        "portrait_cols": 3,
        "start": {
            "page": ROOT / "fixtures/case29/START/page73_upright.jpg",
            "diag": ROOT / "fixtures/case29/START/START_diag.jpg",
            "map": ROOT / "fixtures/case29/START/START_map.jpg",
            "people": ROOT / "fixtures/case29/START/START_people.jpg",
        },
        # Multi-panel page: CV locate on full page fails quality gate; agent/prep
        # locks schematic ROI (xywh on START_page). Output of 1.2 → feeds 1.3+.
        "schematic_xywh": [60, 597, 334, 346],
        "schematic_xywh_locked_by": "agent",
        # Optional seed only — Step 3.2 re-locates then clamps inside paper.
        "cmap_xywh": [65, 35, 637, 553],
        "cmap_xywh_locked_by": "cv_paper_clamp",
        "names": [
            "Albert",
            "Brienna",
            "Clara",
            "Dudley",
            "Emilia",
            "Flora",
            "Gail",
            "Hudson",
            "Ignatius",
            "Viggo",
        ],
        "agent_doors": None,
        "agent_clues": ROOT / "fixtures/case29/START/clues_handoff.json",
        "agent_objects": None,
    },
}

CSS = """
body{font-family:system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:24px 16px 64px;background:#f6f3ea;color:#1c2a2e}
nav{display:flex;flex-wrap:wrap;gap:12px;margin-bottom:16px} nav a{color:#345}
figure{margin:16px 0} img{max-width:100%;height:auto;border:1px solid #ccc;background:#fff;border-radius:8px}
.verdict{padding:12px 14px;border-radius:8px;background:#e7f5ea;border:1px solid #b7d8c0;margin:12px 0}
.fail{background:#fde8e8;border-color:#e0a0a0}
.warn{background:#fff6d8;border:1px solid #e0d09a;padding:12px 14px;border-radius:8px;margin:12px 0}
.note{padding:12px 14px;border-radius:8px;background:#fff6d8;border:1px solid #e0d09a;margin:12px 0}
figcaption{color:#556;font-size:13px;margin-top:6px}
table{border-collapse:collapse;margin:12px 0} td,th{border:1px solid #ccc;padding:4px 10px;text-align:left}
code{background:#eee;padding:1px 5px;border-radius:4px}
.card{display:block;padding:16px 18px;margin:12px 0;background:#fff;border:1px solid #ddd;border-radius:10px;text-decoration:none;color:inherit}
.substep{margin:28px 0;padding:16px 18px;background:#fff;border:1px solid #ddd;border-radius:10px}
.substep h2{margin:0 0 8px;font-size:18px}
.substep .meta{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:13px;color:#445;margin:10px 0 14px}
.substep .meta b{color:#1c2a2e}
.ok{color:#1a7f37;font-weight:700}.bad{color:#b00020;font-weight:700}.pend{color:#888}
"""

# Canonical Step 1 report cards — must match PIPELINE.md.
STEP3_SUBSTEPS = [
    {
        "id": "3.1",
        "title": "START page",
        "what": "Full photographed book page (cmap + schematic + chrome).",
        "how": "Same case pack as Step 1.1 — not computed.",
        "inp": "case START pack",
        "out": "s3_1_page.jpg",
        "asset": "s3_1_page.jpg",
    },
    {
        "id": "3.2",
        "title": "Paper",
        "what": "Find the book page (sheet of paper) in the photo.",
        "how": "GrabCut: photo border = non-page, center = page (any background).",
        "inp": "3.1",
        "out": "s3_2_paper.jpg",
        "asset": "s3_2_paper.jpg",
    },
    {
        "id": "3.3",
        "title": "Map borders",
        "what": "Outer rectangle of the color-map art inside the paper.",
        "how": "Blank paper stock vs printed map; shrink to the map (not the paper edge).",
        "inp": "3.1 + 3.2",
        "out": "s3_3_map_borders.jpg",
        "asset": "s3_3_map_borders.jpg",
    },
    {
        "id": "3.4",
        "title": "Cmap crop",
        "what": "Extract the color-map board.",
        "how": "Crop page to the 3.3 map box.",
        "inp": "3.1 + 3.3",
        "out": "s3_4_crop.jpg",
        "asset": "s3_4_crop.jpg",
    },
    {
        "id": "3.5",
        "title": "4 Corners",
        "what": "Thick-black map-frame corners TL / TR / BL / BR.",
        "how": "LOCKED. H∩V innermost edges of the thick frame L (content-side corner, not centerline/outer tip).",
        "inp": "3.4",
        "out": "s3_5_corners.jpg",
        "asset": "s3_5_corners.jpg",
    },
    {
        "id": "3.6",
        "title": "Lattice on crop",
        "what": "(rows+1)×(cols+1) seed lattice on the cmap crop.",
        "how": "Size from Step 1 (no recount). Locked 3.5 corners → even ladder → soft ink snap.",
        "inp": "3.4 + 3.5 + Step 1 rows/cols",
        "out": "s3_6_lattice.jpg",
        "asset": "s3_6_lattice.jpg",
    },
    {
        "id": "3.7",
        "title": "Source mesh",
        "what": "Quadratic H/V + border mesh (Step 1.7 parallel, cmap-only).",
        "how": "Distance-weighted straightness: outer borders + room-name pill H edges (V=perp) + each line clues neighbors; samples set height only; knots = H∩V.",
        "inp": "3.4 + 3.5 + 3.6 + Step 2 Hb",
        "out": "s3_7_src_mesh.jpg",
        "asset": "s3_7_src_mesh.jpg",
    },
    {
        "id": "3.8",
        "title": "Cmap square warp",
        "what": "Rectify cmap to a square pixel lattice.",
        "how": "Mesh/remap → fixed even dest lattice.",
        "inp": "3.4 + 3.7",
        "out": "s3_8_warp.jpg",
        "asset": "s3_8_warp.jpg",
    },
    {
        "id": "3.9",
        "title": "Dest lattice",
        "what": "Even H/V lines on the cmap warp.",
        "how": "Overlay dest hs/vs from remap.",
        "inp": "3.8",
        "out": "s3_9_warp_lattice.jpg",
        "asset": "s3_9_warp_lattice.jpg",
    },
    {
        "id": "3.10",
        "title": "Padded cell crops",
        "what": "Per-cell tiles (+ row batches).",
        "how": "Pad ~20%; gapped mosaic.",
        "inp": "3.8 + 3.9",
        "out": "s3_10_padded_mosaic.jpg",
        "asset": "s3_10_padded_mosaic.jpg",
    },
    {
        "id": "3.11",
        "title": "Agent inventory",
        "what": "What is in each cell.",
        "how": "Agent on padded crops; center-empty rule.",
        "inp": "3.10",
        "out": "s3_11_inventory.jpg",
        "asset": "s3_11_inventory.jpg",
    },
    {
        "id": "3.12",
        "title": "Overlay lock",
        "what": "Board summary + handoff.",
        "how": "Paint objects on warp; write handoff.json.",
        "inp": "3.11",
        "out": "s3_12_summary.jpg",
        "asset": "s3_12_summary.jpg",
    },
]


STEP2_SUBSTEPS = [
    {
        "id": "2.1",
        "title": "Working base",
        "what": "Step-1 dest lattice on the shaded warp — Step 2 starts where 1.9 left off.",
        "how": "Copy Fig 1.9 (warp + h/v_lines_warped). No new lattice discovery.",
        "inp": "Step 1.9",
        "out": "s2_1_base.jpg",
        "asset": "s2_1_base.jpg",
    },
    {
        "id": "2.2",
        "title": "Ink-refine lines",
        "what": "Same lattice, snapped to darkest ink for width sampling.",
        "how": "Darkest-ink polyfit per H/V line (measurement refine only).",
        "inp": "2.1 + Step 1 handoff",
        "out": "s2_2_ink_refine.jpg",
        "asset": "s2_2_ink_refine.jpg",
    },
    {
        "id": "2.3",
        "title": "Stroke widths",
        "what": "Median dark-ink width on each unit edge.",
        "how": "Sample along refined lines → Hw / Vw; color by width.",
        "inp": "2.1 + 2.2",
        "out": "s2_3_widths.jpg",
        "asset": "s2_3_widths.jpg",
    },
    {
        "id": "2.5",
        "title": "Thr sweep",
        "what": "Pick thr from a short sweep (CV auto if clean; agent if ambiguous).",
        "how": "Reclassify at 5.1 / 5.5 / 6.0 / 7.0. Chosen thr feeds 2.4.",
        "inp": "2.3",
        "out": "s2_5_thr_sweep.jpg",
        "asset": "s2_5_thr_sweep.jpg",
    },
    {
        "id": "2.4",
        "title": "Thick vs thin",
        "what": "Binary wall masks Hb / Vb at the chosen thr.",
        "how": "Hw,Vw ≥ thr; force outer frame thick.",
        "inp": "2.3 + 2.5",
        "out": "s2_4_walls.jpg",
        "asset": "s2_4_walls.jpg",
    },
    {
        "id": "2.6",
        "title": "Doors",
        "what": "Door pills on thick walls only.",
        "how": "Agent (Harbor step2-doors). Seal missing wall under door.",
        "inp": "2.4",
        "out": "s2_6_doors.jpg",
        "asset": "s2_6_doors.jpg",
    },
    {
        "id": "2.7",
        "title": "Rooms",
        "what": "Room polyominoes from sealed walls.",
        "how": "Union-find / flood-fill open cells (CV).",
        "inp": "2.4 + 2.6",
        "out": "s2_7_rooms.jpg",
        "asset": "s2_7_rooms.jpg",
    },
    {
        "id": "2.8",
        "title": "Board summary",
        "what": "Step-2 handoff overview.",
        "how": "Composite walls + doors + room colors (when doors present).",
        "inp": "2.7",
        "out": "s2_8_summary.jpg",
        "asset": "s2_8_summary.jpg",
    },
]


STEP1_SUBSTEPS = [
    {
        "id": "1.1",
        "title": "START page",
        "what": "Full photographed book page (may include cmap art + schematic + chrome).",
        "how": "Provided by case prep — not computed. Prefer START_page / configured page; never a map stub or a pre-cropped diag.",
        "inp": "case START pack",
        "out": "s1_1_start.jpg (= START_page.jpg)",
        "asset": "s1_1_start.jpg",
    },
    {
        "id": "1.2",
        "title": "Paper",
        "what": "Find the book page (sheet of paper) in the photo.",
        "how": "Same as Step 3.2: GrabCut with photo-border = non-page, center = page. Background-agnostic.",
        "inp": "1.1",
        "out": "s1_2_paper.jpg",
        "asset": "s1_2_paper.jpg",
    },
    {
        "id": "1.2b",
        "title": "Shadow",
        "what": "If the left gutter shadow is harsh, stitch a one-pass deshadow into the original page.",
        "how": "Gate on left-vs-mid paper darkness. When needed and a generated deshadow exists, register it, replace only the lighting-changed left band, and keep the original pixels elsewhere. Otherwise pass the original page through.",
        "inp": "1.1 + 1.2",
        "out": "s1_2b_shadow.jpg",
        "asset": "s1_2b_shadow.jpg",
    },
    {
        "id": "1.3",
        "title": "Schematic parchment",
        "what": "Floating parchment scrap that holds the schematic (inside 1.2 paper).",
        "how": "Locate diagram dark-border core in the paper, then ring-expand while parchment-like until page stock / shadow (1.2-style grow). Agent may lock schematic_xywh when needed.",
        "inp": "1.1 + 1.2",
        "out": "s1_3_coarse_roi.jpg (orange box on page)",
        "asset": "s1_3_coarse_roi.jpg",
    },
    {
        "id": "1.4",
        "title": "Ruled outer borders",
        "what": "Lock the four outer ink borders (not crop-edge / drop-shadow).",
        "how": "Ruled-line score + snap inside 1.3 parchment; store outer_hl / outer_vl in page coords.",
        "inp": "1.1 + 1.3",
        "out": "s1_4_ruled_outers.jpg (green box only)",
        "asset": "s1_4_ruled_outers.jpg",
    },
    {
        "id": "1.5",
        "title": "Schematic crop",
        "what": "Extract the board with fixed breathing pads from locked outers.",
        "how": "_crop_xywh_from_outers (+ optional top-only label trim).",
        "inp": "1.1 + 1.4",
        "out": "s1_5_crop.jpg",
        "asset": "s1_5_crop.jpg",
    },
    {
        "id": "1.6",
        "title": "Grid size",
        "what": "Measure rows × cols from ink evidence between locked outers.",
        "how": "Morph projections → interior peaks → median period → round(span/period). Fig shows peaks + math.",
        "inp": "1.5 + 1.4",
        "out": "s1_6_grid_size.jpg",
        "asset": "s1_6_grid_size.jpg",
    },
    {
        "id": "1.7",
        "title": "Seed lattice",
        "what": "(rows+1) H and (cols+1) V seed lines between locked outers.",
        "how": "In-crop peaks → force outers to 1.4 → even ladder if spacing CV>0.12.",
        "inp": "1.5 + 1.6",
        "out": "s1_7_seed_lattice.jpg",
        "asset": "s1_7_seed_lattice.jpg",
    },
    {
        "id": "1.8",
        "title": "Source mesh",
        "what": "Intersection mesh following paper curl, including the curved diagram border.",
        "how": "Quadratic border + Coons; neighbor spacing; edge sandwich (mid vs both sides); one quadratic/line.",
        "inp": "1.5 + 1.7",
        "out": "s1_8_curved_mesh.jpg",
        "asset": "s1_8_curved_mesh.jpg",
    },
    {
        "id": "1.9",
        "title": "Warp",
        "what": "Rectify board to a square pixel lattice.",
        "how": "remap_mesh_to_lattice (bilinear). Case-26-only second straighten gated.",
        "inp": "1.5 + 1.8",
        "out": "s1_9_warp.jpg",
        "asset": "s1_9_warp.jpg",
    },
    {
        "id": "1.10",
        "title": "Dest lattice",
        "what": "Even indexed H/V lines on the warp (handoff geometry).",
        "how": "Overlay h_lines_warped / v_lines_warped — no second remap.",
        "inp": "1.9",
        "out": "s1_10_warp_lattice.jpg",
        "asset": "s1_10_warp_lattice.jpg",
    },
]


def run_cmd(cmd: list, times: dict, label: str) -> None:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    t0 = time.perf_counter()
    subprocess.check_call(cmd)
    times[label] = round(time.perf_counter() - t0, 3)


def write_html(path: Path, title: str, nav: str, body: str) -> None:
    path.write_text(
        f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'/>"
        f"<title>{escape(title)}</title><style>{CSS}</style></head><body>"
        f"{nav}<h1>{escape(title)}</h1>{body}</body></html>\n"
    )


def nav_for(case_id: int, steps_ok: dict) -> str:
    def mark(k):
        st = steps_ok.get(k)
        if st is True:
            return "✓"
        if st is False:
            return "✗"
        return "·"

    # Hub is two levels up (runs/<stamp>/index.html ← caseN/report/).
    links = [
        ("../../index.html", "← All cases"),
        ("index.html", "Case"),
        ("step1_size.html", f"Step 1 {mark(1)}"),
        ("step2_rooms.html", f"Step 2 {mark(2)}"),
        ("step3_cells.html", f"Step 3 {mark(3)}"),
        ("step4_clues.html", f"Step 4 {mark(4)}"),
    ]
    if case_id == 28:
        links.append(("step5_solve.html", f"Step 5 {mark(5)}"))
    parts = []
    for href, label in links:
        prefix = "" if href.startswith(".") or href.startswith("/") else "./"
        parts.append(f"<a href='{prefix}{href}'>{escape(label)}</a>")
    return "<nav>" + "".join(parts) + "</nav>"


def overlay_walls(warp_path: Path, walls: dict, out_path: Path, doors: list) -> None:
    img = cv2.imread(str(warp_path))
    hs = np.asarray(walls["hs"], float)
    vs = np.asarray(walls["vs"], float)
    Hb = np.asarray(walls["Hb"])
    Vb = np.asarray(walls["Vb"])
    ov = img.copy()
    for r in range(Hb.shape[0]):
        for c in range(Hb.shape[1]):
            if not Hb[r, c]:
                continue
            y = int(round(hs[r]))
            x0, x1 = int(round(vs[c])), int(round(vs[c + 1]))
            cv2.line(ov, (x0, y), (x1, y), (40, 40, 220), 2, cv2.LINE_AA)
    for r in range(Vb.shape[0]):
        for c in range(Vb.shape[1]):
            if not Vb[r, c]:
                continue
            x = int(round(vs[c]))
            y0, y1 = int(round(hs[r])), int(round(hs[r + 1]))
            cv2.line(ov, (x, y0), (x, y1), (40, 40, 220), 2, cv2.LINE_AA)
    for d in doors:
        kind = d.get("kind") or d.get("dir")
        r, c = int(d["r"]), int(d["c"])
        if kind == "H":
            y = int(round(hs[r]))
            x0, x1 = int(round(vs[c])), int(round(vs[c + 1]))
            mid = (x0 + x1) // 2
            cv2.line(ov, (mid - 10, y), (mid + 10, y), (0, 200, 255), 4, cv2.LINE_AA)
        else:
            x = int(round(vs[c]))
            y0, y1 = int(round(hs[r])), int(round(hs[r + 1]))
            mid = (y0 + y1) // 2
            cv2.line(ov, (x, mid - 10), (x, mid + 10), (0, 200, 255), 4, cv2.LINE_AA)
    cv2.imwrite(str(out_path), ov)


def overlay_rooms(warp_path: Path, walls: dict, rooms: list, out_path: Path) -> None:
    img = cv2.imread(str(warp_path))
    hs = np.asarray(walls["hs"], float)
    vs = np.asarray(walls["vs"], float)
    ov = img.copy()
    rng = np.random.default_rng(0)
    for i, room in enumerate(rooms):
        color = tuple(int(x) for x in rng.integers(40, 220, size=3))
        cells = room.get("cells") or []
        for cell in cells:
            if isinstance(cell, str):
                r, c = map(int, cell.split(","))
            else:
                r, c = int(cell[0]), int(cell[1])
            y0, y1 = int(round(hs[r])), int(round(hs[r + 1]))
            x0, x1 = int(round(vs[c])), int(round(vs[c + 1]))
            patch = ov[y0:y1, x0:x1]
            tint = np.full_like(patch, color)
            ov[y0:y1, x0:x1] = cv2.addWeighted(patch, 0.55, tint, 0.45, 0)
        if cells:
            cell0 = cells[0]
            if isinstance(cell0, str):
                r, c = map(int, cell0.split(","))
            else:
                r, c = int(cell0[0]), int(cell0[1])
            cv2.putText(
                ov,
                str(room.get("id", i)),
                (int(round(vs[c])) + 6, int(round(hs[r])) + 18),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (20, 20, 20),
                2,
                cv2.LINE_AA,
            )
    cv2.imwrite(str(out_path), ov)


def load_doors(path: Path | None) -> list:
    if path is None or not path.exists():
        return []
    raw = json.loads(path.read_text())
    if isinstance(raw, list):
        return raw
    return list(raw.get("doors") or [])


def run_harbor_agent(case_dir: Path, step: str, case_id: int, times: dict, label: str) -> Path:
    """Invoke harbor/run_step.py; returns collected handoff path."""
    cmd = [
        sys.executable,
        str(HARBOR_DIR / "run_step.py"),
        "--case-dir",
        str(case_dir),
        "--step",
        step,
        "--case",
        str(case_id),
        "--agent",
        os.environ.get("MURDOKU_HARBOR_AGENT", "codex"),
    ]
    print("+", " ".join(cmd), flush=True)
    t0 = time.perf_counter()
    env = os.environ.copy()
    env.setdefault("CODEX_FORCE_AUTH_JSON", "1")
    subprocess.check_call(cmd, env=env)
    times[label] = round(time.perf_counter() - t0, 3)
    if step in ("2.6", "2", "doors"):
        return case_dir / "step2_border" / "doors_handoff.json"
    return case_dir / "step3_cells" / "objects_handoff.json"


def fig(src: str, caption: str) -> str:
    return (
        f"<figure><img src='{escape(src)}' alt=''/>"
        f"<figcaption>{caption}</figcaption></figure>"
    )


def substep_card(
    *,
    sid: str,
    title: str,
    what: str,
    how: str,
    inp: str,
    out: str,
    asset_rel: str | None,
) -> str:
    img = (
        f"<figure><img src='{escape(asset_rel)}' alt=''/>"
        f"<figcaption><b>Fig. {escape(sid)}</b> — {escape(title)}</figcaption></figure>"
        if asset_rel
        else "<p class='pend'>artifact missing</p>"
    )
    return (
        f"<section class='substep' id='fig-{escape(sid)}'>"
        f"<h2>Fig. {escape(sid)} — {escape(title)}</h2>"
        f"<div class='meta'>"
        f"<b>What</b><span>{escape(what)}</span>"
        f"<b>How</b><span>{escape(how)}</span>"
        f"<b>Input</b><span>{escape(inp)}</span>"
        f"<b>Output</b><span><code>{escape(out)}</code></span>"
        f"</div>{img}</section>"
    )


def run_case(
    case_id: int,
    work_root: Path,
    *,
    harbor_agents: bool = False,
    max_step: int = 5,
    from_scratch: bool = False,
) -> dict:
    cfg = CASES[case_id]
    work = work_root / f"case{case_id}"
    if work.exists():
        shutil.rmtree(work)
    report = work / "report"
    assets = report / "assets"
    for d in (work, report, assets, work / "START"):
        d.mkdir(parents=True)

    shutil.copy2(ROOT / "PIPELINE.md", report / "PIPELINE.md")
    # explicit START copies
    mapping = {
        "page": "START_page.jpg",
        "diag": "START_diag.jpg",
        "map": "START_map.jpg",
        "legend": "START_legend.jpg",
        "people": "START_people.jpg",
    }
    for key, fname in mapping.items():
        src = cfg["start"].get(key)
        if src is None or not Path(src).exists():
            continue
        shutil.copy2(src, work / "START" / fname)
        shutil.copy2(src, assets / fname)
    # Fig 1.1 = full unedited START page (PIPELINE contract).
    # Prefer configured `page`. Never show the color-map stub or a pre-cropped
    # diag when a real page exists (Case 29 regression: page73 → tiny diag).
    # Split packs without a page photo: Fig 1.1 = START_diag (the unedited
    # schematic photo). Step 3 still uses START_map as its board photograph.
    has_real_page = bool(cfg["start"].get("page")) and Path(cfg["start"]["page"]).exists()
    page_work = work / "START" / "START_page.jpg"
    map_work = work / "START" / "START_map.jpg"
    diag_work = work / "START" / "START_diag.jpg"
    if has_real_page:
        fig11 = page_work
    elif diag_work.exists():
        fig11 = diag_work
    else:
        fig11 = page_work if page_work.exists() else None
    if fig11 is not None and fig11.exists():
        shutil.copy2(fig11, assets / "s1_1_start.jpg")
        shutil.copy2(fig11, assets / "START_page.jpg")
    # Step 3 page path: real multi-panel page, else color-map photo (not diag).
    if not has_real_page:
        if map_work.exists():
            shutil.copy2(map_work, page_work)
        elif not page_work.exists() and diag_work.exists():
            shutil.copy2(diag_work, page_work)

    times: dict[str, float] = {}
    steps_ok: dict[int, bool | None] = {1: None, 2: None, 3: None, 4: None, 5: None}
    errors: list[str] = []
    notes: list[str] = []
    t_all = time.perf_counter()
    doors: list = []
    notes.append(f"Bench: max_step={max_step}; from_scratch={from_scratch}; py={PY}")
    if harbor_agents:
        notes.append("Harbor agents enabled — Steps 2.6 / 3.4 will run via Harbor (no golden replay).")
    elif from_scratch or max_step <= 3:
        notes.append("From-scratch CV — no prior door/inventory locks re-applied.")
    else:
        doors = load_doors(cfg.get("agent_doors"))
        if doors:
            notes.append(f"Agent doors re-applied ({len(doors)}).")
        else:
            notes.append("No agent doors lock — Step 2.6 empty for this clean CV run.")

    # --- Step 1 ---
    step1 = work / "step1_warp"
    # Step 3 may have put a color map at START_page for a split photo
    # pack. Use the same source as Fig 1.1 even if a configured page is absent.
    step1_input = page_work if has_real_page else diag_work
    try:
        step1_cmd = [
            str(PY),
            str(CV / "step1_warp.py"),
            "--diag",
            str(step1_input),
            "--out-dir",
            str(step1),
            "--rows",
            str(cfg["rows"]),
            "--cols",
            str(cfg["cols"]),
            "--warp-size",
            "840",
        ]
        panel = cfg.get("schematic_xywh" if has_real_page else "diag_xywh")
        if panel:
            step1_cmd += ["--schematic-xywh", *map(str, panel)]
            notes.append(f"Step1 diagram panel on {step1_input.name}: {panel}")
        run_cmd(
            step1_cmd,
            times,
            "step1_warp",
        )
        # Chronological Step 1 artifacts (PIPELINE.md Fig 1.2–1.10).
        for name in (
            "s1_2_paper.jpg",
            "s1_3_coarse_roi.jpg",
            "s1_4_ruled_outers.jpg",
            "s1_5_crop.jpg",
            "s1_6_grid_size.jpg",
            "s1_7_seed_lattice.jpg",
            "s1_8_curved_mesh.jpg",
            "s1_9_warp.jpg",
            "s1_10_warp_lattice.jpg",
            # legacy aliases for harbor / older links
            "s1_9_warp_lattice.jpg",
            "crop.jpg",
            "curved_lattice.jpg",
            "warp.jpg",
            "page_crop_box.jpg",
        ):
            if (step1 / name).exists():
                shutil.copy2(step1 / name, assets / name if name.startswith("s1_") else assets / f"step1_{name}")
        hand1 = json.loads((step1 / "grid_handoff_warp.json").read_text())
        # Keep legacy step1_grid.jpg alias of dest lattice.
        if (step1 / "s1_10_warp_lattice.jpg").exists():
            shutil.copy2(step1 / "s1_10_warp_lattice.jpg", assets / "step1_grid.jpg")
        elif (step1 / "s1_9_warp_lattice.jpg").exists():
            shutil.copy2(step1 / "s1_9_warp_lattice.jpg", assets / "step1_grid.jpg")
        elif (step1 / "warp.jpg").exists():
            warp = cv2.imread(str(step1 / "warp.jpg"))
            hs = np.asarray(hand1.get("h_lines_warped") or hand1.get("hs"), float)
            vs = np.asarray(hand1.get("v_lines_warped") or hand1.get("vs"), float)
            grid = warp.copy()
            for y in hs:
                cv2.line(grid, (0, int(round(y))), (grid.shape[1] - 1, int(round(y))), (0, 200, 0), 1)
            for x in vs:
                cv2.line(grid, (int(round(x)), 0), (int(round(x)), grid.shape[0] - 1), (0, 200, 0), 1)
            cv2.imwrite(str(assets / "step1_grid.jpg"), grid)
        # quality_ok comes from step1_warp gate; also require low in-crop CV
        cv = hand1.get("in_crop_spacing_cv") or {}
        qok = bool(hand1.get("quality_ok", True))
        if cv.get("h", 0) > 0.25 or cv.get("v", 0) > 0.25:
            qok = False
        steps_ok[1] = qok
        if not qok:
            errors.append("step1: quality_ok false after warp")
        notes.append(
            f"Step1 roi={hand1.get('crop_meta', {}).get('roi')} "
            f"crop={hand1.get('crop_window_xywh')} "
            f"spacing_cv={cv}"
        )
    except Exception as e:
        steps_ok[1] = False
        errors.append(f"step1: {e}")
        traceback.print_exc()

    # --- Step 2 ---
    step2 = work / "step2_border"
    doors_path = work / "doors_agent.json"
    doors_path.write_text(json.dumps({"doors": doors}, indent=2))
    rooms = []
    walls = {}
    try:
        if not steps_ok[1]:
            raise RuntimeError("step1 failed")
        lattice_jpg = step1 / "s1_10_warp_lattice.jpg"
        if not lattice_jpg.exists():
            lattice_jpg = step1 / "s1_9_warp_lattice.jpg"
        if not lattice_jpg.exists():
            lattice_jpg = step1 / "grid_on_warp.jpg"
        run_cmd(
            [
                str(PY),
                str(CV / "step2_walls.py"),
                "--warp",
                str(step1 / "warp.jpg"),
                "--handoff-step1",
                str(step1 / "grid_handoff_warp.json"),
                "--step1-lattice",
                str(lattice_jpg),
                "--thr",
                str(cfg["thr"]),
                "--doors",
                str(doors_path),
                "--out-dir",
                str(step2),
            ],
            times,
            "step2_walls",
        )
        walls = json.loads((step2 / "walls_handoff.json").read_text())
        # Wipe stale report Step-2 figures, then copy fresh chronological set.
        for stale in assets.glob("s2_*.jpg"):
            stale.unlink()
        for name in (
            "s2_1_base.jpg",
            "s2_2_ink_refine.jpg",
            "s2_3_widths.jpg",
            "s2_5_thr_sweep.jpg",
            "s2_4_walls.jpg",
        ):
            if (step2 / name).exists():
                shutil.copy2(step2 / name, assets / name)
        # Legacy aliases for harbor packs / older links
        if (step2 / "s2_1_base.jpg").exists():
            shutil.copy2(step2 / "s2_1_base.jpg", assets / "step2_base.jpg")
        if (step2 / "s2_4_walls.jpg").exists():
            shutil.copy2(step2 / "s2_4_walls.jpg", assets / "step2_walls.jpg")
        else:
            overlay_walls(step1 / "warp.jpg", walls, assets / "step2_walls.jpg", doors)

        if harbor_agents:
            hand_doors = run_harbor_agent(work, "2.6", case_id, times, "step2_harbor_doors")
            doors = load_doors(hand_doors)
            doors_path.write_text(json.dumps({"doors": doors}, indent=2))
            notes.append(f"Harbor Step 2.6 locked {len(doors)} doors.")
            overlay_walls(step1 / "warp.jpg", walls, assets / "s2_6_doors.jpg", doors)
            overlay_walls(step1 / "warp.jpg", walls, assets / "step2_walls.jpg", doors)

        run_cmd(
            [
                str(PY),
                str(CV / "step2_rooms.py"),
                "--walls",
                str(step2 / "walls_handoff.json"),
                "--doors",
                str(doors_path),
                "--out",
                str(step2 / "rooms.json"),
            ],
            times,
            "step2_rooms",
        )
        rooms_raw = json.loads((step2 / "rooms.json").read_text())
        rooms = rooms_raw.get("rooms") if isinstance(rooms_raw, dict) else rooms_raw
        overlay_rooms(step1 / "warp.jpg", walls, rooms, assets / "step2_rooms.jpg")
        steps_ok[2] = True
    except Exception as e:
        steps_ok[2] = False
        errors.append(f"step2: {e}")
        traceback.print_exc()

    # --- Step 3 ---
    step3 = work / "step3_cells"
    n_objects = 0
    try:
        if not steps_ok[1]:
            raise RuntimeError("step1 failed")
        page = work / "START" / "START_page.jpg"
        if not page.exists():
            page = work / "START" / "START_map.jpg"
        walls_hand = step2 / "walls_handoff.json"
        step1_hand = step1 / "grid_handoff_warp.json"
        cmd3 = [
            str(PY),
            str(CV / "step3_page.py"),
            "--page",
            str(page),
            "--out-dir",
            str(step3),
            "--step1-handoff",
            str(step1_hand),
            "--warp-size",
            "840",
        ]
        if walls_hand.exists():
            cmd3.extend(["--walls-handoff", str(walls_hand)])
        run_cmd(cmd3, times, "step3_page")
        run_cmd(
            [
                str(PY),
                str(CV / "step3_page.py"),
                "--out-dir",
                str(step3),
                "--crops-only",
            ],
            times,
            "step3_crops",
        )
        for name in (
            "s3_1_page.jpg",
            "s3_2_paper.jpg",
            "s3_3_map_borders.jpg",
            "s3_4_crop.jpg",
            "s3_5_corners.jpg",
            "s3_6_lattice.jpg",
            "s3_7_src_mesh.jpg",
            "s3_8_warp.jpg",
            "s3_9_warp_lattice.jpg",
            "s3_10_padded_mosaic.jpg",
            "padded_mosaic.jpg",
            "batch_rows_0_2.jpg",
            "batch_rows_3_5.jpg",
            "batch_rows_6_8.jpg",
            "batch_rows_9_9.jpg",
            "batch_rows_9_11.jpg",
            # legacy aliases
            "cmap_square.jpg",
            "cmap_lattice.jpg",
        ):
            if (step3 / name).exists():
                dest = name if name.startswith("s3_") else f"step3_{name}"
                shutil.copy2(step3 / name, assets / dest)

        if harbor_agents and max_step >= 4:
            obj_hand = run_harbor_agent(work, "3.4", case_id, times, "step3_harbor_inventory")
            obj = json.loads(obj_hand.read_text())
            n_objects = int(obj.get("counts", {}).get("objects") or len(obj.get("objects") or []))
            notes.append(f"Harbor Step 3.4 locked {n_objects} objects.")
            shutil.copy2(obj_hand, assets / "step3_objects_handoff.json")
        elif not from_scratch and max_step > 3:
            obj_path = cfg.get("agent_objects")
            if obj_path and Path(obj_path).exists():
                obj = json.loads(Path(obj_path).read_text())
                n_objects = obj.get("n_objects") or len(obj.get("objects") or [])
                notes.append(
                    f"Prior agent inventory available ({n_objects} objects) — not re-run; CV crops only."
                )
                (step3 / "agent_objects_ref.json").write_text(
                    json.dumps({"source": str(obj_path), "n_objects": n_objects}, indent=2)
                )
        else:
            notes.append("Step 3 CV only (page mesh → warp → padded crops); inventory not run.")
        if (step3 / "crops_handoff.json").exists():
            crops = json.loads((step3 / "crops_handoff.json").read_text())
            notes.append(
                f"Step3 crops {crops.get('rows')}×{crops.get('cols')} "
                f"pad={crops.get('pad_frac')} n={crops.get('n') or crops.get('rows')}"
            )
        steps_ok[3] = True
    except Exception as e:
        steps_ok[3] = False
        errors.append(f"step3: {e}")
        err_txt = traceback.format_exc()
        (report / "step3_error.txt").write_text(err_txt)
        notes.append("Step 3 CV failed — see step3_error.txt.")
        traceback.print_exc()

    # --- Step 4 ---
    step4 = work / "step4_people"
    step4.mkdir(exist_ok=True)
    portrait_info: dict = {}
    if max_step < 4:
        notes.append("Skipped Step 4 (max_step < 4).")
        steps_ok[4] = None
    else:
        try:
            people = cfg["start"].get("people_full") or cfg["start"]["people"]
            run_cmd(
                [
                    str(PY),
                    str(CV / "detect_people_pois.py"),
                    str(people),
                    "--names",
                    ",".join(cfg["names"]),
                    "--out",
                    str(step4 / "portraits"),
                    "--publish",
                    str(step4 / "public_people"),
                    "--cols",
                    str(cfg["portrait_cols"]),
                    "--side-main",
                    "270",
                    "--side-right",
                    "210",
                ],
                times,
                "step4_portraits",
            )
            poi = json.loads((step4 / "portraits" / "poi.json").read_text())
            shutil.copy2(people, assets / "step4_people_page.jpg")
            ports = sorted((step4 / "portraits").glob("*.jpg"))
            ports = [p for p in ports if p.name != "overlay.jpg"]
            tiles = []
            for p in ports[:24]:
                im = cv2.imread(str(p))
                if im is None:
                    continue
                tiles.append(cv2.resize(im, (120, 120)))
            if tiles:
                cols = min(6, len(tiles))
                rows = (len(tiles) + cols - 1) // cols
                while len(tiles) < rows * cols:
                    tiles.append(np.full((120, 120, 3), 240, np.uint8))
                sheet = np.vstack(
                    [np.hstack(tiles[i * cols : (i + 1) * cols]) for i in range(rows)]
                )
                cv2.imwrite(str(assets / "step4_portraits.jpg"), sheet)
            if (step4 / "portraits" / "overlay.jpg").exists():
                shutil.copy2(step4 / "portraits" / "overlay.jpg", assets / "step4_poi_overlay.jpg")
            portrait_info = {
                "matched": poi.get("matched"),
                "missing": poi.get("missing"),
            }
            clues_src = cfg.get("agent_clues")
            if not clues_src or not Path(clues_src).is_file():
                raise FileNotFoundError(f"Missing clue handoff for case {case_id}: {clues_src}")
            shutil.copy2(clues_src, step4 / "clues_handoff.json")
            notes.append("Agent clues re-applied from prior lock.")
            steps_ok[4] = True
        except Exception as e:
            steps_ok[4] = False
            errors.append(f"step4: {e}")
            traceback.print_exc()

    # --- Step 5 (28 only) ---
    step5_info = {}
    if case_id == 28 and max_step >= 5:
        try:
            run_cmd(
                [
                    str(PY),
                    str(ROOT / "solve" / "step5_solve.py"),
                    "--fixtures",
                    str(GOLD28),
                    "--out",
                    str(work / "step5_solve"),
                    "--limit",
                    "200000",
                ],
                times,
                "step5_solve",
            )
            step5_info = json.loads((work / "step5_solve" / "summary.json").read_text())
            steps_ok[5] = bool(step5_info.get("answer_hash_matches_registered_key"))
        except Exception as e:
            steps_ok[5] = False
            errors.append(f"step5: {e}")
            traceback.print_exc()
    elif case_id == 28:
        notes.append("Skipped Step 5 (max_step < 5).")
        steps_ok[5] = None

    times["total"] = round(time.perf_counter() - t_all, 3)

    # --- HTML pages ---
    nav = nav_for(case_id, steps_ok)
    miss = (portrait_info or {}).get("missing") or []
    required = [i for i in (1, 2, 3, 4, 5) if i <= max_step and not (i == 5 and case_id != 28)]
    if not steps_ok.get(1):
        status_line = "FAIL — Step 1"
    elif any(steps_ok.get(i) is False for i in required):
        bad = [i for i in required if steps_ok.get(i) is False]
        status_line = f"FAIL — Step {bad[0]}"
    elif miss and max_step >= 4:
        status_line = f"PARTIAL — missing portraits: {', '.join(miss)}"
    else:
        status_line = f"PASS — Steps 1–{max_step}"

    timing_rows = "".join(
        f"<tr><td>{escape(k)}</td><td>{v:.3f}s</td></tr>" for k, v in times.items()
    )
    note_html = "".join(f"<li>{escape(n)}</li>" for n in notes)
    err_html = "".join(f"<li><code>{escape(e)}</code></li>" for e in errors)

    index_body = f"""
<div class="{'verdict' if status_line=='PASS' else 'verdict fail'}"><b>{escape(status_line)}</b> — clean run via murdoku-async-pipeline/v1</div>
<p><a href="./PIPELINE.md">PIPELINE.md</a> · timings below · work tree <code>{escape(str(work))}</code></p>
<ul>
<li><a href="./step1_size.html">Step 1 — Grid / warp</a> <span class="{'ok' if steps_ok[1] else 'bad'}">{'LOCKED' if steps_ok[1] else 'FAILED'}</span></li>
<li><a href="./step2_rooms.html">Step 2 — Borders / doors / rooms</a> <span class="{'ok' if steps_ok[2] else 'bad'}">{'LOCKED' if steps_ok[2] else 'FAILED'}</span></li>
<li><a href="./step3_cells.html">Step 3 — Objects (CV crops)</a> <span class="{'ok' if steps_ok[3] else 'bad'}">{'CV OK' if steps_ok[3] else 'FAILED'}</span></li>
<li><a href="./step4_clues.html">Step 4 — People / portraits</a> <span class="{'ok' if steps_ok[4] else 'bad'}">{'OK' if steps_ok[4] else 'FAILED'}</span></li>
{"<li><a href='./step5_solve.html'>Step 5 — Solve</a> <span class='" + ('ok' if steps_ok[5] else 'bad') + "'>" + ('LOCKED' if steps_ok[5] else 'FAILED') + "</span></li>" if case_id==28 else ""}
</ul>
<div class="note"><b>Notes</b><ul>{note_html or '<li>none</li>'}</ul></div>
{"<div class='verdict fail'><b>Errors</b><ul>" + err_html + "</ul></div>" if errors else ""}
<table><thead><tr><th>Step</th><th>Time</th></tr></thead><tbody>{timing_rows}</tbody></table>
"""
    write_html(report / "index.html", f"Case {case_id} — {cfg['name']}", nav, index_body)

    # step1 — chronological Fig 1.1–1.8 with locked what/how/I/O cards
    s1_parts = [
        f"<div class=\"{'verdict' if steps_ok[1] else 'verdict fail'}\"><b>"
        f"{'LOCKED' if steps_ok[1] else 'FAILED'}</b> — {cfg['rows']}×{cfg['cols']} "
        f"Step 1 contract (PIPELINE.md). {times.get('step1_warp', 0):.3f}s</div>"
        "<div class='note'>Figures are chronological. Each card is one substep. "
        "Composite debug overlays are not part of the happy path — see "
        "<a href='./PIPELINE.md'>PIPELINE.md</a>.</div>"
    ]
    for spec in STEP1_SUBSTEPS:
        asset_name = spec["asset"]
        asset_path = assets / asset_name
        rel = f"assets/{asset_name}" if asset_path.exists() else None
        s1_parts.append(
            substep_card(
                sid=spec["id"],
                title=spec["title"],
                what=spec["what"],
                how=spec["how"],
                inp=spec["inp"],
                out=spec["out"],
                asset_rel=rel,
            )
        )
    write_html(report / "step1_size.html", "Step 1 — Grid / warp", nav, "".join(s1_parts))

    # step2 — chronological cards (not auto-LOCKED; build with review)
    s2_parts = [
        f"<div class='warn'><b>IN PROGRESS</b> — thr={cfg['thr']}; "
        f"doors={'agent ' + str(len(doors)) if doors else 'none yet'}; "
        f"rooms={len(rooms)}; walls {times.get('step2_walls', 0):.3f}s + "
        f"rooms {times.get('step2_rooms', 0):.3f}s. Not locked — review figures.</div>"
    ]
    for spec in STEP2_SUBSTEPS:
        ap = assets / spec["asset"]
        rel = f"assets/{spec['asset']}" if ap.exists() else None
        s2_parts.append(
            substep_card(
                sid=spec["id"],
                title=spec["title"],
                what=spec["what"],
                how=spec["how"],
                inp=spec["inp"],
                out=spec["out"],
                asset_rel=rel,
            )
        )
    write_html(
        report / "step2_rooms.html",
        "Step 2 — Borders / doors / rooms",
        nav,
        "".join(s2_parts),
    )

    # step3 — chronological cards (rebuild in progress; not auto-LOCKED)
    s3_parts = [
        f"<div class='warn'><b>IN PROGRESS</b> — chronological rebuild from full page "
        f"(like Step 1). n hint={cfg['n_cmap']}; objects={n_objects}. "
        f"Old square-first path retired from this report.</div>"
    ]
    for spec in STEP3_SUBSTEPS:
        ap = assets / spec["asset"]
        rel = f"assets/{spec['asset']}" if ap.exists() else None
        s3_parts.append(
            substep_card(
                sid=spec["id"],
                title=spec["title"],
                what=spec["what"],
                how=spec["how"],
                inp=spec["inp"],
                out=spec["out"],
                asset_rel=rel,
            )
        )
    write_html(
        report / "step3_cells.html",
        "Step 3 — Cell inventory / objects",
        nav,
        "".join(s3_parts),
    )

    # step4
    miss = portrait_info.get("missing") or []
    matched = portrait_info.get("matched") or []
    s4 = (
        f"<div class=\"{'verdict' if steps_ok[4] and not miss else 'verdict fail' if not steps_ok[4] else 'warn'}\"><b>"
        f"{'OK' if steps_ok[4] else 'FAILED'}</b> — matched {len(matched)}/{len(cfg['names'])}"
        f"{'; missing ' + ', '.join(miss) if miss else ''}; "
        f"{times.get('step4_portraits', 0):.3f}s</div>"
        + (fig("assets/step4_people_page.jpg", "<b>Fig. 4.1</b> — People page") if (assets / "step4_people_page.jpg").exists() else "")
        + (fig("assets/step4_poi_overlay.jpg", "<b>Fig. 4.3</b> — Name-anchored POI overlay") if (assets / "step4_poi_overlay.jpg").exists() else "")
        + (fig("assets/step4_portraits.jpg", "<b>Fig. 4.4</b> — Portrait crops") if (assets / "step4_portraits.jpg").exists() else "")
    )
    write_html(report / "step4_clues.html", "Step 4 — People / clues", nav, s4)

    if case_id == 28:
        s5 = (
            f"<div class=\"{'verdict' if steps_ok[5] else 'verdict fail'}\"><b>"
            f"{'LOCKED' if steps_ok[5] else 'FAILED'}</b> — "
            f"unique_placements={step5_info.get('unique_placements')} · "
            f"unique_crime={step5_info.get('unique_crime')} · "
            f"hash_match={step5_info.get('answer_hash_matches_registered_key')} · "
            f"{times.get('step5_solve', step5_info.get('timing_sec', 0)):.3f}s</div>"
            f"<pre>{escape(json.dumps(step5_info, indent=2))}</pre>"
        )
        write_html(report / "step5_solve.html", "Step 5 — Solve", nav, s5)

    manifest = {
        "protocol": "murdoku-async-pipeline/v1",
        "case": case_id,
        "title": cfg["name"],
        "status": status_line,
        "timing_sec": times,
        "steps_ok": {str(k): v for k, v in steps_ok.items()},
        "errors": errors,
        "notes": notes,
        "portraits": portrait_info,
        "step5": step5_info,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (report / "pipeline_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (work / "run_status.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"case {case_id}: {status_line} total={times['total']}s → {report}", flush=True)
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cases", default="28,29", help="Comma-separated case numbers. All cases need local fixture packs.")
    ap.add_argument(
        "--work",
        type=Path,
        default=ROOT
        / "runs"
        / f"clean_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
    )
    ap.add_argument(
        "--harbor-agents",
        action="store_true",
        help="Run Steps 2.6 / 3.4 via Harbor (Codex) instead of replaying prior locks",
    )
    ap.add_argument(
        "--max-step",
        type=int,
        default=5,
        choices=[1, 2, 3, 4, 5],
        help="Stop after this pipeline step (1–5). Use 3 for CV board bench.",
    )
    ap.add_argument(
        "--from-scratch",
        action="store_true",
        help="Do not re-apply prior door/inventory locks; CV-only through max-step",
    )
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    case_ids = [int(x) for x in args.cases.split(",") if x.strip()]
    reports = []
    for cid in case_ids:
        print(f"\n===== CLEAN CASE {cid} (max_step={args.max_step}) =====", flush=True)
        reports.append(
            run_case(
                cid,
                args.work,
                harbor_agents=args.harbor_agents,
                max_step=args.max_step,
                from_scratch=args.from_scratch or args.max_step <= 3,
            )
        )

    hub = args.work / "index.html"
    cards = []
    for r in reports:
        ok = str(r.get("status", "")).startswith("PASS")
        cls = "ok" if ok else "bad"
        cards.append(
            f"<a class='card' href='case{r['case']}/report/'>"
            f"<strong>Case {r['case']} — {escape(r['title'])}</strong> "
            f"<span class='{cls}'>{escape(r['status'])}</span>"
            f"<div style='color:#666;font-size:13px;margin-top:6px'>"
            f"total {r['timing_sec'].get('total', 0):.1f}s · "
            f"steps {r['steps_ok']}</div></a>"
        )
    if args.harbor_agents:
        mode = "Harbor agents + CV"
    elif args.from_scratch or args.max_step <= 3:
        mode = f"CV from-scratch through Step {args.max_step}"
    else:
        mode = "CV (+ prior locks)"
    label = ",".join(str(c) for c in case_ids)
    write_html(
        hub,
        f"Clean pipeline runs — {label}",
        "",
        f"<p>Fresh START→handoffs with step-through reports "
        f"(async-pipeline/v1 · {escape(mode)}).</p>"
        + "".join(cards),
    )
    (args.work / "all_runs.json").write_text(json.dumps({"reports": reports}, indent=2) + "\n")
    print("\nHUB", hub)

    # Heuristic auto-grade (obvious 1.1 / 1.2 / 1.5 issues) — overwrites hub
    # with grade cards; original completion hub saved as index.pipeline.html.
    try:
        from grade_bench import grade_run

        grade_run(args.work)
        print("GRADE", args.work / "grade.json")
    except Exception as e:
        print(f"grade_bench skipped: {e}")


if __name__ == "__main__":
    main()
