"""Verifier for murdoku Step 3.4 objects_handoff.json."""
from __future__ import annotations

import json
from pathlib import Path

SUB = Path("/app/submission/objects_handoff.json")
META = Path("/app/input/case_meta.json")


def test_handoff_exists():
    assert SUB.exists(), f"missing {SUB}"


def test_schema_and_counts():
    data = json.loads(SUB.read_text())
    assert data.get("status") == "LOCKED"
    assert data.get("step") in ("3.4", 3.4, "3")
    assert (data.get("locked_by") or {}).get("objects") == "agent"
    objs = data.get("objects")
    assert isinstance(objs, list)
    assert len(objs) >= 1, "expected at least one object"

    meta = json.loads(META.read_text()) if META.exists() else {}
    rows = int(data.get("rows") or meta.get("rows") or 0)
    cols = int(data.get("cols") or meta.get("cols") or 0)

    seen = set()
    for o in objs:
        assert "kind" in o and "cell" in o
        cell = o["cell"]
        assert isinstance(cell, str) and "," in cell
        r, c = map(int, cell.split(","))
        if rows and cols:
            assert 0 <= r < rows and 0 <= c < cols
        assert cell not in seen or o.get("multi"), f"duplicate cell {cell}"
        seen.add(cell)

    counts = data.get("counts") or {}
    if "objects" in counts:
        assert int(counts["objects"]) == len(objs)
