"""Verifier for murdoku Step 2.6 doors_handoff.json."""
from __future__ import annotations

import json
from pathlib import Path

SUB = Path("/app/submission/doors_handoff.json")
WALLS = Path("/app/input/walls_handoff.json")


def test_handoff_exists():
    assert SUB.exists(), f"missing {SUB}"


def test_doors_on_thick_walls():
    data = json.loads(SUB.read_text())
    assert data.get("status") == "LOCKED"
    assert (data.get("locked_by") or {}).get("doors") == "agent"
    doors = data.get("doors")
    assert isinstance(doors, list)
    assert len(doors) >= 1

    walls = json.loads(WALLS.read_text()) if WALLS.exists() else {}
    Hb = walls.get("Hb")
    Vb = walls.get("Vb")
    for d in doors:
        kind = d.get("kind")
        r, c = int(d["r"]), int(d["c"])
        assert kind in ("H", "V")
        if Hb is not None and Vb is not None:
            if kind == "H":
                assert Hb[r][c] in (1, True), f"door H {r},{c} not on thick wall"
            else:
                assert Vb[r][c] in (1, True), f"door V {r},{c} not on thick wall"
