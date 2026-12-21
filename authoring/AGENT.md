# Authoring desk agent jobs

The local desk writes each digitize or correction job under `authoring/runs/<id>/`.

## Wall cutoff (`stage: thr`)

When `status.json` has `"status": "needs_agent"` and `"stage": "thr"`:

1. Read `agent_prompt.md`.
2. Look at `thr_option_*.jpg`, `thr_sweep.jpg`, `diagram_allshade.jpg`, `diagram_walls.jpg`, and `diagram_labeled.jpg`.
3. Write `thr_choice.json` in that folder:

```json
{ "thr": 5.5 }
```

Allowed values are `5.1`, `5.5`, `6.0`, and `7.0`. Pick the cutoff whose thick walls best match the printed diagram.

## Room boundaries (`stage: rooms`)

When `status.json` has `"status": "needs_agent"` and `"stage": "rooms"`:

1. Read `agent_prompt.md`.
2. Ground truth: `map_labeled.jpg` (floor colors + room names) and `diagram_labeled.jpg` (thick ink + cell coords).
3. Hints only: all `thr_option_*.jpg`, `thr_sweep.jpg`, `rooms_cv_proposal.jpg` — do not prefer CV; compare and decide.
4. Write `rooms_lock.json` covering every cell exactly once:

```json
{
  "rooms": [
    { "name": "Outside", "cells": ["0,0", "0,1"] },
    { "name": "House", "cells": ["0,4", "0,5"] }
  ]
}
```

Use map names when readable. Polyominoes must match diagram thick walls; thr/CV are only candidate edges.

## Identification (`stage: identify`)

When `status.json` has `"status": "needs_agent"` and `"stage": "identify"`:

1. Read `agent_prompt.md`.
2. Keep the locked `room_labels` cells from the prompt; fill objects, doors/windows, suspects, and clues.
3. Write `agent_result.json` in that folder.

The desk applies that file and refreshes the map preview.

Result shape:

```json
{
  "title": "Case title",
  "room_labels": [{ "name": "BANK", "cells": ["0,0", "0,1"] }],
  "ships": [],
  "objects": [{ "kind": "horse", "cell": "0,0", "cells": ["0,0"], "occupyable": true }],
  "doors_exist": false,
  "windows_exist": false,
  "doors": [],
  "windows": [],
  "suspects": [{ "name": "Ada", "clue": "She was alone.", "isVictim": false }],
  "caseClues": []
}
```

For pirate cases, keep all cells in room_labels, including the Water under ships. Report each deck separately, e.g. `"ships": [{"type":"sloop","cells":["0,2","0,3"]}]`. Use the grid footprint (1×2 sloop, 2×3 frigate, 3×4 galleon, either orientation), ignoring any art outside it. Keep objects on deck in objects. Each ship is its own area. All open Water counts as one area, even when split. Both Water and decks count as at sea. Rafts, hammocks and pools of blood (kind `blood`) can be occupied.

Object kinds reuse saved assets by name. A horse in a later case uses the same saved horse asset. To save a new asset for reuse, place an image named after the kind in `assets/` inside the job folder, such as `assets/crate.svg`.

If a local harness command is available, set `MURDOKU_AGENT_CMD`. The command runs with `MURDOKU_JOB` set to the job folder and should write the result file named in the prompt.
