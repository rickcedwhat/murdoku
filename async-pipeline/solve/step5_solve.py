#!/usr/bin/env python3
"""Step 5 — unique placement + outlaws + murderer from locked Steps 2–4.

Murdoku clue language (sudoku-aware):
  - "one row north of X" → row = X.row − 1 (different column; same column is illegal)
  - "one column west of X" → col = X.col − 1 (row may differ)
  - "west of X" → strictly smaller column (row may differ)
  - door-front → indoor cell adjacent to a Step-2 door edge
  - occupy horse/chair; other object cells blocked

Reads step2/3/4 handoffs. No hard cell anchors. Stdout is spoiler-free
(counts/timing only) unless --spoilers.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from west import Case  # noqa: E402
from solvelib import solve  # noqa: E402

OCCUPY = {"horse", "chair"}
TITLE_CASE28 = "28. The Duel"
ANSWER_KEY_28 = "8627b8c840c662a45687086c67f79a7aef5ffc7143bc6458e96484d79e3f86d2"


def _cell(s: str) -> tuple[int, int]:
    r, c = s.split(",")
    return int(r), int(c)


def _title_case(name: str) -> str:
    parts = []
    for w in name.split():
        if w.upper() == "OF":
            parts.append("of")
        else:
            parts.append(w[:1].upper() + w[1:].lower() if w else w)
    out = " ".join(parts)
    if out.lower().startswith("sheriff"):
        out = "Sheriff's Office"
    return out


def door_front_cells(doors: list[dict], rows: int, cols: int) -> set[tuple[int, int]]:
    """Both cells adjacent to a door edge."""
    out: set[tuple[int, int]] = set()
    for d in doors:
        kind = d.get("kind") or d.get("dir")
        r, c = int(d["r"]), int(d["c"])
        if kind == "H":
            if 0 <= r - 1 < rows and 0 <= c < cols:
                out.add((r - 1, c))
            if 0 <= r < rows and 0 <= c < cols:
                out.add((r, c))
        else:
            if 0 <= r < rows and 0 <= c - 1 < cols:
                out.add((r, c - 1))
            if 0 <= r < rows and 0 <= c < cols:
                out.add((r, c))
    return out


def indoor_door_fronts(doors: list[dict], room_of: dict, N: int) -> set[tuple[int, int]]:
    """Indoor side(s) of each door edge (Geraldine: in front + not Outside)."""
    out: set[tuple[int, int]] = set()
    for d in doors:
        kind = d.get("kind") or d.get("dir")
        r, c = int(d["r"]), int(d["c"])
        if kind == "H":
            cands = [(r - 1, c), (r, c)]
        else:
            cands = [(r, c - 1), (r, c)]
        indoor = [
            x
            for x in cands
            if 0 <= x[0] < N and 0 <= x[1] < N and room_of.get(x) not in (None, "Outside")
        ]
        if indoor:
            out.update(indoor)
        else:
            out.update(x for x in cands if 0 <= x[0] < N and 0 <= x[1] < N)
    return out


def load_case(s2: dict, s3: dict, people_meta: dict[str, str]) -> tuple[Case, dict]:
    rows, cols = int(s2["rows"]), int(s2["cols"])
    assert rows == cols
    N = rows

    cell_room_id = {}
    for room in s2["rooms"]:
        for c in room["cells"]:
            cell_room_id[_cell(c) if isinstance(c, str) else tuple(c)] = room["id"]

    id_to_name: dict[int, str] = {}
    for lab in s3["room_labels"]:
        name = _title_case(lab["name"])
        ids = {
            cell_room_id[_cell(c)]
            for c in lab["cells"]
            if _cell(c) in cell_room_id
        }
        if len(ids) != 1:
            raise SystemExit(f"label {lab['name']} maps to room ids {ids}")
        id_to_name[next(iter(ids))] = name

    rooms: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for room in s2["rooms"]:
        name = id_to_name.get(room["id"])
        if not name:
            raise SystemExit(f"room id {room['id']} has no label")
        for c in room["cells"]:
            rooms[name].append(_cell(c) if isinstance(c, str) else tuple(c))

    objs: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for o in s3["objects"]:
        # Multi-cell furniture (tables): block every covered cell, not just the anchor
        footprint = o.get("cells") or [o["cell"]]
        for raw in footprint:
            objs[o["kind"]].append(_cell(raw) if isinstance(raw, str) else tuple(raw))

    case = Case("28", N, dict(rooms), dict(objs), OCCUPY, people_meta)
    door_cells = indoor_door_fronts(s2.get("doors", []), case.room_of, N)
    meta = {
        "doors": s2.get("doors", []),
        "door_fronts": sorted(door_cells),
        "id_to_name": {str(k): v for k, v in id_to_name.items()},
        "room_sizes": {k: len(v) for k, v in rooms.items()},
        "object_counts": {k: len(v) for k, v in objs.items()},
    }
    return case, meta


def answer_signature(placements: dict[str, tuple[int, int]]) -> str:
    parts = [f"{name.strip().lower()}@{r},{c}" for name, (r, c) in placements.items()]
    return "|".join(sorted(parts))


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def build_and_solve(C: Case, victim: str, outlaw_count: int, limit: int, door_fronts: set):
    free = set(C.free)
    horses = set(C.objs.get("horse", []))
    chairs = set(C.objs.get("chair", []))
    cactus_rows = {c[0] for c in C.objs.get("cactus", [])}
    saloon = set(C.rooms["Saloon"])
    jail = set(C.rooms["Jail"])
    sheriff = set(C.rooms["Sheriff's Office"])
    outside = set(C.rooms["Outside"])

    saloon_chairs = [c for c in free if c in saloon and c in chairs]
    door_cells = [c for c in free if c in door_fronts and c not in outside]
    beside_shelf = [c for c in free if C.beside_kind(c, ["shelf"], True)]

    people = list(C.people)
    assert victim in people

    # Narrow Emil early: only rows that can sit one above some Isaac col-0 cell
    isaac_cells = [c for c in free if c[1] == 0]
    emil_rows = {r - 1 for r, _ in isaac_cells if r - 1 >= 0}

    unary = {
        "Isaac": lambda c: c[1] == 0,
        "Emil": lambda c: C.room_of[c] != "Jail" and c[0] in emil_rows,
        "Adeline": lambda c: c not in outside and c[0] in cactus_rows,
        "Jake": lambda c: c in sheriff,
        "Bobby": lambda c: c in saloon_chairs,
        "Geraldine": lambda c: c in door_cells,
        "Charlotte": lambda c: c in beside_shelf,
        "Dalton": lambda c: c in horses,
        "Vinny": lambda c: True,
        "Fred": lambda c: True,
        "Hugo": lambda c: True,
        "Kate": lambda c: True,
    }
    missing = [p for p in people if p not in unary]
    if missing:
        raise SystemExit(f"missing unary for {missing}")

    domains = {p: [c for c in free if unary[p](c)] for p in people}
    empty = {p: len(d) for p, d in domains.items() if not d}
    if empty:
        return {
            "status": "EMPTY_DOMAINS",
            "domain_sizes": {p: len(d) for p, d in domains.items()},
            "empty": empty,
            "raw_placements": 0,
            "unique_placements": 0,
            "unique_crime": 0,
            "solutions": [],
        }

    def alone(P, p):
        return len(C.occupants(P, C.room_of[P[p]])) == 1

    def room_n(P, room):
        return len(C.occupants(P, room))

    def p_ei(P):
        # row-only (sudoku forbids same column)
        if "Emil" in P and "Isaac" in P:
            return P["Emil"][0] == P["Isaac"][0] - 1
        return True

    def p_fv(P):
        # west = smaller column (row may differ)
        if "Fred" in P and "Vinny" in P:
            return P["Fred"][1] < P["Vinny"][1]
        return True

    def p_charlotte(P):
        return "Charlotte" not in P or alone(P, "Charlotte")

    def p_dalton(P):
        on = [p for p, c in P.items() if c in horses]
        if not on:
            return True
        if "Dalton" in P:
            return on == ["Dalton"]
        return False

    def p_vinny(P):
        if "Vinny" not in P:
            return True
        return room_n(P, C.room_of[P["Vinny"]]) <= 2

    def p_jail(P):
        if any(c in jail for c in P.values()):
            return True
        return (len(people) - len(P)) > 0

    partial = [p_ei, p_fv, p_charlotte, p_dalton, p_vinny, p_jail]

    checks = [
        (tuple(people), lambda P: P["Emil"][0] == P["Isaac"][0] - 1),
        (tuple(people), lambda P: P["Fred"][1] < P["Vinny"][1]),
        (tuple(people), lambda P: alone(P, "Charlotte")),
        (
            tuple(people),
            lambda P: sum(1 for p, c in P.items() if c in horses) == 1 and P["Dalton"] in horses,
        ),
        (tuple(people), lambda P: room_n(P, C.room_of[P["Vinny"]]) == 2),
        (tuple(people), lambda P: any(c in jail for c in P.values())),
        (tuple(people), lambda P: C.room_of[P["Bobby"]] == "Saloon" and P["Bobby"] in chairs),
    ]

    raw = solve(people, domains, checks, [], limit, partial)

    solutions = []
    for P in raw:
        roommates = [
            p for p in people if p != victim and C.room_of[P[p]] == C.room_of[P[victim]]
        ]
        if len(roommates) != 1:
            continue
        murderer = roommates[0]
        cand = [p for p in people if p != victim]
        good_outlaws = []
        for O in itertools.combinations(cand, outlaw_count):
            Oset = set(O)
            ok = True
            for o in Oset:
                occ = C.occupants(P, C.room_of[P[o]])
                if len(occ) != 2:
                    ok = False
                    break
                other = next(x for x in occ if x != o)
                if other in Oset:
                    ok = False
                    break
            if not ok:
                continue
            # Kate: one column west of an outlaw (row may differ)
            if not any(P["Kate"][1] == P[o][1] - 1 for o in Oset):
                continue
            # "with an outlaw" = shares a room with an outlaw other than himself
            if not any(
                o != "Hugo" and C.room_of[P[o]] == C.room_of[P["Hugo"]] for o in Oset
            ):
                continue
            good_outlaws.append(sorted(Oset))
        if len(good_outlaws) == 1:
            solutions.append(
                {
                    "placements": {k: list(v) for k, v in sorted(P.items())},
                    "murderer": murderer,
                    "outlaws": good_outlaws[0],
                }
            )

    by_sig = {}
    for sol in solutions:
        sig = answer_signature({k: tuple(v) for k, v in sol["placements"].items()})
        by_sig[sig] = sol

    crime_keys = {
        (sol["murderer"], tuple(sol["outlaws"])) for sol in by_sig.values()
    }

    return {
        "status": "OK",
        "domain_sizes": {p: len(d) for p, d in domains.items()},
        "raw_placements": len(raw),
        "unique_placements": len(by_sig),
        "unique_crime": len(crime_keys),
        "solutions": list(by_sig.values()),
        "door_cells_count": len(door_cells),
        "beside_shelf_count": len(beside_shelf),
        "saloon_chairs_count": len(saloon_chairs),
    }


def run(
    step2_path: Path,
    step3_path: Path,
    step4_path: Path,
    out_dir: Path,
    limit: int,
    print_spoilers: bool,
):
    t0 = time.perf_counter()
    s2 = json.loads(step2_path.read_text())
    s3 = json.loads(step3_path.read_text())
    s4 = json.loads(step4_path.read_text())

    people_meta = {s["name"]: "?" for s in s4["suspects"]}
    victim = s4["victim"]
    outlaw_count = int(s4.get("outlawCount", 2))

    C, meta = load_case(s2, s3, people_meta)
    door_fronts = set(map(tuple, meta["door_fronts"]))

    result = build_and_solve(C, victim, outlaw_count, limit, door_fronts)
    elapsed = time.perf_counter() - t0

    hash_ok = None
    if result["unique_placements"] == 1:
        P = {k: tuple(v) for k, v in result["solutions"][0]["placements"].items()}
        hash_ok = sha256_hex(answer_signature(P)) == ANSWER_KEY_28

    # Lock when crime ID is unique (placements may still fan out if geometry soft)
    locked = result["unique_crime"] == 1 and result["unique_placements"] >= 1
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "status": "LOCKED" if locked else "NEEDS_WORK",
        "pipeline": "murdoku-async-pipeline/v1",
        "step": 5,
        "case": 28,
        "title": TITLE_CASE28,
        "unique_placements": result["unique_placements"],
        "unique_crime": result["unique_crime"],
        "raw_placements": result["raw_placements"],
        "domain_sizes": result.get("domain_sizes"),
        "door_cells_count": result.get("door_cells_count"),
        "beside_shelf_count": result.get("beside_shelf_count"),
        "saloon_chairs_count": result.get("saloon_chairs_count"),
        "room_sizes": meta["room_sizes"],
        "object_counts": meta["object_counts"],
        "timing_sec": round(elapsed, 3),
        "placement_limit": limit,
        "answer_hash_matches_registered_key": hash_ok,
        "notes": [
            "No hard cell anchors — domains from Steps 2–4 + clue unary filters only.",
            "Murdoku orthogonal clues are axis-only (one row north ≠ same column).",
            "Stdout/summary omit placements/murderer/outlaws unless --spoilers.",
            "unique_crime=1 with unique_placements>1 means identity locked; board still multi.",
        ],
        "spoiler_free": True,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    handoff = {
        "status": summary["status"],
        "pipeline": "murdoku-async-pipeline/v1",
        "step": 5,
        "case": 28,
        "method": "solvelib BT + outlaw/murderer filters from locked 2–4",
        "timing_sec": summary["timing_sec"],
        "unique_placements": result["unique_placements"],
        "unique_crime": result["unique_crime"],
        "raw_placements": result["raw_placements"],
        "answer_hash_matches_registered_key": hash_ok,
        "human_required": False,
        "locked_by": {"solve": "agent"},
        "clue_semantics": {
            "one_row_north": "row-1, different column",
            "one_column_west": "col-1, row may differ",
            "west_of": "smaller column",
            "door_front": "indoor cell on door edge",
        },
    }
    # Default handoff is spoiler-free. Identity only with --spoilers → solutions.json
    if result["unique_crime"] == 1 and result["unique_placements"] > 1:
        handoff["note"] = (
            f"{result['unique_placements']} placement variants; crime identity unique"
        )
    handoff["spoiler_free"] = not print_spoilers
    (out_dir / "step5_handoff.json").write_text(json.dumps(handoff, indent=2) + "\n")

    if print_spoilers and result["solutions"]:
        spoil = {
            "victim": victim,
            "unique_placements": result["unique_placements"],
            "unique_crime": result["unique_crime"],
            "solutions": result["solutions"]
            if result["unique_placements"] <= 3
            else result["solutions"][:1],
        }
        (out_dir / "solutions.json").write_text(json.dumps(spoil, indent=2) + "\n")
        print("--- SPOILERS written to solutions.json ---", file=sys.stderr)

    print(json.dumps(summary, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--fixtures",
        type=Path,
        default=ROOT / "fixtures" / "case28" / "golden",
    )
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=200_000)
    ap.add_argument("--spoilers", action="store_true")
    args = ap.parse_args()
    fixtures = args.fixtures
    out = args.out or Path("/tmp/c28/step5")
    run(
        fixtures / "step2_handoff.json",
        fixtures / "step3_handoff.json",
        fixtures / "step4_handoff.json",
        out,
        args.limit,
        args.spoilers,
    )


if __name__ == "__main__":
    main()
