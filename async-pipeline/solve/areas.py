"""Pirate decks overlay the map, but partition it for all area clues."""

from __future__ import annotations

import re

SHIP_SIZES = {"sloop": (1, 2), "frigate": (2, 3), "galleon": (3, 4)}
PIRATE_OBJECTS = {"raft": True, "hammock": True, "blood": True, "tree": False, "cannon": False,
                  "barrel": False, "chest": False, "rope": False, "crate": False,
                  "shark": False, "boulder": False}


def as_cell(key):
    r, c = key.split(",")
    return int(r), int(c)


def is_water(room):
    return room.get("terrain") == "water" or room["name"].strip().lower() == "water"


def ship_orientation(kind, cells):
    height, width = SHIP_SIZES[kind]
    if len(cells) != height * width:
        raise ValueError(f"Check {kind} size.")
    points = set(map(as_cell, cells))
    row = min(r for r, c in points)
    col = min(c for r, c in points)
    for direction, h, w in [("horizontal", height, width), ("vertical", width, height)]:
        if points == {(row + r, col + c) for r in range(h) for c in range(w)}:
            return direction
    raise ValueError(f"Check {kind} rectangle.")


def scan_areas(rooms, ship_specs):
    """Recognize locked ship labels as well as explicit decks inside a CV region."""
    ships = []
    deck = set()
    board = {key for room in rooms for key in room["cells"]}
    specs = [dict(spec) for spec in ship_specs]
    for room in rooms:
        name = room["name"].strip()
        match = re.fullmatch(r"(sloop|frigate|galleon)(?: [a-z]| \d+)?", name.lower())
        if not match:
            continue
        kind = match[1]
        cells = room["cells"]
        # A lock can supply the label even if identification only supplied the footprint.
        existing = next((spec for spec in specs if set(spec["cells"]) == set(cells)), None)
        if existing is None:
            specs.append({"type": kind, "name": name, "cells": cells})
        elif existing["type"].strip().lower() != kind:
            raise ValueError(f"Conflicting {kind} and room boundaries.")
        elif name.lower() != kind:
            explicit = (existing.get("name") or "").strip().lower()
            if explicit not in ("", kind, name.lower()):
                raise ValueError(f"Conflicting deck labels for {name}.")
            existing["name"] = name

    for spec in specs:
        kind = spec["type"].strip().lower()
        cells = spec["cells"]
        if kind not in SHIP_SIZES or not set(cells) <= board or deck.intersection(cells):
            raise ValueError("Check ship type, position and overlap.")
        orientation = ship_orientation(kind, cells)
        if spec.get("orientation", orientation) != orientation:
            raise ValueError(f"Check {kind} orientation.")
        deck.update(cells)
        ship = {"id": f"ship-{len(ships) + 1}", "type": kind, "orientation": orientation, "cells": cells}
        name = (spec.get("name") or "").strip()
        if name and name.lower() != kind:
            ship["name"] = name
        ships.append(ship)
    if not ships:
        return rooms, ships
    land, water = [], []
    for room in rooms:
        dry = []
        for key in room["cells"]:
            (water if key in deck or is_water(room) else dry).append(key)
        if dry:
            land.append({**room, "cells": dry})
    land.append({"id": "water", "name": "Water", "terrain": "water", "cells": water})
    return land, ships


def play_areas(puzzle):
    """Compute the same disjoint areas used by playAreas in src/puzzle.ts."""
    ships = puzzle.get("ships", [])
    rooms, kinds, deck = {}, {}, set()
    for i, ship in enumerate(ships):
        kind = ship["type"]
        keys = ship["cells"]
        if ship_orientation(kind, keys) != ship["orientation"] or deck.intersection(keys):
            raise ValueError("Check ship orientation and overlap.")
        deck.update(keys)
        peers = [s for s in ships if s["type"] == kind]
        default = kind if len(peers) == 1 else f"{kind} {1 + sum(s['type'] == kind for s in ships[:i])}"
        label = (ship.get("name") or default).strip().lower()
        if label in rooms or label == "water":
            raise ValueError("Ambiguous ship name.")
        rooms[label] = list(map(as_cell, keys))
        kinds[label] = kind

    base = [key for room in puzzle["rooms"] for key in room["cells"]]
    if (len(base) != len(set(base)) or not deck.issubset(base) or set(base) != set(puzzle["playable"])
            or len({s["id"] for s in ships}) != len(ships)):
        raise ValueError("Check room membership.")
    water = set()
    for room in puzzle["rooms"]:
        name = room["name"].strip().lower()
        keys = [as_cell(key) for key in room["cells"] if key not in deck]
        if not keys:
            continue
        wet = is_water(room)
        if wet and ships:
            name = "water"
        if not name or "?" in name or (name in rooms and not (name in water and wet and ships)):
            raise ValueError("Ambiguous room label.")
        rooms.setdefault(name, []).extend(keys)
        if wet:
            water.add(name)
    return rooms, kinds, water
