#!/usr/bin/env python3
"""Step 2 — room polyominoes from thick walls + doors.

Door sealing: every door edge must be a wall (set Hb/Vb=1 if missing),
then union-find / flood-fill open cells into room components.
"""

from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path

import numpy as np


def load_walls(path: Path) -> tuple[np.ndarray, np.ndarray, int, int, dict]:
    raw = json.loads(path.read_text())
    Hb = np.asarray(raw["Hb"], np.uint8)
    Vb = np.asarray(raw["Vb"], np.uint8)
    # Hb is (rows+1, cols); Vb is (rows, cols+1)
    rows = int(raw.get("rows") or Vb.shape[0])
    cols = int(raw.get("cols") or Hb.shape[1])
    if Hb.shape != (rows + 1, cols) or Vb.shape != (rows, cols + 1):
        rows, cols = int(Vb.shape[0]), int(Hb.shape[1])
    return Hb, Vb, rows, cols, raw


def load_doors(path: Path | None) -> list:
    if path is None:
        return []
    raw = json.loads(path.read_text())
    if isinstance(raw, list):
        return raw
    return list(raw.get("doors") or [])


def seal_doors(
    Hb: np.ndarray, Vb: np.ndarray, doors: list
) -> tuple[np.ndarray, np.ndarray]:
    """Return copies of Hb/Vb with door edges forced to walls + outer frame."""
    Hb = Hb.copy()
    Vb = Vb.copy()
    for d in doors:
        kind = d.get("kind") or d.get("dir")
        r, c = int(d["r"]), int(d["c"])
        if kind == "H":
            Hb[r, c] = 1
        else:
            Vb[r, c] = 1
    Hb[0, :] = 1
    Hb[-1, :] = 1
    Vb[:, 0] = 1
    Vb[:, -1] = 1
    return Hb, Vb


def components(Hb: np.ndarray, Vb: np.ndarray) -> list[list[tuple[int, int]]]:
    rows, cols = Vb.shape[0], Hb.shape[1]
    lab = -np.ones((rows, cols), int)
    comps: list[list[tuple[int, int]]] = []
    for r in range(rows):
        for c in range(cols):
            if lab[r, c] >= 0:
                continue
            q = deque([(r, c)])
            lab[r, c] = len(comps)
            cells = [(r, c)]
            while q:
                y, x = q.popleft()
                if x + 1 < cols and lab[y, x + 1] < 0 and Vb[y, x + 1] == 0:
                    lab[y, x + 1] = lab[y, x]
                    q.append((y, x + 1))
                    cells.append((y, x + 1))
                if x - 1 >= 0 and lab[y, x - 1] < 0 and Vb[y, x] == 0:
                    lab[y, x - 1] = lab[y, x]
                    q.append((y, x - 1))
                    cells.append((y, x - 1))
                if y + 1 < rows and lab[y + 1, x] < 0 and Hb[y + 1, x] == 0:
                    lab[y + 1, x] = lab[y, x]
                    q.append((y + 1, x))
                    cells.append((y + 1, x))
                if y - 1 >= 0 and lab[y - 1, x] < 0 and Hb[y, x] == 0:
                    lab[y - 1, x] = lab[y, x]
                    q.append((y - 1, x))
                    cells.append((y - 1, x))
            comps.append(sorted(cells))
    return comps


def run(
    walls_handoff: Path,
    doors_path: Path | None,
    out: Path,
) -> dict:
    Hb0, Vb0, rows, cols, wall_raw = load_walls(walls_handoff)
    doors = load_doors(doors_path)
    if not doors:
        doors = list(wall_raw.get("doors_sealed") or wall_raw.get("doors") or [])

    Hb, Vb = seal_doors(Hb0, Vb0, doors)
    comps = components(Hb, Vb)
    rooms = [
        {
            "id": i,
            "size": len(cells),
            "cells": [f"{r},{c}" for r, c in cells],
        }
        for i, cells in enumerate(comps)
    ]
    sizes = sorted(len(c) for c in comps)
    payload = {
        "rows": rows,
        "cols": cols,
        "doors": doors,
        "Hb": Hb.astype(int).tolist(),
        "Vb": Vb.astype(int).tolist(),
        "rooms": rooms,
        "room_sizes": sizes,
        "n_rooms": len(rooms),
        "counts": {"Hb": int(Hb.sum()), "Vb": int(Vb.sum())},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--walls",
        type=Path,
        required=True,
        help="walls_handoff.json (or step2 handoff with Hb/Vb)",
    )
    ap.add_argument(
        "--doors",
        type=Path,
        default=None,
        help="doors JSON ({doors:[{kind,r,c},...]}); seals missing wall edges",
    )
    ap.add_argument(
        "--out",
        type=Path,
        required=True,
        help="output rooms.json path",
    )
    args = ap.parse_args(argv)

    payload = run(args.walls, args.doors, args.out)
    print(
        f"wrote {args.out}  rooms={payload['n_rooms']} "
        f"sizes={payload['room_sizes']}  "
        f"Hb={payload['counts']['Hb']} Vb={payload['counts']['Vb']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
