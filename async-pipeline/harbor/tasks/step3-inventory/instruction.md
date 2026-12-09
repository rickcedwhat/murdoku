# Murdoku Step 3.4 — Cell inventory (agent)

You are locking **objects[]** for one Murdoku case from CV Step 3.1–3.3 outputs.

## Inputs (under `/app/input/`)

- `START_map.jpg` — color map page (context)
- `START_legend.jpg` — object legend if present (kinds)
- `cmap_square.jpg` — square-warped color map
- `cmap_lattice.jpg` — lattice overlay
- `padded_mosaic.jpg` — all padded cell crops
- `batch_rows_*.jpg` — row batches (use these to confirm multi-cell spans)
- `crops_handoff.json` — cell index metadata (`n`, `hs`, `vs`, per-cell files)
- `PIPELINE_STEP3.md` — rules excerpt
- `case_meta.json` — `{ "case", "rows", "cols", "title" }`

Optional: `cells/` directory with per-cell padded crops.

## Task

1. Identify **what is in each cell** (occupyable furniture/scenery + empty).
2. Follow the **center-empty rule**: a cell is empty if its **center** is clear, even if a neighbor object spills in (horses/cactus often spill up/east — still single-cell).
3. Multi-cell objects **only** when furniture truly spans (joined table footprints). Do not invent 1×2 horse spans.
4. Doors are **not** objects (Step 2). Room name labels are not objects.
5. Write submission JSON (schema below). Be exhaustive for non-empty cells.

## Output

Write `/app/submission/objects_handoff.json`:

```json
{
  "status": "LOCKED",
  "pipeline": "murdoku-async-pipeline/v1",
  "step": "3.4",
  "case": <int>,
  "rows": <int>,
  "cols": <int>,
  "locked_by": { "objects": "agent" },
  "method": "padded-crop inventory; center-empty; multi-cell only when furniture spans",
  "objects": [
    {
      "kind": "horse|chair|shelf|crate|table|cactus|plant|...",
      "cell": "r,c",
      "occupyable": true,
      "confidence": "high|medium|low",
      "note": "optional"
    }
  ],
  "counts": { "objects": 0 }
}
```

Also write `/app/submission/NOTES.md` with count summary and any ambiguous cells.

Do **not** invent golden answers. Work only from the images in `/app/input/`.
