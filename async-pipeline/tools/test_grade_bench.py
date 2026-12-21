"""Check board coverage on a full page and on a diagram inset."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from grade_bench import grade_case


class BoardCoverageTest(unittest.TestCase):
    def grade(self, crop, panel=None):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "START").mkdir()
            cv2.imwrite(str(case / "START" / "START_page.jpg"), np.full((800, 600), 255, np.uint8))
            step = case / "step1_warp"
            step.mkdir()
            handoff = {"rows": 6, "cols": 6, "paper_xywh": [0, 0, 600, 800],
                       "crop_meta": {"coarse_crop_xywh": crop}}
            (step / "grid_handoff_warp.json").write_text(json.dumps(handoff))
            cfg = {"rows": 6, "cols": 6, "schematic_xywh": panel}
            with patch("grade_bench._case_config", return_value=cfg):
                return grade_case(case, 1)

    def test_inset_uses_panel_coordinates(self):
        panel = [215, 500, 240, 240]
        self.assertEqual(self.grade(panel, panel)["verdict"], "PASS")
        self.assertEqual(self.grade([215, 60, 240, 240], panel)["first_fail"], "1.3")
        self.assertEqual(self.grade([215, 500, 65, 240], panel)["first_fail"], "1.3")

    def test_single_panel_still_checks_page_coverage(self):
        self.assertEqual(self.grade([10, 50, 565, 620])["verdict"], "PASS")
        self.assertEqual(self.grade([0, 50, 120, 120])["first_fail"], "1.3")


if __name__ == "__main__":
    unittest.main()
