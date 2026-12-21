"""Bounded, spoiler-free Step 5 for identified companion puzzles.

Domains are bit sets of cells. A search node chooses the person with fewest
remaining cells, eliminates the row/column and propagates clue restrictions.
A partial search can disprove uniqueness, but can never prove it.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
import time
from collections import defaultdict
from pathlib import Path

if __package__:
    from .areas import as_cell, play_areas
    from .west import Case
else:
    from areas import as_cell, play_areas
    from west import Case


class Unsupported(ValueError):
    """Decline to certify an answer if any rule has no implementation."""


def positions(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def load_board(puzzle):
    n = puzzle["rows"]
    people = [s["name"].strip().lower() for s in puzzle["suspects"]]
    if not 1 <= n <= 24 or n != puzzle["cols"] or len(set(people)) != n or len(people) != n or not all(people):
        raise Unsupported("Expected a square board with one distinct person per row.")
    if (any(puzzle.get(k) for k in ("cellMarkers", "vertexObjects", "walls"))
            or any(s.get("role") or s.get("tasks") for s in puzzle["suspects"])
            or any(v for k, v in puzzle["rules"].items() if k != "outlawCount")
            or "emptyRooms" in puzzle["rules"]):
        raise Unsupported("Additional board rules need interpretation.")
    rooms, ships, water = play_areas(puzzle)
    cells = set(map(as_cell, puzzle["playable"]))
    if any(not (0 <= r < n and 0 <= c < n) for r, c in cells):
        raise Unsupported("Cell outside board.")
    kinds = {k["id"]: k for k in puzzle["objectKinds"]}
    objs = defaultdict(set)
    for obj in puzzle["objects"]:
        k = obj["kindId"]
        if obj.get("side") or kinds[k].get("onWall"):
            raise Unsupported("Wall object.")
        cell = as_cell(obj["cell"])
        if cell not in cells:
            raise Unsupported("Object outside board.")
        objs[k].add(cell)
        if obj.get("bedDirection"):
            if k != "hammock":
                raise Unsupported("Multi-cell object.")
            dr, dc = {"N": (-1, 0), "E": (0, 1), "S": (1, 0), "W": (0, -1)}[obj["bedDirection"]]
            end = (cell[0] + dr, cell[1] + dc)
            if not any(cell in area and end in area for area in rooms.values()):
                raise Unsupported("Hammock crosses an area boundary.")
            objs[k].add(end)
    outside = set(itertools.product(range(n), repeat=2)) - cells
    board = Case(puzzle["title"], n, rooms, objs, {k for k in kinds if kinds[k]["canOccupy"]}, people, outside)
    board.ships = ships
    board.water = water
    return board


class Model:
    def __init__(self, board):
        self.board = board
        self.people = board.people
        self.cells = board.free
        self.room = [board.room_of[c] for c in self.cells]
        self.room_mask = {name: self.mask(cells) for name, cells in board.rooms.items()}
        self.clear = [self.mask(c for c in self.cells if c[0] != r and c[1] != col)
                      for r, col in self.cells]
        self.domains = dict.fromkeys(self.people, (1 << len(self.cells)) - 1)
        self.sizes = {}
        self.links = defaultdict(list)
        self.outlaws = set()
        self.innocent = set()
        self.outlaw_rules = []
        self.someone_rules = []
        self.single_outlaw = False
        self.distinct_areas = False
        self.outlaw_count = None
        self.men = set()
        self.women = set()

    def mask(self, cells):
        allowed = set(cells)
        return sum(1 << i for i, c in enumerate(self.cells) if c in allowed)

    def relation(self, allowed):
        # Index both directions so either person can be placed first.
        ab = [0] * len(self.cells)
        ba = [0] * len(self.cells)
        for i, a in enumerate(self.cells):
            for j in positions(self.clear[i]):
                if allowed(a, self.cells[j]):
                    ab[i] |= 1 << j
                    ba[j] |= 1 << i
        return ab, ba

    def link(self, a, b, allowed):
        if a not in self.domains or b not in self.domains or a == b:
            raise Unsupported("Unknown or repeated person in relation.")
        forward, back = self.relation(allowed)
        self.links[a].append((b, forward))
        self.links[b].append((a, back))

    def outlaw_link(self, who, allowed):
        self.outlaw_rules.append((who, self.relation(allowed)))

    def search(self, domains, links, outlaws, deadline):
        placed = {}

        def visit(remaining, counts, limits):
            if time.monotonic() > deadline:
                raise TimeoutError
            if not remaining:
                if all(counts.get(room, 0) == total for room, total in limits.items()):
                    yield {name: self.cells[i] for name, i in placed.items()}
                return
            who = min(remaining, key=lambda p: bin(remaining[p]).count("1"))
            for i in positions(remaining[who]):
                room = self.room[i]
                count = counts.get(room, 0) + 1
                total = self.sizes.get(who, limits.get(room))
                if total is not None and (count > total or limits.get(room, total) != total):
                    continue
                allowed = self.clear[i]
                if count == total:
                    allowed &= ~self.room_mask[room]
                rest = {p: d & allowed for p, d in remaining.items() if p != who}
                for other, masks in links.get(who, ()):
                    if other in rest:
                        rest[other] &= masks[i]
                if self.distinct_areas and who in outlaws:
                    for other in outlaws.intersection(rest):
                        rest[other] &= ~self.room_mask[room]
                if not all(rest.values()):
                    continue
                next_limits = limits if total is None else {**limits, room: total}
                next_counts = {**counts, room: count}
                if any(next_counts[r] + sum(bool(d & self.room_mask[r]) for d in rest.values()) < need
                       for r, need in next_limits.items()):
                    continue
                placed[who] = i
                yield from visit(rest, next_counts, next_limits)
                del placed[who]

        yield from visit(domains, {}, {})

    def solutions(self, deadline):
        count = self.outlaw_count or 0
        if self.outlaws & self.innocent or count < len(self.outlaws):
            return
        options = sorted(set(self.people) - self.outlaws - self.innocent)
        for group in itertools.combinations(options, count - len(self.outlaws)):
            if time.monotonic() > deadline:
                raise TimeoutError
            outlaws = self.outlaws.union(group)
            # A clue mentioning "an outlaw" needs a witness. Enumerate the
            # witnesses separately from the set of outlaws: several witnesses
            # can describe the same completed puzzle.
            # As in the "with an outlaw" clue, the witness must be someone else.
            witnesses = [sorted(outlaws - {p}) for p, _ in self.outlaw_rules]
            witnesses.extend([q for q in self.people if q != p] for p, _ in self.someone_rules)
            for chosen in itertools.product(*witnesses):
                if time.monotonic() > deadline:
                    raise TimeoutError
                domains = dict(self.domains)
                links = {p: list(self.links[p]) for p in self.people}
                for (p, (ab, ba)), q in zip(self.outlaw_rules + self.someone_rules, chosen):
                    links[p].append((q, ab))
                    links[q].append((p, ba))
                for p, pairs in links.items():
                    for other, masks in pairs:
                        domains[p] &= sum(1 << i for i in positions(domains[p]) if masks[i] & domains[other])
                if all(domains.values()):
                    for placed in self.search(domains, links, outlaws, deadline):
                        yield placed, outlaws


ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split()
NUMBERS = "zero one two three four five six seven eight nine ten eleven twelve".split()


def compile_clues(puzzle):
    board = load_board(puzzle)
    model = Model(board)
    people = puzzle["suspects"]
    victims = [s["name"].strip().lower() for s in people if s["isVictim"]]
    if len(victims) != 1:
        raise Unsupported("Expected exactly one victim.")
    victim = victims[0]
    model.innocent.add(victim)
    model.sizes[victim] = 2
    model.outlaw_count = puzzle["rules"].get("outlawCount")
    for s in people:
        who = s["name"].strip().lower()
        pronoun = re.search(r"\b(he|she) was\b", s["clue"].lower())
        if pronoun:
            (model.men if pronoun[1] == "he" else model.women).add(who)

    def require_genders():
        if len(model.men | model.women) != len(people):
            raise Unsupported("Missing pronoun for a gender clue.")

    def furniture(noun, beside):
        matches = set()
        for item in noun.split(" or "):
            name = re.sub(r"^(a|an|the) ", "", item)
            aliases = {"fire": "campfire", "bale of hay": "hay", "pool of blood": "blood"}
            kind = aliases.get(name, name.replace(" ", "_"))
            if kind not in board.objs:
                raise Unsupported("Unknown object: " + name)
            if beside:
                matches.update(c for c in board.free if board.beside_kind(c, [kind]))
            else:
                matches.update(board.objs[kind])
        return model.mask(matches)

    def room_size(p, size):
        if model.sizes.setdefault(p, size) != size:
            raise Unsupported("Conflicting room counts.")

    def location(text):
        # At sea is a union, never the area used for "alone" or "beside".
        sea = set(board.ships) | board.water
        if text == "on an island":
            return {name for name in board.rooms if name not in sea and (name == "island" or name.endswith(" island"))}
        if text in ("at sea", "on land", "in the water", "in water"):
            if not sea:
                raise Unsupported("Missing ship or Water area.")
            if text == "on land":
                return set(board.rooms) - sea
            return sea if text == "at sea" else board.water
        if m := re.fullmatch(r"(?:on|aboard) (?:(?:a|the) )?(.+)", text):
            target = m[1]
            if target in ("ship", "sloop", "frigate", "galleon"):
                return {room for room, kind in board.ships.items() if target in ("ship", kind)}
            if target in board.rooms:
                return {target}
        return None

    def clue(p, text):
        if text == "the victim" and p == victim:
            return
        if text == "not an outlaw":
            model.innocent.add(p)
            return
        if text == "an outlaw":
            model.outlaws.add(p)
            return
        if text in ("the outlaw was not in his area", "the outlaw was not in her area"):
            model.innocent.add(p)
            model.single_outlaw = True
            model.outlaw_link(p, lambda a, b: board.room_of[a] != board.room_of[b])
            return
        if m := re.fullmatch(r"there was an outlaw beside (.+) in (?:his|her) area", text):
            adjacent = furniture(m[1], True)
            valid = {board.free[i] for i in positions(adjacent)}
            model.outlaw_link(p, lambda a, b: b in valid and board.room_of[a] == board.room_of[b])
            return
        body = re.sub(r"^(?:he|she) was ", "", text)
        if m := re.fullmatch(r"either (?:he|she) or (.+) was at sea; the other was on land", body):
            sea = location("at sea")
            model.link(p, m[1], lambda a, b: (board.room_of[a] in sea) != (board.room_of[b] in sea))
            return
        if m := re.fullmatch(r"(on the [^,]+), ((?:beside|on) .+)", body):
            if not location(m[1]):
                raise Unsupported(text)
            clue(p, m[1])
            clue(p, m[2])
            return
        if body.startswith("not on "):
            targets = location(body.removeprefix("not "))
            if targets is not None:
                model.domains[p] &= ~sum(model.room_mask[name] for name in targets)
            else:
                model.domains[p] &= ~furniture(body.removeprefix("not on "), False)
            return
        if body == "alone with the murderer" and p == victim:
            return
        if body == "alone":
            room_size(p, 1)
            return
        if body == "not alone":
            model.someone_rules.append((p, model.relation(lambda a, b: board.room_of[a] == board.room_of[b])))
            return
        if m := re.fullmatch(r"on the same diagonal as (.+)", body):
            model.link(p, m[1], lambda a, b: abs(a[0] - b[0]) == abs(a[1] - b[1]))
            return
        if body == "in a corner of the grid":
            edges = (0, board.N - 1)
            model.domains[p] &= model.mask((r, c) for r in edges for c in edges)
            return
        if m := re.fullmatch(r"in the (top|bottom) row of a ship", body):
            if not board.ships:
                raise Unsupported("Missing ship.")
            # Take each deck's edge before excluding blocked squares.
            limit = min if m[1] == "top" else max
            edges = []
            for ship in board.ships:
                deck = board.rooms[ship]
                row = limit(r for r, _ in deck)
                edges.extend(cell for cell in deck if cell[0] == row)
            model.domains[p] &= model.mask(edges)
            return
        if m := re.fullmatch(r"in the (\w+) (row|column)", body):
            ordinal, axis = m.groups()
            if axis == "row":
                ordinal = {"top": "first", "bottom": "last"}.get(ordinal, ordinal)
            if ordinal in ORDINALS or ordinal == "last":
                index = board.N - 1 if ordinal == "last" else ORDINALS.index(ordinal)
                if index >= board.N:
                    raise Unsupported(text)
                model.domains[p] &= model.mask(c for c in board.free if c[int(axis == "column")] == index)
                return
        areas = location(body.removeprefix("alone "))
        if areas is not None:
            if not areas:
                raise Unsupported("Missing area: " + text)
            model.domains[p] &= sum(model.room_mask[name] for name in areas)
            if body.startswith("alone "):
                room_size(p, 1)
            return
        if m := re.fullmatch(r"someone was on (.+) exactly one row (north|south) of (?:him|her)", body):
            # A person must actually occupy the object, not merely be in its row.
            targets = {board.free[i] for i in positions(furniture(m[1], False))}
            delta = -1 if m[2] == "north" else 1
            model.someone_rules.append((p, model.relation(
                lambda a, b: b in targets and b[0] - a[0] == delta)))
            return
        if m := re.fullmatch(r"(?:exactly )?(\w+) (rows?|columns?) (south|north|west|east) of (.+)", body):
            number, axis, direction, other = m.groups()
            k = 0 if axis.startswith("row") else 1
            if (direction in ("north", "south")) != (k == 0):
                raise Unsupported(text)
            delta = NUMBERS.index(number) * (-1 if direction in ("north", "west") else 1)

            def offset(a, b):
                return a[k] - b[k] == delta

            if other.startswith("someone "):
                targets = location(other.removeprefix("someone "))
                if not targets:
                    raise Unsupported(text)
                model.someone_rules.append((p, model.relation(
                    lambda a, b: board.room_of[b] in targets and offset(a, b))))
            elif other in ("the outlaw", "an outlaw"):
                if other == "the outlaw":
                    model.single_outlaw = True
                    model.innocent.add(p)
                model.outlaw_link(p, offset)
            else:
                model.link(p, other, offset)
            return
        if m := re.fullmatch(r"(north|south|northwest|northeast|southwest|southeast|east|west) of (.+)", body):
            direction, other = m.groups()
            model.link(p, other, lambda a, b: (
                ("north" not in direction or a[0] < b[0]) and ("south" not in direction or a[0] > b[0])
                and ("west" not in direction or a[1] < b[1]) and ("east" not in direction or a[1] > b[1])))
            return
        if m := re.fullmatch(r"alone with (\w+) (men|women|man|woman) in one of the (.+)", body):
            require_genders()
            room_size(p, 2 if m[1] == "a" else 1 + NUMBERS.index(m[1]))
            others = model.men if m[2] in ("man", "men") else model.women
            for q in set(board.people) - others - {p}:
                model.link(p, q, lambda a, b: board.room_of[a] != board.room_of[b])
            body = "in one of the " + m[3]
        if m := re.fullmatch(r"(alone )?in (?:the |one of the |either the )?(.+)", body):
            names = m[2].split(" or the ")
            if "in one of the " in body:
                names = [r for r in board.rooms if r.endswith(" " + m[2])]
            if not names or not all(name in board.rooms for name in names):
                if m[1] or body.startswith(("in one of", "in either")):
                    raise Unsupported(text)
            else:
                model.domains[p] &= sum(model.room_mask[r] for r in set(names))
                if m[1]:
                    room_size(p, 1)
                return
        if m := re.fullmatch(r"(the only person )?(?:sitting )?(beside|on|in) (.+)", body):
            mask = furniture(m[3], m[2] == "beside")
            model.domains[p] &= mask
            if m[1]:
                for other in board.people:
                    if other != p:
                        model.domains[other] &= ~mask
            return
        raise Unsupported(text)

    for s in people:
        if not s["clue"].strip():
            raise Unsupported("Missing clue.")
        for sentence in s["clue"].split("."):
            if sentence.strip():
                clue(s["name"].strip().lower(), sentence.strip().lower())
    for sentence in ".".join(puzzle["caseClues"]).lower().split("."):
        text = sentence.strip()
        if not text:
            continue
        if m := re.fullmatch(r"there (?:are|is) (\d+) outlaws?", text):
            if model.outlaw_count not in (None, int(m[1])):
                raise Unsupported("Conflicting outlaw counts.")
            model.outlaw_count = int(m[1])
        elif text == "all outlaws were in different areas":
            model.distinct_areas = True
        elif text == "the outlaw was a man":
            model.single_outlaw = True
            require_genders()
            model.innocent.update(model.women)
        else:
            raise Unsupported(text)
    if model.outlaw_count is not None and not 0 <= model.outlaw_count <= len(board.people):
        raise Unsupported("Invalid outlaw count.")
    if (model.outlaw_rules or model.distinct_areas or model.outlaws) and not model.outlaw_count:
        raise Unsupported("Missing outlaw count.")
    if model.single_outlaw and model.outlaw_count != 1:
        raise Unsupported("Expected one outlaw.")
    return model


def dock_variants(puzzle):
    """Try both printed names privately, leaving the player's labels untouched."""
    unknown = [i for i, room in enumerate(puzzle["rooms"])
               if re.fullmatch(r"unknown \d+|\?{3}", room["name"].strip(), re.I)]
    if not unknown:
        yield puzzle
        return
    instructions = re.compile(
        r"Unidentified docks: The pirates will not reveal which dock is which\. "
        r"To solve this murder, find out which is the ([\w -]+ Dock) and which is the ([\w -]+ Dock)\.", re.I)
    matches = [(i, instructions.fullmatch(" ".join(clue.split())))
               for i, clue in enumerate(puzzle["caseClues"])]
    matches = [(i, match) for i, match in matches if match]
    if len(unknown) != 2 or len(matches) != 1:
        raise Unsupported("Check unidentified area names and clues.")
    index, match = matches[0]
    clues = [clue for i, clue in enumerate(puzzle["caseClues"]) if i != index]
    for names in itertools.permutations(match.groups()):
        rooms = list(puzzle["rooms"])
        for i, name in zip(unknown, names):
            rooms[i] = {**rooms[i], "name": name}
        yield {**puzzle, "rooms": rooms, "caseClues": clues}


def parrot_variants(puzzle):
    """Try each other suspect's whole clue without changing the player's clue card."""
    def norm(text):
        return " ".join(text.lower().replace("’", "'").split())

    people = puzzle["suspects"]
    parrots = [s for s in people if norm(s["clue"]).startswith("squawk!")]
    if not parrots:
        yield puzzle
        return
    if len(parrots) != 1 or parrots[0]["isVictim"]:
        raise Unsupported("Expected one parrot owner among the suspects.")
    owner = parrots[0]
    name = norm(owner["name"])
    marker = f"squawk! (the parrot repeats another suspect's clue for {name}.)"
    rule = (f"{name}'s parrot: one suspect's clue, repeated by the parrot and applied to {name}, "
            "will lead to a valid solution. to solve the case, determine which clue it is.")
    clues = [c for c in puzzle["caseClues"] if norm(c) != rule]
    if norm(owner["clue"]) != marker or len(clues) != len(puzzle["caseClues"]) - 1:
        raise Unsupported("Check the parrot owner and repeat instructions.")
    for source in people:
        if source is owner or source["isVictim"]:
            continue
        repeated = {**owner, "clue": source["clue"]}
        yield {**puzzle, "caseClues": clues, "suspects": [repeated if s is owner else s for s in people]}


def ghost_variants(puzzle):
    """Enumerate legal top-left cells privately. The saved map has no ghost deck."""
    if not puzzle["rules"].get("ghostFrigate"):
        yield puzzle, None
        return
    rules = dict(puzzle["rules"])
    del rules["ghostFrigate"]
    clues = list(puzzle["caseClues"])
    for instruction in (
        "The Ghost Frigate: At the time of the murder, there was a ship at the crime scene that mysteriously "
        "vanished into thin air. To solve this case, you'll need to find the exact location of this 3×2 Frigate. "
        "It counts as an area like a normal ship.",
        "Ghost Frigate: Find its exact position: It was entirely on water, it cannot overlap the boulders, "
        "and it cannot be rotated.",
    ):
        match = next((c for c in clues if " ".join(c.split()).replace("’", "'").lower() == instruction.lower()), None)
        if not match:
            raise Unsupported("Check the Ghost Frigate instructions on both pages.")
        clues.remove(match)
    base = {**puzzle, "rules": rules, "caseClues": clues}
    board = load_board(base)
    water = {cell for cell in board.cells if board.room_of[cell] in board.water} - board.objs.get("boulder", set())
    for r, c in sorted(water):
        deck = [(r+i, c+j) for i in range(2) for j in range(3)]
        if not water.issuperset(deck):
            continue
        ship = {"id": "ghost-frigate", "name": "Ghost Frigate", "type": "frigate", "orientation": "horizontal",
                "cells": [f"{row},{col}" for row, col in deck]}
        yield {**base, "ships": [*puzzle.get("ships", []), ship]}, ship["cells"][0]


def solve_puzzle(puzzle, seconds=3):
    deadline = time.monotonic() + seconds
    try:
        first = None
        variants = (option for dock in dock_variants(puzzle) for parrot in parrot_variants(dock)
                    for option in ghost_variants(parrot))
        for variant, (candidate, anchor) in enumerate(variants):
            model = compile_clues(candidate)
            for placed, outlaws in model.solutions(deadline):
                if first is not None and first != (variant, placed, outlaws, anchor):
                    return {"status": "multiple"}
                first = variant, placed, outlaws, anchor
        if first is None:
            return {"status": "impossible"}
        _, placed, outlaws, anchor = first
        signature = "|".join(sorted(f"{name}@{r},{c}" for name, (r, c) in placed.items()))
        signature += "|outlaws=" + ",".join(sorted(outlaws))
        if anchor is not None:
            signature += "|ghostFrigate=" + anchor
        return {"status": "unique", "answerHash": hashlib.sha256(signature.encode()).hexdigest()}
    except TimeoutError:
        return {"status": "timeout"}
    except (KeyError, ValueError, TypeError, AssertionError) as e:
        return {"status": "unsupported", "reason": str(e)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("puzzle", type=Path)
    args = parser.parse_args()
    print(json.dumps(solve_puzzle(json.loads(args.puzzle.read_text())), indent=2))
