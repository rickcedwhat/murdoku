"""Run from the repository root with python3 -B async-pipeline/tools/test_board_geometry.py."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

import authoring_pipeline as pipeline
import board_geometry as detector
import people_capture


REFERENCE_ROOT = Path(os.environ.get("MURDOKU_REFERENCE_ROOT", pipeline.ROOT))
FIXTURES = REFERENCE_ROOT / "async-pipeline" / "fixtures"
SALOON = FIXTURES / "case29" / "START"
REFERENCE = next(iter(sorted((REFERENCE_ROOT / "local-cases").glob("29-*.json"))), None)

requires_photos = unittest.skipUnless(
    (SALOON / "START_people.jpg").is_file() and (SALOON / "START_page.jpg").is_file()
    and REFERENCE is not None and REFERENCE.is_file(), "Optional private case 29 photos and reference absent",
)


def expected_edges(puzzle):
    """Independent oracle from the authored room membership, ignoring room names."""
    owner = {tuple(map(int, key.split(","))): i
             for i, room in enumerate(puzzle["rooms"]) for key in room["cells"]}
    rows, cols = puzzle["rows"], puzzle["cols"]
    assert len(owner) == rows * cols
    return {("H", r, c) for r in range(1, rows) for c in range(cols)
            if owner[r-1, c] != owner[r, c]} | {
        ("V", r, c) for r in range(rows) for c in range(1, cols)
        if owner[r, c-1] != owner[r, c]}


class PeopleCaptureTest(unittest.TestCase):
    @requires_photos
    def test_waits_through_board_blank_and_defocus(self):
        people = cv2.imread(str(SALOON / "START_people.jpg"))
        for image in (cv2.imread(str(SALOON / "START_page.jpg")), np.zeros_like(people),
                      cv2.GaussianBlur(people, (31, 31), 8)):
            self.assertTrue(people_capture.analyze(image)["issue"])

    @requires_photos
    def test_people_at_quarter_turns(self):
        people = cv2.imread(str(SALOON / "START_people.jpg"))
        for k in range(4):
            with self.subTest(turns=k):
                result = people_capture.analyze(np.rot90(people, k).copy())
                self.assertIsNone(result["issue"])
                self.assertEqual(result["sideways"], bool(k % 2))
                self.assertEqual(len(result["signature"]), 32*32)
                self.assertGreater(result["quality"], 0)
                self.assertTrue(json.dumps(result))

    @requires_photos
    def test_wide_camera_with_handheld_tilt(self):
        photo = cv2.imread(str(SALOON / "START_people.jpg"))
        page = cv2.rotate(photo, cv2.ROTATE_90_COUNTERCLOCKWISE)
        wide = np.full((1080, 1920, 3), 55, np.uint8)
        wide[90:990, 218:1702] = cv2.resize(page, (1484, 900))
        for angle in (-8, 7):
            with self.subTest(angle=angle):
                matrix = cv2.getRotationMatrix2D((960, 540), angle, .95)
                frame = cv2.warpAffine(wide, matrix, (1920, 1080))
                result = people_capture.analyze(frame)
                self.assertIsNone(result["issue"])
                self.assertTrue(result["sideways"])

    def test_other_available_fixture_photos(self):
        for case in (26, 27, 28):
            folder = FIXTURES / f"case{case}" / "START"
            if not (folder / "START_people_page.jpg").exists():
                continue
            with self.subTest(case=case):
                people = cv2.imread(str(folder / "START_people_page.jpg"))
                board = cv2.imread(str(folder / "START_page.jpg"))
                self.assertTrue(people_capture.analyze(board)["issue"])
                self.assertIsNone(people_capture.analyze(people)["issue"])


class BoardGeometryTest(unittest.TestCase):
    def verify_page(self, image, reference):
        scan = detector.analyze(image)
        self.assertIsInstance(scan, detector.Scan, str(scan) if isinstance(scan, dict) else "")
        result = scan.result
        puzzle = json.loads(reference.read_text())
        self.assertEqual((result["rows"], result["cols"]), (puzzle["rows"], puzzle["cols"]))
        self.assertEqual(set(result["walls"]), expected_edges(puzzle))
        self.assertCountEqual([set(room) for room in result["rooms"]],
                              [set(room["cells"]) for room in puzzle["rooms"]])
        self.assertEqual(scan.diagram.shape, scan.color.shape)
        self.assertEqual(len(result["outlines"]), 2)
        self.assertTrue(json.dumps(scan.preview()))
        return result

    @requires_photos
    def test_all_rotations(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        for k in range(4):
            with self.subTest(rotation=k):
                result = self.verify_page(np.rot90(page, k).copy(), REFERENCE)
                self.assertEqual(result["uncertain"], [])
                self.assertEqual(result["rotation"], k)

    @requires_photos
    def test_preview_can_orient_before_the_diagram_is_readable(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        small = cv2.resize(page, (420, 560))
        guidance = detector.analyze(cv2.rotate(small, cv2.ROTATE_90_COUNTERCLOCKWISE))
        self.assertTrue(guidance["issue"])
        self.assertEqual(guidance["rotation"], 1)
        self.assertEqual(len(guidance["outlines"]), 2)

    @requires_photos
    def test_readable_low_contrast_and_soft_frames_preserve_the_grid(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        faded = cv2.addWeighted(page, .5, page, 0, 70)
        soft = cv2.GaussianBlur(page, (0, 0), .8)
        for sample in (faded, soft):
            with self.subTest(sample="faded" if sample is faded else "soft"):
                result = self.verify_page(cv2.rotate(sample, cv2.ROTATE_90_COUNTERCLOCKWISE), REFERENCE)
                self.assertEqual(result["bars"], [])
                self.assertEqual(result["rotation"], 1)

    @requires_photos
    def test_indistinct_rulings_still_block_capture_with_specific_guidance(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        result = detector.analyze(cv2.GaussianBlur(page, (0, 0), 1.25))
        self.assertEqual(len(result["outlines"]), 2)
        self.assertIn("diagram", result["issue"])

    @requires_photos
    def test_unclear_boundaries_prompt_for_diagram_visibility(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        with patch.object(detector, "reconcile", return_value={"uncertain": [{}] * 30}):
            result = detector.analyze(page)
        self.assertEqual(len(result["outlines"]), 2)
        self.assertIn("diagram", result["issue"])
        self.assertNotIn("hold still", result["issue"].lower())

    @requires_photos
    def test_upright_page_in_wide_camera(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        if page.shape[0] < page.shape[1]:
            page = cv2.rotate(page, cv2.ROTATE_90_CLOCKWISE)
        page = cv2.resize(page, (810, 1080))
        wide = cv2.copyMakeBorder(page, 0, 0, 555, 555, cv2.BORDER_CONSTANT, value=(65, 65, 65))
        self.verify_page(wide, REFERENCE)

    def test_other_available_fixture_photos(self):
        for case in (26, 27, 28):
            photo = FIXTURES / f"case{case}" / "START" / "START_page.jpg"
            ref = next((REFERENCE_ROOT / "local-cases").glob(f"{case}-*.json"), None)
            with self.subTest(case=case):
                if not photo.exists() or ref is None:
                    self.skipTest("Optional photo or authored reference absent")
                result = self.verify_page(cv2.imread(str(photo)), ref)
                if case == 28:
                    # Browser downsampling makes chair outlines touch nearby
                    # edges. These contacts should not be detected as doors.
                    frame = np.full((1080, 1920, 3), 52, np.uint8)
                    frame[54:1026, 595:1324] = cv2.resize(cv2.imread(str(photo)), (729, 972))
                    jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 94])[1]
                    small = self.verify_page(cv2.imdecode(jpeg, cv2.IMREAD_COLOR), ref)
                    self.assertEqual(small["bars"], result["bars"])
                    self.assertEqual(len(result["bars"]), 6)
                    self.assertTrue(set(result["bars"]) <= set(result["walls"]))

    @requires_photos
    def test_unusable_frames_return_guidance(self):
        page = cv2.imread(str(SALOON / "START_page.jpg"))
        for image in (np.zeros_like(page), cv2.imread(str(SALOON / "START_people.jpg")),
                      page[:3*len(page)//4], cv2.GaussianBlur(page, (51, 51), 20)):
            self.assertTrue(detector.analyze(image)["issue"])
        with self.assertRaises(ValueError):
            detector.scan_bytes(b"not an image")

    def test_map_disagreement_does_not_override_diagram(self):
        wall = {("V", i, 1): 2 for i in range(4)}
        result = detector.reconcile(4, 4, wall, 1.3, set(), set())
        self.assertEqual(len(result["rooms"]), 2)
        self.assertEqual(result["uncertain"], [])
        wall["V", 1, 1] = 0
        result = detector.reconcile(4, 4, wall, 1.3, set(), set(wall))
        self.assertIn(("V", 1, 1), [u["edge"] for u in result["uncertain"]])

    def test_identified_case_retains_water_and_local_portraits(self):
        portrait = "/people/32-the-great-plains/bran.jpg"
        puzzle = pipeline.to_companion("test", {"rows": 1, "cols": 2}, {
            "title": "Test",
            "room_labels": [{"name": "Lake", "cells": ["0,0"], "terrain": "water"},
                            {"name": "Shack", "cells": ["0,1"]}],
            "suspects": [{"name": "Bran", "portrait": portrait},
                         {"name": "Other", "portrait": "/people/../other.jpg"}],
        })
        self.assertEqual(puzzle["rooms"][0]["terrain"], "water")
        self.assertNotIn("terrain", puzzle["rooms"][1])
        self.assertEqual(puzzle["suspects"][0]["portrait"], portrait)
        self.assertNotIn("portrait", puzzle["suspects"][1])

    @requires_photos
    def test_create_and_retry_without_crops(self):
        board = (SALOON / "START_page.jpg").read_bytes()
        people = (SALOON / "START_people.jpg").read_bytes()
        with tempfile.TemporaryDirectory() as folder, patch.object(pipeline, "RUNS", Path(folder)), \
                patch.object(pipeline, "attach_assets", lambda puzzle, _: puzzle), \
                patch("authoring_agent.try_harness", return_value=False) as harness:
            scan = detector.scan_bytes(board)
            self.assertFalse(list(Path(folder).iterdir()))
            for uncertain in (False, True):
                with self.subTest(uncertain=uncertain):
                    if uncertain:
                        scan.result["uncertain"] = [{"edge": ["H", 1, 0], "reason": "Faint line"}]
                    case = pipeline.create_case(board, people, None, "", "board.jpg", "people.jpg", camera=True)
                    run = pipeline.case_dir(case)
                    pipeline.process_case(case, scan)
                    stage = "rooms" if uncertain else "identify"
                    status = pipeline.public_case(case)
                    self.assertEqual(status["stage"], stage, status.get("error"))
                    self.assertCountEqual(status["geometry"]["rooms"], scan.result["rooms"])
                    with self.assertRaises(ValueError):
                        pipeline.accept_case(case)
                    self.assertEqual(status["artifacts"]["puzzle"], not uncertain)
                    self.assertEqual(status["artifacts"]["thr"], False)
                    self.assertTrue(status["artifacts"]["diagram"] and status["artifacts"]["map"])
                    self.assertEqual(pipeline.read_json(run / "agent_request.json")["kind"], stage)
                    harness.assert_called_with(case)
                    if not uncertain:
                        pipeline.process_case(case)
                        self.assertEqual(pipeline.public_case(case)["stage"], "identify")
                    else:
                        rooms = pipeline.read_json(run / "rooms.json")
                        pipeline.write_json(run / "rooms_lock.json", {"rooms": rooms["rooms"]})
                        pipeline.apply_rooms_lock(case)
                        self.assertEqual(pipeline.public_case(case)["stage"], "identify")
                    # The camera handoff can pass through the normal result
                    # converter without launching an agent or touching a library.
                    result = pipeline.read_json(run / "rooms_lock_applied.json")
                    result.update(title="Test case", suspects=[{"name": "V", "isVictim": True}])
                    pipeline.write_json(run / "agent_result.json", result)
                    pipeline.apply_agent_result(case)
                    finished = pipeline.public_case(case)
                    self.assertEqual(finished["status"], "review")
                    self.assertEqual(len(finished["puzzle"]["rooms"]), 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
