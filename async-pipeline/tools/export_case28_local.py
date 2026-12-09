#!/usr/bin/env python3
"""Export locked Case 28 pipeline handoffs (steps 2–4) → local-cases/28-the-duel.json."""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "async-pipeline/fixtures/case28/golden"
OUT = ROOT / "local-cases/28-the-duel.json"

TERRAIN = {
    "Post Office": "wood",
    "General Store": "wood",
    "Bank": "wood",
    "Barber": "stone",
    "Stable": "stone",
    "Saloon": "wood",
    "Jail": "stone",
    "Sheriff's Office": "wood",
    "Outside": "dirt",
}

ROOM_ORDER = [
    "Post Office",
    "Barber",
    "General Store",
    "Stable",
    "Saloon",
    "Bank",
    "Jail",
    "Sheriff's Office",
    "Outside",
]

GENDER = {
    "Adeline": "F",
    "Bobby": "M",
    "Charlotte": "F",
    "Dalton": "M",
    "Emil": "M",
    "Fred": "M",
    "Geraldine": "F",
    "Hugo": "M",
    "Isaac": "M",
    "Jake": "M",
    "Kate": "F",
    "Vinny": "M",
}

DEFAULT_KINDS = {
    "door": {
        "id": "door",
        "name": "Door",
        "canOccupy": True,
        "canShareCell": False,
        "onWall": True,
        "outsideOnly": False,
        "art": "bar",
        "sprite": "/objects/wild-west-door.png",
    },
    "horse": {
        "id": "horse",
        "name": "Horse",
        "canOccupy": True,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "custom",
        "sprite": "/objects/wild-west-horse.png",
    },
    "chair": {
        "id": "chair",
        "name": "Chair",
        "canOccupy": True,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "chair",
    },
    "cactus": {
        "id": "cactus",
        "name": "Cactus",
        "canOccupy": False,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "custom",
        "sprite": "/objects/wild-west-cactus.svg?v=1",
    },
    "crate": {
        "id": "crate",
        "name": "Crate",
        "canOccupy": False,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "custom",
        "sprite": "/objects/bakery-crate.svg?v=1",
    },
    "plant": {
        "id": "plant",
        "name": "Plant",
        "canOccupy": False,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "plant",
    },
    "shelf": {
        "id": "shelf",
        "name": "Shelf",
        "canOccupy": False,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "custom",
        "sprite": "/objects/bakery-shelf.svg?v=1",
    },
    "table": {
        "id": "table",
        "name": "Table",
        "canOccupy": False,
        "canShareCell": False,
        "onWall": False,
        "outsideOnly": False,
        "art": "table",
    },
}


def cell(r: int, c: int) -> str:
    return f"{r},{c}"


def parse_cell(s: str) -> tuple[int, int]:
    r, c = s.split(",")
    return int(r), int(c)


def title_room(name: str) -> str:
    if name.upper().startswith("SHERIFF"):
        return "Sheriff's Office"
    return " ".join(
        w[:1] + w[1:].lower() if w.upper() != "OF" else "of" for w in name.split()
    )


def slug(name: str) -> str:
    s = name.lower().replace("'s", "s").replace("'", "")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def main() -> None:
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    s2 = json.loads((GOLDEN / "step2_handoff.json").read_text())
    s3 = json.loads((GOLDEN / "step3_handoff.json").read_text())
    s4 = json.loads((GOLDEN / "step4_handoff.json").read_text())
    N = int(s2["rows"])
    assert N == int(s2["cols"]) == int(s3["rows"]) == int(s3["cols"])

    cell_room_id = {}
    for room in s2["rooms"]:
        for c in room["cells"]:
            cell_room_id[c] = room["id"]

    id_to_name = {}
    for lab in s3["room_labels"]:
        name = title_room(lab["name"])
        ids = {cell_room_id[c] for c in lab["cells"] if c in cell_room_id}
        if len(ids) != 1:
            raise SystemExit(f"label {lab['name']} → {ids}")
        id_to_name[next(iter(ids))] = name

    rooms = []
    room_of: dict[tuple[int, int], str] = {}
    for room in s2["rooms"]:
        name = id_to_name[room["id"]]
        cells = list(room["cells"])
        for c in cells:
            room_of[parse_cell(c)] = name
        rooms.append(
            {
                "id": slug(name),
                "name": name,
                "cells": cells,
                "terrain": TERRAIN.get(name, "wood"),
            }
        )
    rank = {n: i for i, n in enumerate(ROOM_ORDER)}
    rooms.sort(key=lambda r: rank.get(r["name"], 99))

    playable = [cell(r, c) for r in range(N) for c in range(N)]

    need_kinds = {"door"} | {o["kind"] for o in s3["objects"]}
    old_kinds = {k["id"]: k for k in old.get("objectKinds", [])}
    object_kinds = [old_kinds.get(kid) or DEFAULT_KINDS[kid] for kid in sorted(need_kinds)]

    objects = []
    for d in s2["doors"]:
        kind = d.get("kind") or d.get("dir")
        r, c = int(d["r"]), int(d["c"])
        if kind == "H":
            cands = [((r - 1, c), "S"), ((r, c), "N")]
        else:
            cands = [((r, c - 1), "E"), ((r, c), "W")]
        indoor = [
            (xy, side)
            for xy, side in cands
            if 0 <= xy[0] < N
            and 0 <= xy[1] < N
            and room_of.get(xy) not in (None, "Outside")
        ]
        pick = indoor[0] if indoor else next(
            (x for x in cands if 0 <= x[0][0] < N and 0 <= x[0][1] < N), None
        )
        if not pick:
            raise SystemExit(f"bad door {d}")
        (rr, cc), side = pick
        objects.append(
            {"id": f"door-{rr}-{cc}", "kindId": "door", "cell": cell(rr, cc), "side": side}
        )

    for o in s3["objects"]:
        kind = o["kind"]
        # Tables (and any multi-cell furniture) are one object per covered cell;
        # the companion joins ortho-adjacent same-kind cells into 2x1 / 1x2 / L outlines.
        footprint = list(o.get("cells") or [o["cell"]])
        if kind == "table" and len(footprint) >= 2:
            for c in footprint:
                objects.append(
                    {
                        "id": f"{kind}-{c.replace(',', '-')}",
                        "kindId": kind,
                        "cell": c,
                    }
                )
            continue
        # Straight 2-cell non-table spans use bedDirection when present
        entry: dict = {
            "id": f"{kind}-{o['cell'].replace(',', '-')}",
            "kindId": kind,
            "cell": o["cell"],
        }
        if o.get("bedDirection") and len(footprint) == 2:
            entry["bedDirection"] = o["bedDirection"]
        objects.append(entry)

    old_sus = {s["name"]: s for s in old.get("suspects", [])}
    suspects = []
    for s in s4["suspects"]:
        name = s["name"]
        prev = old_sus.get(name, {})
        portrait = prev.get("portrait") or f"/people/28-the-duel/{name.lower()}.jpg?v=3"
        portrait = (
            re.sub(r"\?v=\d+", "?v=3", portrait)
            if "?v=" in portrait
            else portrait + "?v=3"
        )
        suspects.append(
            {
                "id": name.lower(),
                "name": name,
                "gender": prev.get("gender") or GENDER[name],
                "isVictim": bool(s.get("isVictim")),
                "portrait": portrait,
                "clue": s["clue"],
            }
        )

    case = {
        "version": 2,
        "appearanceVersion": 4,
        "id": old.get("id") or "5a63e517-bfba-4f7a-a2d3-b8dd9b5e53ad",
        "title": "28. The Duel",
        "diagramStyle": "volume2",
        "rows": N,
        "cols": N,
        "playable": playable,
        "rooms": rooms,
        "ships": [],
        "objectKinds": object_kinds,
        "objects": objects,
        "vertexObjects": [],
        "cellMarkers": [],
        "walls": [],
        "suspects": suspects,
        "caseClues": list(s4.get("caseClues") or []),
        "rules": {"outlawCount": int(s4.get("outlawCount") or 2)},
        "notes": "Synced from async-pipeline fixtures/case28/golden steps 2–4.",
    }

    covered: set[str] = set()
    for room in rooms:
        for c in room["cells"]:
            if c in covered:
                raise SystemExit(f"duplicate cell {c}")
            covered.add(c)
    if covered != set(playable):
        raise SystemExit("rooms do not cover playable")

    OUT.write_text(json.dumps(case, indent=2) + "\n")
    print(f"wrote {OUT}")
    print("rooms", {r["name"]: len(r["cells"]) for r in rooms})
    print("objects", dict(Counter(o["kindId"] for o in objects)))


if __name__ == "__main__":
    main()
