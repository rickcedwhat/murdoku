# Murdoku async digitize pipeline

Canonical process for photo → locked case handoffs. Spec: [`PIPELINE.md`](./PIPELINE.md).

## Layout

```
async-pipeline/
  PIPELINE.md                 # protocol (steps 1–5)
  pipeline_manifest.example.json
  cv/                         # deterministic CV modules
  solve/                      # Step 5 BT solver (west + solvelib)
  tools/verify_case28.py      # fresh re-run + compare vs golden
  fixtures/case28/            # optional, ignored by Git
    START/                    # book photos
    golden/                   # locked handoffs + warp + people_full
```

## Actors

| Step | Deterministic CV | Agent |
|------|------------------|-------|
| 1 Grid/warp | lattice + curved warp | size confirm if needed |
| 2 Walls | stroke-width thr on shaded warp | doors (2.6) |
| 3 Objects | cmap square + lattice + padded crops | cell inventory (3.4) |
| 4 People | name-anchored portrait crops (4.4) | clue extract (4.3) |
| 5 Solve | `solve/step5_solve.py` BT | clue semantics / uniqueness |

Step 4 of a clean replay needs both portrait inputs and the saved clue handoff. For case 29 restore `fixtures/case29/START/clues_handoff.json` alongside the photos. Use `--max-step 3` to check just the board.

## Case 28 golden

Supply private files locally under `fixtures/case28/golden/`:

- `step1_handoff.json` + `step1_warp.jpg`
- `step2_handoff.json` (walls thr 5.1, 6 doors, 9 rooms)
- `step3_handoff.json` (42 objects)
- `step4_handoff.json` (12 suspects, victim Vinny)
- `step5_summary.json` (spoiler-free uniqueness + timing)
- `people_full.jpg` (hi-res people page for 4.4)

## Verify (full CV from START, timed)

```bash
/tmp/c28/venv/bin/python3 async-pipeline/tools/verify_case28.py
# optional: --work /tmp/c28_fresh --skip-portraits
```

Expect: Step1 peaks within ~4px; walls/rooms exact; Step3 lattice exact; portraits 12/12; agent inventory/clues match golden when re-applied. Timing printed in `timing_sec`.
