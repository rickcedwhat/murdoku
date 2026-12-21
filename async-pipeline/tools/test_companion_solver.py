"""Run with python3 -B async-pipeline/tools/test_companion_solver.py."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import authoring_pipeline as pipeline
from solve.companion import compile_clues, ghost_variants, solve_puzzle


def sample():
    return {
        "title": "Small town",
        "room_labels": [
            {"name": "Den", "cells": ["0,0", "0,1", "1,0", "1,1"]},
            {"name": "Park", "cells": ["0,2", "1,2", "2,0", "2,1", "2,2"]},
        ],
        "objects": [{"kind": "chair", "cells": ["0,0"]}],
        "suspects": [
            {"name": "Abe", "clue": "He was sitting in a chair."},
            {"name": "Bo", "clue": "He was exactly one row south of the outlaw."},
            {"name": "Vee", "clue": "Not an outlaw. She was alone with the murderer.", "isVictim": True},
        ],
        "caseClues": ["There is 1 outlaw.", "The outlaw was a man."],
    }


def puzzle():
    return pipeline.to_companion("sample", {"rows": 3, "cols": 3}, sample())


def island():
    # The chapter's worked example. The deck occupies the last two cells of row 1.
    return {
        "title": "Piracy tutorial",
        "room_labels": [
            {"name": "Beach", "cells": ["0,0", "0,1", "1,0", "2,0", "2,2", "3,0", "3,1", "3,2"]},
            {"name": "Water", "cells": ["1,1", "1,2", "1,3", "2,1", "2,3", "3,3"]},
            {"name": "Sloop", "cells": ["0,2", "0,3"]},
        ],
        "objects": [{"kind": kind, "cell": key} for kind, key in
                    [("chest", "0,0"), ("rope", "0,3"), ("boulder", "2,3"), ("boulder", "3,0")]],
        "suspects": [
            {"name": "Alan", "clue": "He was alone."},
            {"name": "Blanche", "clue": "She was beside the chest."},
            {"name": "Conrad", "clue": "He was in the fourth column."},
            {"name": "Vicks", "clue": "He was alone with the murderer.", "isVictim": True},
        ],
    }


def convert_island(agent):
    return pipeline.to_companion("island", {"rows": 4, "cols": 4}, agent)


class SolverTest(unittest.TestCase):
    def test_hidden_frigate_is_an_area_and_part_of_the_solution(self):
        agent = sample()
        agent["ghostFrigate"] = True
        agent["room_labels"] = [{"name": "Water", "cells": [f"{r},{c}" for r in range(3) for c in range(3)]}]
        agent["caseClues"] = [
            "The Ghost Frigate: At the time of the murder, there was a ship at the crime scene that mysteriously "
            "vanished into thin air. To solve this case, you’ll need to find the exact location of this 3×2 Frigate. "
            "It counts as an area like a normal ship.",
            "Ghost Frigate: Find its exact position: It was entirely on water, it cannot overlap the boulders, "
            "and it cannot be rotated.",
        ]
        agent["suspects"][0]["clue"] = "He was in a chair. He was on the Ghost Frigate. He was not alone."
        agent["suspects"][1]["clue"] = "He was in the bottom row. He was not on the Ghost Frigate. He was on the same diagonal as Abe."
        p = pipeline.to_companion("ghost", {"rows": 3, "cols": 3}, agent)
        self.assertEqual([a for _, a in ghost_variants(p)], ["0,0", "1,0"])
        signature = b"abe@0,0|bo@2,2|vee@1,1|outlaws=|ghostFrigate=0,0"
        self.assertEqual(solve_puzzle(p), {"status": "unique", "answerHash": hashlib.sha256(signature).hexdigest()})
        self.assertEqual(p["ships"], [])
        p["suspects"][0]["clue"] = "He was in a chair."
        p["suspects"][1]["clue"] = "He was in the bottom row. He was on the same diagonal as Abe."
        # Both horizontal positions now fit the same people. Neither may be certified.
        self.assertEqual(solve_puzzle(p), {"status": "multiple"})
        p["objects"].append({"kindId": "boulder", "cell": "2,0"})
        p["objectKinds"].append({"id": "boulder", "canOccupy": False})
        self.assertEqual([a for _, a in ghost_variants(p)], ["0,0"])
        p["caseClues"].pop()
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")

    def test_grid_corners_exclude_obstructions_and_area_corners(self):
        p = convert_island(island())
        p["suspects"][0]["clue"] = "He was in a corner of the grid."
        model = compile_clues(p)
        # Three corners have furniture. The Sloop's free corner is not a grid corner.
        self.assertEqual(model.domains["alan"], model.mask([(3, 3)]))

    def test_parrot_repeats_whole_suspect_clue_without_revealing_it(self):
        agent = sample()
        agent["objects"].extend([{"kind": "chair", "cell": c} for c in ("1,2", "2,2")])
        agent["suspects"][0]["clue"] = "He was sitting in a chair. He was in a corner of the grid."
        marker = "Squawk! (The parrot repeats another suspect’s clue for Bo.)"
        agent["suspects"][1]["clue"] = marker
        agent["suspects"][2]["clue"] = "She was one row south of Abe. She was alone with the murderer."
        agent["caseClues"] = [
            "Bo’s parrot: One suspect’s clue, repeated by the parrot and applied to Bo, "
            "will lead to a valid solution. To solve the case, determine which clue it is."
        ]
        p = pipeline.to_companion("parrot", {"rows": 3, "cols": 3}, agent)
        signature = b"abe@0,0|bo@2,2|vee@1,1|outlaws="
        self.assertEqual(solve_puzzle(p), {"status": "unique", "answerHash": hashlib.sha256(signature).hexdigest()})
        self.assertEqual(p["suspects"][1]["clue"], marker)
        self.assertEqual(p["caseClues"], agent["caseClues"])
        p["caseClues"].append("A second special rule.")
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")
        p["caseClues"] = []
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")

    def test_piracy_tutorial_with_ship_label_or_explicit_overlay(self):
        signature = b"alan@0,2|blanche@1,0|conrad@3,3|vicks@2,1|outlaws="
        agent = island()
        p = convert_island(agent)
        self.assertEqual(p["ships"][0]["orientation"], "horizontal")
        self.assertEqual(solve_puzzle(p), {"status": "unique", "answerHash": hashlib.sha256(signature).hexdigest()})
        deck = agent["room_labels"].pop()["cells"]
        agent["room_labels"][1]["cells"].extend(deck)
        agent["ships"] = [{"type": "sloop", "cells": deck}]
        self.assertEqual(convert_island(agent), p)
        agent["ships"][0]["cells"] = ["0,2", "1,3"]
        with self.assertRaisesRegex(ValueError, "rectangle"):
            convert_island(agent)

    def test_named_deck_retains_printed_label_when_scanned_twice(self):
        agent = island()
        agent["room_labels"][2]["name"] = "SLOOP A"
        agent["ships"] = [{"type": "sloop", "cells": [[0, 2], [0, 3]]}]
        agent["suspects"][0]["clue"] = "He was on Sloop A."
        p = convert_island(agent)
        self.assertEqual(len(p["ships"]), 1)
        self.assertEqual(p["ships"][0]["name"], "SLOOP A")
        model = compile_clues(p)
        self.assertEqual(model.domains["alan"], model.mask([(0, 2)]))

    def test_all_deck_sizes_and_orientations(self):
        for kind, rows, cols in [("sloop", 1, 2), ("frigate", 2, 3), ("galleon", 3, 4)]:
            for orientation, h, w in [("horizontal", rows, cols), ("vertical", cols, rows)]:
                cells = [f"{r},{c}" for r in range(h) for c in range(w)]
                agent = island()
                agent["room_labels"] = [{"name": "Water", "cells": [f"{r},{c}" for r in range(4) for c in range(4)]}]
                agent["ships"] = [{"type": kind, "cells": cells}]
                p = convert_island(agent)
                self.assertEqual(p["ships"][0]["orientation"], orientation)
                self.assertEqual(len(compile_clues(p).board.rooms[kind]), rows * cols)

    def test_area_clues_and_deck_furniture(self):
        p = convert_island(island())
        for location, area_names in [("at sea", {"sloop", "water"}), ("in the Water", {"water"}),
                                     ("on land", {"beach"}), ("on a ship", {"sloop"}),
                                     ("on the Sloop", {"sloop"}), ("beside the rope", {"sloop"})]:
            p["suspects"][0]["clue"] = "He was " + location + "."
            model = compile_clues(p)
            self.assertEqual(model.domains["alan"], sum(model.room_mask[r] for r in area_names))
        p["ships"] *= 2
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")

    def test_disconnected_water_and_separate_decks_of_same_type(self):
        agent = island()
        agent["ships"] = [{"type": "sloop", "cells": ["1,3", "2,3"]}]
        agent["room_labels"][1]["cells"].remove("3,3")
        agent["room_labels"].append({"name": "Water", "cells": ["3,3"]})
        agent["objects"] += [{"kind": "hammock", "cells": ["1,1", "1,2"], "occupyable": False},
                             {"kind": "raft", "cell": "3,3"}, {"kind": "shark", "cell": "2,1", "occupyable": True}]
        p = convert_island(agent)
        self.assertEqual(p["ships"][0]["orientation"], "vertical")
        hammocks = [obj for obj in p["objects"] if obj["kindId"] == "hammock"]
        self.assertEqual([(h["cell"], h["bedDirection"]) for h in hammocks], [("1,1", "E")])
        board = compile_clues(p).board
        self.assertEqual(board.room_of[3, 3], board.room_of[1, 1])
        self.assertNotEqual(board.room_of[0, 3], board.room_of[1, 3])
        self.assertEqual(board.objs["hammock"], {(1, 1), (1, 2)})
        self.assertEqual(board.occupy, {"hammock", "raft"})

    def test_someone_on_a_raft_requires_an_occupant_at_the_exact_offset(self):
        agent = island()
        agent["suspects"][2]["clue"] += " Someone was on a raft exactly one row north of him."
        raft = {"kind": "raft", "cell": "2,1"}
        agent["objects"].append(raft)
        self.assertEqual(solve_puzzle(convert_island(agent)), solve_puzzle(convert_island(island())))
        for cell in ("2,2", "1,0"):  # empty in the right row, occupied in the wrong row
            raft["cell"] = cell
            self.assertEqual(solve_puzzle(convert_island(agent))["status"], "impossible")

    def test_only_person_on_a_pool_of_blood(self):
        agent = island()
        agent["objects"] += [{"kind": "blood", "cell": cell} for cell in ("0,2", "1,1")]
        agent["suspects"][0]["clue"] = "He was the only person on a pool of blood."
        model = compile_clues(convert_island(agent))
        pools = model.mask([(0, 2), (1, 1)])
        self.assertEqual(bin(pools).count("1"), 2)
        self.assertEqual(model.domains["alan"], pools)
        self.assertFalse(model.domains["vicks"] & pools)

    def test_each_ship_has_its_own_bottom_row_even_if_blocked(self):
        agent = island()
        agent["ships"] = [{"type": "sloop", "name": "Merchant Ship", "cells": ["1,3", "2,3"]}]
        agent["suspects"][0]["clue"] = "He was in the bottom row of a ship."
        for cells in ([(0, 2)], [(0, 2), (2, 3)]):
            model = compile_clues(convert_island(agent))
            self.assertEqual(model.domains["alan"], model.mask(cells))
            agent["objects"] = [o for o in agent["objects"] if o["cell"] != "2,3"]

    def test_an_island_matches_both_islands_but_not_other_land(self):
        agent = island()
        for name, cell in [("North Island", "0,1"), ("South Island", "3,2")]:
            agent["room_labels"][0]["cells"].remove(cell)
            agent["room_labels"].append({"name": name, "cells": [cell]})
        agent["suspects"][0]["clue"] = "He was on an island."
        model = compile_clues(convert_island(agent))
        self.assertEqual(model.domains["alan"], model.mask([(0, 1), (3, 2)]))

    def test_unknown_docks_try_both_orders_without_revealing_names(self):
        agent = sample()
        for i, room in enumerate(agent["room_labels"], 1):
            room["name"] = f"Unknown {i}"
        agent["caseClues"] = [
            "Unidentified docks: The pirates will not reveal which dock is which. "
            "To solve this murder, find out which is the Copper Dock and which is the Old Dock."
        ]
        agent["suspects"][0]["clue"] = "He was on the Old Dock, on a chair."
        agent["suspects"][1]["clue"] = "He was exactly one row south of someone on the Old Dock."
        agent["suspects"][2]["clue"] = "She was in the last row. She was alone with the murderer."
        p = pipeline.to_companion("docks", {"rows": 3, "cols": 3}, agent)
        result = solve_puzzle(p)
        self.assertEqual(result["status"], "unique")
        self.assertEqual([r["name"] for r in p["rooms"]], ["Unknown 1", "Unknown 2"])
        p["rooms"].reverse()
        self.assertEqual(solve_puzzle(p), result)
        # The same placements can be valid for two different dock assignments.
        p["suspects"][0]["clue"] = "He was sitting in a chair."
        p["suspects"][1]["clue"] = "He was exactly one row south of Abe."
        self.assertEqual(solve_puzzle(p), {"status": "multiple"})
        p["caseClues"] = []
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")

    def test_opposite_sea_land_and_hammock_exclusion(self):
        agent = island()
        agent["objects"].append({"kind": "hammock", "cells": ["1,1", "1,2"]})
        agent["suspects"][0]["clue"] = "He was in the top row."
        agent["suspects"][1]["clue"] = "Either she or Alan was at sea; the other was on land."
        agent["suspects"][2]["clue"] = "He was not on a hammock."
        p = convert_island(agent)
        model = compile_clues(p)
        self.assertEqual(model.domains["alan"], model.mask([(0, 1), (0, 2)]))
        self.assertFalse(model.domains["conrad"] & model.mask([(1, 1), (1, 2)]))
        other, allowed = model.links["alan"][0]
        self.assertEqual(other, "blanche")
        for start, opposite, same in [((0, 2), (1, 0), (1, 1)), ((0, 1), (1, 2), (1, 0))]:
            choices = allowed[model.cells.index(start)]
            self.assertTrue(choices & model.mask([opposite]))
            self.assertFalse(choices & model.mask([same]))
        p["objects"][-1]["bedDirection"] = "W"
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")

    def test_unique_result_and_accepted_copy(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pipeline, "RUNS", Path(tmp) / "runs"), \
                patch.object(pipeline, "LIBRARY", Path(tmp) / "accepted"), \
                patch.object(pipeline, "attach_assets", lambda p, *args: p):
            folder = pipeline.case_dir("sample")
            pipeline.write_json(folder / "geometry.json", {"rows": 3, "cols": 3})
            pipeline.write_json(folder / "agent_result.json", sample())
            pipeline.apply_agent_result("sample")
            self.assertEqual(pipeline.public_case("sample")["solveStatus"], "unique")
            pipeline.accept_case("sample")
            # Same digest as the TypeScript checker, with no raw placements saved.
            self.assertEqual(pipeline.library_cases()[0]["answerHash"],
                             "e01a2a43d1aaee043c78a24fea73f2f7cebc4b6fe13ceb2dfafe577ad7fc4321")
            path = pipeline.LIBRARY / "sample.json"
            stored = pipeline.read_json(path)
            self.assertNotIn("answerHash", stored)
            stored["objects"][0]["cell"] = "1,0"
            pipeline.write_json(path, stored)
            self.assertNotIn("answerHash", pipeline.library_cases()[0])

    def test_no_key_for_ambiguous_impossible_or_partial_search(self):
        p = puzzle()
        self.assertEqual(solve_puzzle(p, seconds=0), {"status": "timeout"})
        p["suspects"][1]["clue"] = "He was in the Park."
        self.assertEqual(solve_puzzle(p), {"status": "multiple"})
        p["suspects"][1]["clue"] = "He was in a chair."
        self.assertEqual(solve_puzzle(p), {"status": "impossible"})

    def test_same_placements_with_different_outlaws_are_ambiguous(self):
        p = puzzle()
        p["suspects"][1]["clue"] = "He was one row south of Abe."
        self.assertEqual(solve_puzzle(p), {"status": "multiple"})

    def test_unsupported_clause_or_marker_does_not_certify(self):
        p = puzzle()
        p["suspects"][0]["clue"] += " There is a new rule."
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")
        p = puzzle()
        p["cellMarkers"] = [{"kind": "ra", "cell": "0,0"}]
        self.assertEqual(solve_puzzle(p)["status"], "unsupported")

    def test_outlaw_in_my_area_is_someone_else(self):
        p = puzzle()
        p["suspects"][0]["clue"] += " There was an outlaw beside a basket in his area."
        p["objects"].append({"kindId": "basket", "cell": "0,1"})
        p["objectKinds"].append({"id": "basket", "canOccupy": False})
        self.assertEqual(solve_puzzle(p), {"status": "impossible"})

    def test_only_beside_excludes_other_people_and_respects_walls(self):
        p = puzzle()
        p["objectKinds"].append({"id": "campfire", "canOccupy": False})
        p["objects"].append({"kindId": "campfire", "cell": "1,1"})
        p["suspects"][0]["clue"] = "He was the only person beside the fire."
        model = compile_clues(p)
        self.assertEqual(model.domains["abe"], model.mask([(0, 1), (1, 0)]))
        self.assertFalse(model.domains["bo"] & model.domains["abe"])

    def test_direction_and_gendered_room_count(self):
        p = puzzle()
        p["rooms"][1]["name"] = "West Plains"
        p["suspects"][0]["clue"] += " He was northwest of Vee."
        p["suspects"][2]["clue"] += " She was alone with a man in one of the Plains."
        self.assertEqual(solve_puzzle(p)["status"], "unique")
        p["suspects"][1]["clue"] = "She was exactly one row south of the outlaw."
        self.assertEqual(solve_puzzle(p), {"status": "impossible"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
