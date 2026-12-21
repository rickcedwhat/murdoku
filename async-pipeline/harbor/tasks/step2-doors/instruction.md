# Murdoku Step 2.6 — Door placement (agent)

You are locking **doors[]** for one Murdoku case from CV Step 2 wall outputs.

## Inputs (under `/app/input/`)

- `warp.jpg` — Step 1 shaded warp
- `walls_handoff.json` — thick wall masks `Hb`/`Vb`, lattice `hs`/`vs`, thr
- `step2_walls.jpg` — wall overlay if present
- `START_diag.jpg` / `START_map.jpg` — book context
- `PIPELINE_STEP2.md` — rules excerpt
- `case_meta.json` — `{ "case", "rows", "cols", "title" }`

## Task

1. Place doors only on **thick walls** already locked in `Hb`/`Vb`.
2. Door model: on a wall edge, ends ≈ wall thickness (~10% each), middle ~80% much thicker (pill). Doors never invent walls; missing wall under a door is sealed when the door is placed.
3. Kind `H` = horizontal wall between rows; kind `V` = vertical wall between columns. Use 0-based `r`,`c` as in the walls handoff convention.
4. Prefer the schematic/map door pills; ignore scenery.

## Output

Write `/app/submission/doors_handoff.json`:

```json
{
  "status": "LOCKED",
  "pipeline": "murdoku-async-pipeline/v1",
  "step": "2.6",
  "case": <int>,
  "locked_by": { "doors": "agent" },
  "doors": [
    { "id": 1, "kind": "V", "r": 1, "c": 3 }
  ]
}
```

Also `/app/submission/NOTES.md` with door count and any ambiguous edges.

Work only from `/app/input/` images + walls JSON. Do not copy a prior golden.
