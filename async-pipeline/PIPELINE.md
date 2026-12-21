# Murdoku photo digitize — async pipeline (canonical)

Protocol for every new case. **Deterministic structure & artifacts**; CV and vision-agent *contents* may vary by case.

Human review is optional QA, **not** a pipeline step. Gates are: CV outputs → (agent only where specified) → handoff JSON → report HTML.

## Live camera entry point

Install NumPy and OpenCV in your Python environment and run `python3 -B async-pipeline/tools/authoring_server.py` from the repository root. The API listens on the loopback interface at port 5181. Run `python3 -B async-pipeline/tools/test_board_geometry.py` to exercise capture and review without starting an agent. Extra photo checks for cases 26–28 run only when you supply the local page images and corresponding puzzles.


For new cases the Authoring Desk uses `cv/board_geometry.py`. The batch report procedure below remains available for saved cases. The local `POST /scan` endpoint evaluates a single full-page frame in memory. The map and schematic must independently resolve to the same grid dimensions. The schematic provides the walls, with the map supplying evidence for ambiguous lines. The browser compares corners, dimensions and walls across three frames and keeps the best frame with its own fitted preview.

The same camera stream stays open for the people page. Local `POST /scan/people` uses `cv/people_capture.py` to reject a visible grid and look for stacked lines of legible text across the page. `POST /scan/clues` uses a lighter text check for optional clue sheets. Neither route writes frames to disk. The browser compares coarse text masks over four frames and retains the sharpest stable JPEG. The text axis and the board rotation determine which way to turn the image. A manual capture and a clockwise rotation control cover uncommon layouts and changes in camera orientation. This check does not count portraits or verify every clue.

On **Create case**, the server rechecks the selected JPEG and writes the rectified diagram, map, labels and geometry into the run. Clean partitions go directly to identification with the standard room and wall files. Ambiguous ones go to the room agent with the orange edges marked on the proposal. Wall markers are hints for the agent to check. Camera runs skip the manual crop and threshold sweep. Preview frames never enter the agent queue.

## Global rules

1. **Ignore prior case JSON as GT** until this run’s handoff is locked.
2. **Step N may only read locked handoffs from steps &lt; N** (plus START_* book photos).
3. After Step 1 locks the warp, **all diagram work uses that warp** (never the raw skewed crop).
4. Each step writes: `stepK_*/handoff.json` + report `stepK_*.html` + `assets/sK_*` figures in **fixed order**.
5. Report figures are numbered **Fig. K.1, K.2, …** matching substeps. No out-of-order “locked result first.”
6. Debug playgrounds (sliders) are optional tools under `/debug/`; they are **not** pipeline steps and must not appear in the happy-path nav.
7. Agent steps must write their lock into handoff JSON (`locked_by: "agent"`, `method`, edge lists). No “human verified” required field.

## START inputs (book photos)

| File | Role |
|------|------|
| `START_page.jpg` (preferred) / raw book page | **True Step-1 input** — full photographed page (may contain map + schematic + chrome) |
| `START_diag.jpg` | Optional legacy alias: pre-cropped schematic only. Prefer deriving this as the **output of 1.3**, not as Fig 1.1 |
| `START_map.jpg` / `START_cmap.jpg` | Color map names + art |
| `START_legend.jpg` | Object kinds |
| `START_people.jpg` / `START_caseclues.jpg` | POIs / clues |

## Step 1 — Grid & warp → `step1_warp/grid_handoff_warp.json`

Figures are **strictly chronological**: each Fig. 1.N is the *output of substep 1.N*, never a flash-forward of a later lock. Do not invent case-specific alternate Step-1 methods — change the contract here first, then the code.

Script: `async-pipeline/cv/step1_warp.py` (1.2+). Substep **1.3** may be CV, agent, or both.

| # | Substep | What | How (fixed) | Input | Output artifact / Fig |
|---|---------|------|-------------|-------|------------------------|
| 1.1 | START page | Full photographed book page (not a pre-cropped board) | Provided by case prep — not computed | case START pack | `s1_1_start.jpg` / `START_page.jpg` · Fig. 1.1 |
| 1.2 | Paper | Find the **book page** (sheet of paper) in the photo | Same as Step 3.2: GrabCut with photo-border = non-page, center = page. Background-agnostic. | 1.1 | `s1_2_paper.jpg` · Fig. 1.2 |
| 1.2b | Shadow | If needed, soften a harsh left gutter shadow without replacing the rest of the page | Gate on left-vs-mid paper darkness. When a generated deshadow is available, register it onto 1.1 and stitch only the lighting-changed left band back into the original. Otherwise pass 1.1 through. | 1.1 + 1.2 | `s1_2b_shadow.jpg` · Fig. 1.2b |
| 1.3 | Schematic parchment | Tight ROI around the schematic **ink board** inside 1.2 paper (excludes cmap / page chrome; parchment edge is only a ceiling) | CV: locate diagram dark-border core (bottom-left bands; optional agent `schematic_xywh` lock), ring-expand a parchment mask (1.2-style grow), then take **core + thin pad clamped to that mask** — stop at dark borders first, parchment edge at most. | 1.2b + 1.2 | `s1_3_coarse_roi.jpg` (orange box on page) · Fig. 1.3 |
| 1.4 | Outer border seeds | Locate the four **outer ink** borders (not crop-edge / drop-shadow) | Ruled-line score + snap on H/V morph inside the 1.3 parchment → seed positions `outer_hl`/`outer_vl` (page coords). Fig may show an axis-aligned seed box; the **curved** border used by the mesh is refined in 1.8. | 1.2b + 1.3 | `s1_4_ruled_outers.jpg` · Fig. 1.4 |
| 1.5 | Schematic crop | Extract the board with fixed breathing pads from the locked outers | `_crop_xywh_from_outers` (+ optional top-only label trim) | 1.1 + 1.4 | `crop.jpg` / `s1_5_crop.jpg` · Fig. 1.5 |
| 1.6 | Grid size | Decide `rows` × `cols` (cell counts) | CV: morph H/V projections between locked outers → interior peaks → median **period** → `cells ≈ round(span/period)`. Fig shows that evidence (peaks, period brackets, projection strips, formula) — not the even seed lattice. Case config is locate **hint** only. Agent confirms only if two sizes tie. | 1.5 + 1.4 | `s1_6_grid_size.jpg` + `rows`/`cols` in handoff · Fig. 1.6 |
| 1.7 | Seed lattice | `(rows+1)` H and `(cols+1)` V seed lines between locked outers | In-crop peak redetect → force outers to 1.4 → if spacing CV&gt;0.12 rebuild **even ladder** between outers (H may soft-resnap interiors; V stays even) | 1.5 + 1.6 | `s1_7_seed_lattice.jpg` · Fig. 1.7 |
| 1.8 | Source mesh | Intersection mesh that follows paper curl — **including the diagram border** | Trace thick outer border as single-quadratic bows; Coons/poly interiors; neighbor spacing regularize; **edge sandwich** (midpoint darker than both faces a few px aside); force every H/V curve to one quadratic. Vertices = H∩V. | 1.5 + 1.7 | `curved_lattice.jpg` / `s1_8_curved_mesh.jpg` + `curve_mesh.npy` · Fig. 1.8 |
| 1.9 | Warp | Rectify board to a square pixel lattice | `remap_mesh_to_lattice` (bilinear) source mesh → even dest grid; optional Case-26-only second straighten (narrow resid gate — off by default for other cases) | 1.5 + 1.8 | `warp.jpg` / `s1_9_warp.jpg` · Fig. 1.9 |
| 1.10 | Dest lattice | Even indexed H/V lines on the warp (handoff geometry) | `h_lines_warped` / `v_lines_warped` from remap (overlay only — no second remap) | 1.9 | `s1_10_warp_lattice.jpg` · Fig. 1.10 |

**Lock when:** `rows`, `cols` (from **1.6**), `crop_window_xywh`, `outer_hl`/`outer_vl`, `h_lines_warped`, `v_lines_warped`, `warp.jpg`, and `quality_ok` are stable in `grid_handoff_warp.json`.

**Hard rules for Step 1**
1. Same substeps and same *how* for every case. `rows`/`cols` are **measured in 1.6**, not assumed from case JSON. Tunables that may still vary: `warp_size`, wall thr (Step 2), optional size *hint* for locate.
2. Outer **ink** is the border truth (1.4 seeds; 1.8 traces the curve). Later substeps may not replace it with crop-edge or shadow peaks. The happy-path mesh border is curved (single bow), not a flat rectangle.
3. Fig order matches the table. Composite “debug all boxes” images belong under `/debug/`, not in the happy-path report.
4. **Paper first:** coarse schematic locate (1.3) runs inside the 1.2 paper bbox — same discipline as Step 3.2→3.3.

## Step 2 — Borders, doors, rooms → `step2_border/handoff.json`

Figures are **strictly chronological** (same discipline as Step 1). **LOCKED** (Case 29 path: 1.10 → ink-refine → widths → thr sweep → walls → doors → rooms).

**Default working base:** **shaded** Step-1 warp (Case 28: deshade hurt thick/thin separation). Alternatives: **clamped deshade** (median floor) or **flat-all-shade** (every cell floor forced to the darker shade level). Authoring thr defaults to **allshade** + ~48px parchment **outside** the ruled grid (lattice stays unpadded). `step2_walls.py --working-base shaded|deshade|allshade|auto --outer-pad N`. After thr, authoring pauses for an **agent room-boundary lock** (`rooms_lock.json` polyominoes → Hb/Vb). Ground truth: **color map** (names + floor colors) + **labeled diagram** (thick ink). Thr tiles / CV flood are hints only — never preferred automatically; agent compares and decides. Thick masks get a **1-cell gap close** (extend already-thick runs across outer stubs / single holes) and thr overlays draw thick edges extra-fat so broken thick walls stay obvious.

Scripts: `async-pipeline/cv/step2_walls.py` (2.1–2.5), Harbor/agent `step2-doors` (2.6), `async-pipeline/cv/step2_rooms.py` (2.7–2.8).

| # | Substep | What | How (fixed) | Input | Output artifact / Fig |
|---|---------|------|-------------|-------|------------------------|
| 2.1 | Working base | Step-1 dest lattice on the shaded warp — Step 2 starts here | Pass through / copy Fig **1.10** (`s1_10_warp_lattice.jpg` = warp + `h_lines_warped`/`v_lines_warped`). No new lattice discovery. | Step 1.10 | `s2_1_base.jpg` · Fig. 2.1 |
| 2.2 | Ink-refine lines | Same lattice, snapped to darkest ink for width sampling | Darkest-ink polyfit per H/V line (measurement refine only — not a second grid find) | 2.1 + Step 1 handoff | `s2_2_ink_refine.jpg` · Fig. 2.2 |
| 2.3 | Stroke widths | Median dark-ink width on each unit edge | Sample along **refined** lines → `Hw` / `Vw` | 2.1 + 2.2 | `s2_3_widths.jpg` + `Hw.npy`/`Vw.npy` · Fig. 2.3 |
| 2.5 | Thr confirm | Pick thr from a short sweep | Always emit sweep (e.g. 5.1/5.5/6.0/7.0). Clean band → CV can auto-pick; ambiguous → **agent** picks. Chosen thr feeds 2.4. | 2.3 | `s2_5_thr_sweep.jpg` · Fig. 2.5 |
| 2.4 | Thick vs thin | Binary wall masks at chosen thr | `Hb = Hw ≥ thr`, `Vb = Vw ≥ thr`; force outer frame thick | 2.3 + 2.5 | `s2_4_walls.jpg` + `walls_handoff.json` · Fig. 2.4 |
| 2.6 | Doors | Place door pills on thick walls | **Agent** only. Ends ≈ wall thickness (~10% each), middle ~80% thicker (pill). Never invent walls; seal missing wall under a door | 2.4 | `s2_6_doors.jpg` + `doors_handoff.json` · Fig. 2.6 |
| 2.7 | Rooms | Room polyominoes | Seal doors into walls → union-find / flood-fill open cells | 2.4 + 2.6 | `s2_7_rooms.jpg` + `rooms.json` · Fig. 2.7 |
| 2.8 | Board summary | Locked Step-2 handoff view | Composite walls + doors + room colors | 2.7 | `s2_8_summary.jpg` + `handoff.json` · Fig. 2.8 |

**Actors (AI only where listed)**
- **2.1–2.4, 2.7–2.8:** CV only. No human gate.
- **2.5 Thr confirm:** **agent** picks thr from the sweep when the band is ambiguous (Case 29: option 4 → thr=7.0). If the histogram gap is obvious, CV may auto-pick and skip the agent.
- **2.6 Doors:** **agent** (Harbor `step2-doors`) — only other AI step; always agent.
- **Human:** optional QA only — not a pipeline gate.

**Lock when:** `Hb`, `Vb`, chosen `thr`, `doors[]`, `rooms[]` stable in handoff; figures 2.1–2.8 match this table.

## Step 3 — Cell inventory / objects → `step3_cells/handoff.json`

**Goal:** identify **what is in each cell** (occupyable + scenery). Color map is primary; schematic is occupyable cross-check.

Figures are **strictly chronological** (same discipline as Step 1). **3.5 corners locked** (Case 29); later substeps still in progress. Rebuild from the **full page**, then locate/crop the color-map board (do not jump straight to a square warp).

`rows`×`cols` come from **Step 1.5** (already locked) — Step 3 does not re-decide grid size, but may show the same count on the cmap lattice.

Script (in progress): `async-pipeline/cv/step3_cmap.py`. Agent inventory: Harbor `step3-inventory` (later).

| # | Substep | What | How (fixed) | Input | Output artifact / Fig |
|---|---------|------|-------------|-------|------------------------|
| 3.1 | START page | Full photographed book page | Same case pack as Step 1.1 (cmap + schematic + chrome) | case START pack | `s3_1_page.jpg` · Fig. 3.1 |
| 3.2 | Paper | Find the **book page** (sheet of paper) in the photo | GrabCut: photo border = non-page, center = page. Background-agnostic (table/wood/cloth/…). | 3.1 | `s3_2_paper.jpg` · Fig. 3.2 |
| 3.3 | Map borders | Outer rectangle of the **color-map art** inside the paper | On paper stock: blank margins = near page color; map = printed region. Shrink to the map (not the paper edge). | 3.1 + 3.2 | `s3_3_map_borders.jpg` · Fig. 3.3 |
| 3.4 | Cmap crop | Extract the color-map board | Crop page to 3.3 box (small pad OK) | 3.1 + 3.3 | `s3_4_crop.jpg` · Fig. 3.4 |
| 3.5 | 4 Corners | Thick-black map-frame corners TL/TR/BL/BR | **LOCKED.** CV-only: H∩V **innermost** edges of the thick frame L (content-side corner — not outermost tip, not stroke centerline). | 3.4 | `s3_5_corners.jpg` · Fig. 3.5 |
| 3.6 | Lattice on crop | `(rows+1)`×`(cols+1)` seed lattice on the cmap crop | **Size from Step 1** (do not re-count). Even ladder between **locked 3.5** corners → soft-snap interiors. Do **not** paste schematic pixel coords. | 3.4 + 3.5 + Step 1 `rows`/`cols` | `s3_6_lattice.jpg` · Fig. 3.6 |
| 3.7 | Source mesh | Quadratic H/V mesh on the cmap crop | Mesh knots = **H∩V**. **Shape** (distance-weighted): outers + room-name pills + neighbor lines. **Position**: empty-area gridline segments (search above/beside empties). Locked 3.5 innermost corners pin outer ends. | 3.4 + 3.5 + 3.6 + Step 2 `Hb` | `s3_7_src_mesh.jpg` · Fig. 3.7 |
| 3.8 | Cmap square warp | Rectify cmap to a square pixel lattice | Mesh/remap (`remap_with_pad`) → fixed even dest lattice | 3.4 + 3.7 | `s3_8_warp.jpg` · Fig. 3.8 |
| 3.9 | Dest lattice | Even H/V lines on the cmap warp | Overlay dest `hs`/`vs` from remap | 3.8 | `s3_9_warp_lattice.jpg` · Fig. 3.9 |
| 3.10 | Padded cell crops | Per-cell tiles (+ row batches) | Pad ~20%; gapped mosaic | 3.8 + 3.9 | `s3_10_padded_mosaic.jpg` · Fig. 3.10 |
| 3.11 | Agent inventory | What is in each cell | **Agent** on padded crops. Center-empty rule; multi-cell only when furniture truly spans | 3.10 | `s3_11_inventory.jpg` + `objects[]` · Fig. 3.11 |
| 3.12 | Overlay lock | Board summary + handoff | Paint objects on warp; write `handoff.json` | 3.11 | `s3_12_summary.jpg` + `handoff.json` · Fig. 3.12 |

**Actors**
- **3.1–3.10, 3.12:** CV (agent may lock **3.2** `cmap_xywh` when needed, same pattern as Step 1.2).
- **3.11:** agent only.
- **Human:** optional QA — not a pipeline gate.

**Center-empty rule:** a cell is empty if its **center** is clear, even if a neighbor object spills in (horses/cactus often spill up/east — still single-cell).

**Do not** paste schematic line coords onto the cmap. Lattice lives on the cmap image. Doors stay in Step 2.

**Case 28 reference (old numbering):** 42 objects — 12 horse · 7 chair · 8 shelf · 5 crate · 4 table · 4 cactus · 2 plant.

**Lock when (later):** `objects[]` covers non-empty cells; `status: LOCKED` in `step3_cells/handoff.json`; figures match this table.


## Step 4 — People / clues → `step4_people/handoff.json`

| # | Substep | Actor | Output figure |
|---|---------|-------|---------------|
| 4.1 | People page photo | CV | Fig. 4.1 |
| 4.2 | Case-clues banner / outlaw count | CV/agent | Fig. 4.2 |
| 4.3 | **Agent extract** names + per-person clues + case clues | Agent | table / handoff |
| 4.4 | Portrait crops via **name-anchored POI** | CV | Fig. 4.3 + Fig. 4.4 |

### 4.4 Portrait method (theme-agnostic)

Do **not** key off parchment color / torn edges. Older cases use wood planks, banners, shields, etc.

1. EasyOCR the people page (upscale if small).
2. Fuzzy-match expected suspect names to short single-token OCR hits (prefer tall glyphs = nameplates; reject clue-line embeddings like “west of Vinny”).
3. Place a square bust crop **above** each nameplate center. Rightmost column (page gutter / curve) uses a tighter side and a slight right bias.
4. Interpolate only truly missing nameplates into empty grid slots — never invent a third column on a 2-col page.

Script: `async-pipeline/cv/detect_people_pois.py`.

**Case 28 lock:** 12 suspects · victim Vinny · outlawCount 2 · case clue “both outlaws alone with a non-outlaw”. All 12 nameplates OCR-matched (no interp).

**Smoke:** Case 10 people page (wood + shield frames) — Alric/Benjamin/Dulcie/Eloise/Giselle/Hank matched without parchment assumptions.

**Lock when:** N suspects with clues, victim flag, outlawCount, caseClues[], portraits listed; `portraitMethod` recorded.

## Step 5 — Unique solve

### Authoring desk

After identification or a correction, the desk passes the converted puzzle to `solve/companion.py`. To repeat a check without changing the run, use `python3 -B async-pipeline/solve/companion.py authoring/runs/<id>/puzzle.json`.

The solver reads the board and every clue. It does not read player marks. It currently covers square boards with one person per row and column, room counts, directional offsets, same-room orthogonal adjacency, exclusive object clues, ordinal rows and columns, pirate areas and a subset of outlaw rules. On pirate boards, each deck counts as its own area for occupancy and adjacency. All open Water shares one area. The "at sea" filter includes both, and "on land" covers remaining areas. A clue about an outlaw in the speaker’s area requires a different person, as in the earlier Duel solver. Unknown clues, wall fixtures, directional beds, special markers and other unimplemented rules leave the puzzle playable without a key.

The run's `step5_summary.json` records one of `unique`, `multiple`, `impossible`, `unsupported` or `timeout`. An answer digest requires a unique combination of placements, outlaw identities and the Ghost Frigate position when applicable. The library API supplies this digest for an unchanged puzzle. Play compares these choices locally. Existing title-based checks keep their original format.

Run `python3 -B async-pipeline/tools/test_companion_solver.py` for solver and pipeline coverage.

### Original case 28 fixture

**Inputs:** locked step2 (rooms/doors) + step3 (objects/labels) + step4 (clues/victim/outlawCount).

**Script:** `async-pipeline/solve/step5_solve.py` (+ `west.py`, `solvelib.py`).

```bash
/tmp/c28/venv/bin/python3 async-pipeline/solve/step5_solve.py \
  --fixtures async-pipeline/fixtures/case28/golden \
  --out /tmp/c28/step5
# → summary.json (spoiler-free) + step5_handoff.json
```

**Clue semantics (sudoku-aware):**
- “one row north of X” → `row = X.row − 1` (**not** same column — n-rooks forbids it)
- “one column west of X” → `col = X.col − 1` (row may differ)
- “west of X” → strictly smaller column
- door-front → indoor cell on a Step-2 door edge; occupy horse/chair only

**Lock when:** prefer `unique_placements == 1` (full board). `unique_crime == 1` with `unique_placements > 1` means murderer/outlaws are determined but the board still fans out — usually soft Step 2–3 geometry vs the printed board.

**Case 28:** Step 5 board locked from player-verified solution (answer hash match). Solver still had 2 near-miss boards — see `fixtures/case28/golden/step5_handoff.json` + `step5_summary.json`.

## Checked-in CV modules (`async-pipeline/cv/`)

| Module | Step | Role |
|--------|------|------|
| `fit_grid_ladder.py` | 1 | Morph-cover peak ladder helper |
| `step1_warp.py` | 1 | Curved-lattice quadratic mesh → square warp |
| `step2_walls.py` | 2.1–2.5 | Shaded warp → stroke widths → thick walls (`thr`) |
| `step2_rooms.py` | 2.7 | Door seal + union-find rooms |
| `step3_cmap.py` | 3.1–3.3 | Cmap pad-mesh square + lattice + padded crops |
| `detect_people_pois.py` | 4.4 | EasyOCR name-anchor bust crops |

Agent steps (2.6 doors, 3.4 inventory, 4.3 clue extract) write into handoff JSON; they are not byte-deterministic CV. Golden Case 28 locks live in `fixtures/case28/golden/`.

## Fresh verify (timed)

```bash
# from repo root
/tmp/c28/venv/bin/python3 async-pipeline/tools/verify_case28.py
# → /tmp/c28_fresh/verify_report.json  (pass + timing_sec)
```

Runs Step1→2→3→4 CV from `fixtures/case28/START/` (agent doors/inventory/clues re-applied from golden) and compares to golden handoffs.

## Handoff schema (Step 2)

```json
{
  "status": "LOCKED",
  "case": 28,
  "working_base": "shaded_warp",
  "thr": 5.1,
  "rows": 12,
  "cols": 12,
  "hs": [],
  "vs": [],
  "Hb": [],
  "Vb": [],
  "doors": [{"id": 1, "kind": "V", "r": 1, "c": 3}],
  "rooms": [{"id": 0, "cells": ["0,0"], "size": 1}],
  "locked_by": {"walls": "agent|cv", "doors": "agent"},
  "method": "lines→width→thr; agent doors on thick"
}
```

## Report checklist (every case)

- [ ] `index.html` shows step statuses
- [ ] Each step HTML follows Fig. K.1… in substep order
- [ ] `PIPELINE.md` copied into case report root
- [ ] `pipeline_manifest.json` lists artifacts + status
- [ ] No human-verify pages in primary nav
