"""Manual AI uses local photos and ordinary text, with no agent or network."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

import authoring_agent
import authoring_pipeline as pipeline
import manual_ai


class ManualAiTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        for field, value in (("ROOT", root), ("RUNS", root / "runs"), ("LIBRARY", root / "library"),
                             ("attach_assets", lambda puzzle, *args: puzzle)):
            mock = patch.object(pipeline, field, value)
            mock.start()
            self.addCleanup(mock.stop)
        photo = cv2.imencode(".jpg", np.full((150, 120, 3), 128, np.uint8))[1].tobytes()
        self.case = pipeline.create_case(photo, photo, photo, "", "b.jpg", "p.jpg", camera=True, manual=True)
        self.folder = pipeline.case_dir(self.case)
        for image in ("map_labeled.jpg", "diagram_labeled.jpg", "diagram_aligned.jpg"):
            (self.folder / image).write_bytes(photo)
        self.geometry = {
            "rows": 3, "cols": 3, "rooms": [
                {"cells": ["0,0", "0,1", "1,0", "1,1"]},
                {"cells": ["0,2", "1,2", "2,0", "2,1", "2,2"]}],
            "uncertain": [{"edge": ["V", 1, 2]}],
        }
        pipeline.write_json(self.folder / "geometry.json", self.geometry)
        pipeline.update_status(self.case, status="needs_agent", stage="rooms")
        self.reply = {
            "request": self.case + "-1", "title": "Small town",
            "room_labels": [{"name": "Den"}, {"name": "Park"}],
            "objects": [{"kind": "chair", "cells": ["0,0"]}],
            "suspects": [
                {"name": "Abe", "clue": "He was sitting in a chair.", "portraitBox": [0, 10, 250, 260]},
                {"name": "Bo", "clue": "He was exactly one row south of the outlaw.", "portrait": "/people/other.jpg"},
                {"name": "Vee", "clue": "Not an outlaw. She was alone with the murderer.", "isVictim": True},
            ],
            "caseClues": ["There is 1 outlaw.", "The outlaw was a man."],
        }

    def stub(self, program):
        import os
        import sys
        cli = self.folder / "codex"
        cli.write_text(f"#!{sys.executable}\nimport sys, pathlib, time\n" + program)
        cli.chmod(0o700)
        env = patch.dict(os.environ, PATH=str(self.folder) + os.pathsep + os.environ["PATH"],
                         MURDOKU_AGENT_TIMEOUT="1", MURDOKU_AGENT_CMD="")
        env.start()
        self.addCleanup(env.stop)
        pipeline.update_status(self.case, manual=False, agent="codex", harness=None)

    def test_read_only_scan(self):
        self.stub(f"""
args = sys.argv
assert args[1] == 'exec' and args[args.index('--sandbox')+1] == 'read-only'
assert '--ephemeral' in args and args[-1] == '-'
assert {self.reply["request"]!r} in sys.stdin.read()
assert pathlib.Path(args[args.index('--image')+1]).read_bytes().startswith(bytes([255,216]))
assert not pathlib.Path('board.jpg').exists()
pathlib.Path(args[args.index('--output-last-message')+1]).write_text({json.dumps(self.reply)!r})
""")
        self.assertTrue(authoring_agent.try_harness(self.case))
        status = pipeline.public_case(self.case)
        self.assertEqual(status["status"], "review")
        self.assertFalse(status["manual"])
        self.assertEqual(status["solveStatus"], "unique")

    def test_fallback_reuses_pages(self):
        for program, message in [
            ("sys.stderr.write('not logged in SECRET'); sys.exit(1)", "Sign in"),
            ("sys.stderr.write('quota exceeded SECRET'); sys.exit(1)", "usage limit"),
            ("print('SECRET'); sys.exit(2)", "exited"),
            ("time.sleep(10)", "timed out"),
            ("pass", "incomplete"),
            ("pathlib.Path('reply.txt').write_text('{}')", "incomplete"),
        ]:
            with self.subTest(program=program):
                self.stub(program)
                self.assertFalse(authoring_agent.try_harness(self.case))
                status = pipeline.public_case(self.case)
                self.assertTrue(status["manual"])
                self.assertIn(message, status["message"])
                self.assertNotIn("SECRET", json.dumps(status))
                self.assertTrue(manual_ai.reference(self.case))
        manual_ai.apply_reply(self.case, json.dumps(self.reply))
        self.assertEqual(pipeline.public_case(self.case)["status"], "review")

    def test_override_and_missing_selection(self):
        command = """cat > prompt.txt && echo '{"rooms":[{"name":"Room"}]}' > "$MURDOKU_JOB/rooms_lock.json" """
        (self.folder / "agent_prompt.md").write_text("Choose rooms")
        with patch.dict("os.environ", MURDOKU_AGENT_CMD=command):
            self.assertEqual(authoring_agent.available_agents()[0], "custom")
            pipeline.update_status(self.case, manual=False, agent="missing")
            self.assertFalse(authoring_agent.try_harness(self.case))
            self.assertFalse((self.folder / "prompt.txt").exists())
            pipeline.update_status(self.case, manual=False, agent="custom", harness=None)
            self.assertTrue(authoring_agent.try_harness(self.case))
            self.assertIn("Choose rooms", (self.folder / "prompt.txt").read_text())
            self.assertNotIn(command, (self.folder / "status.json").read_text())

    def test_automatic_corrections_keep_the_last_result_without_local_paths(self):
        pipeline.update_status(self.case, manual=False)
        manual_ai.apply_reply(self.case, json.dumps(self.reply), automatic=True)
        pipeline.queue_review(self.case, "Rename Den to Office", None)
        self.reply["request"] = self.case + "-2"
        self.reply["room_labels"][0]["name"] = "Office"
        manual_ai.apply_reply(self.case, json.dumps(self.reply), automatic=True)
        pipeline.queue_review(self.case, "Move the chair", "0,1")
        prompt = manual_ai.prompt(self.case, automatic=True)
        self.assertIn(self.case + "-3", prompt)
        self.assertIn("Move the chair", prompt)
        self.assertIn('"name": "Office"', prompt)
        self.assertIn('"portraitBox": [0, 10, 250, 260]', prompt)
        self.assertNotIn("/people/", prompt)
        self.assertNotIn(self.case + "-2", prompt)

    def test_restart_preserves_completed_preview_and_allows_correction(self):
        self.stub("pass")
        manual_ai.apply_reply(self.case, json.dumps(self.reply), automatic=True)
        pipeline.update_status(self.case, agentRunning=True)
        pipeline.recover_interrupted()
        status = pipeline.public_case(self.case)
        self.assertEqual(status["status"], "review")
        self.assertFalse(status["manual"])
        self.assertFalse(status["agentRunning"])
        pipeline.queue_review(self.case, "Check the chair", None)
        self.reply["request"] = self.case + "-2"
        self.stub(f"pathlib.Path('reply.txt').write_text({json.dumps(self.reply)!r})")
        self.assertTrue(authoring_agent.try_harness(self.case))
        self.assertEqual(pipeline.public_case(self.case)["status"], "review")

    def test_restart_offers_manual_for_unfinished_scan(self):
        pipeline.update_status(self.case, agentRunning=True, manual=False)
        pipeline.recover_interrupted()
        status = pipeline.public_case(self.case)
        self.assertFalse(status["agentRunning"])
        self.assertTrue(status["manual"])
        self.assertIn(self.case, manual_ai.prompt(self.case))

    def test_accept_and_correction_cannot_both_claim_the_preview(self):
        manual_ai.apply_reply(self.case, json.dumps(self.reply))
        pipeline.update_status(self.case, manual=False)
        writing, started, release = Event(), Event(), Event()

        def pause_write(puzzle, folder):
            writing.set()
            self.assertTrue(release.wait(5))
            return puzzle

        def correct():
            started.set()
            return pipeline.queue_review(self.case, "Move chair", None)

        with patch.object(pipeline, "attach_assets", pause_write), ThreadPoolExecutor(2) as pool:
            accept = pool.submit(pipeline.accept_case, self.case)
            try:
                self.assertTrue(writing.wait(5))
                correction = pool.submit(correct)
                self.assertTrue(started.wait(5))
            finally:
                release.set()
            self.assertEqual(accept.result()["status"], "accepted")
            with self.assertRaises(ValueError):
                correction.result()
        self.assertFalse((self.folder / "review.json").exists())
        self.assertEqual(pipeline.public_case(self.case)["status"], "accepted")

    def test_correction_blocks_acceptance_of_the_previous_preview(self):
        manual_ai.apply_reply(self.case, json.dumps(self.reply))
        pipeline.update_status(self.case, manual=False)
        pipeline.queue_review(self.case, "Move chair", None)
        with self.assertRaises(ValueError):
            pipeline.accept_case(self.case)
        self.assertFalse((pipeline.LIBRARY / f"{self.case}.json").exists())
        self.assertEqual(pipeline.public_case(self.case)["status"], "needs_agent")

    def test_single_reply_through_correction_and_library(self):
        request = manual_ai.prompt(self.case)
        self.assertIn(self.reply["request"], request)
        self.assertIn('["V", 1, 2]', request)
        self.assertNotIn(str(self.folder), request)
        self.assertTrue(manual_ai.reference(self.case).startswith(b"\xff\xd8"))
        with patch.object(authoring_agent, "RUNS", pipeline.RUNS):
            self.assertEqual(authoring_agent.pending_jobs(), [])
        with patch("authoring_agent.harness_command") as command:
            self.assertFalse(authoring_agent.try_harness(self.case))
            command.assert_not_called()
        with self.assertRaises(ValueError):
            pipeline.accept_case(self.case)
        answer = json.dumps(self.reply)
        manual_ai.apply_reply(self.case, "```json\n" + answer + "\n```")
        status = pipeline.public_case(self.case)
        self.assertEqual(status["status"], "review")
        self.assertEqual(status["solveStatus"], "unique")
        suspects = status["puzzle"]["suspects"]
        self.assertNotIn("portrait", suspects[1])
        thumbnail = pipeline.ROOT / "public" / suspects[0]["portrait"].lstrip("/")
        self.assertEqual(cv2.imread(str(thumbnail)).shape[:2], (192, 192))
        self.assertFalse((self.folder / "agent_result.json").exists())
        pipeline.queue_review(self.case, "Check the chair", "0,0")
        self.assertIn("Check the chair", manual_ai.prompt(self.case))
        with self.assertRaisesRegex(ValueError, "current scan"):
            manual_ai.apply_reply(self.case, answer)
        self.reply["request"] = self.case + "-2"
        manual_ai.apply_reply(self.case, json.dumps(self.reply))
        pipeline.accept_case(self.case)
        self.assertTrue(pipeline.library_cases()[0]["answerHash"])
        with self.assertRaises(ValueError):
            manual_ai.apply_reply(self.case, json.dumps(self.reply))

    def test_reject_bad_input_without_advancing_or_modifying_the_scan(self):
        chair = self.reply["objects"][0]
        for bad in [
            "not JSON", "[]", '{"request": "unrelated"}',
            *[json.dumps({**self.reply, **change}) for change in [
                {"objects": [chair, chair]}, {"objects": [{"kind": "bed", "cells": ["0,0", "2,2"]}]},
                {"objects": [{"kind": "../other", "cells": ["0,0"]}]},
                {"objects": [{"kind": "chair", "cells": ["3,1"]}]},
                {"room_labels": [{"name": "Hall", "cells": ["0,0"]}]},
                {"ships": [{"type": "frigate", "cells": ["0,0"]}]},
                {"suspects": self.reply["suspects"][:2]},
                {"doors": [{"kind": "H", "r": -1, "c": 1}]},
                {"windows": [{"cell": "1,1", "side": "N"}]},
                {"suspects": [{**self.reply["suspects"][0], "portraitBox": [-5, 0, 10, 10]},
                              self.reply["suspects"][2]]},
            ]],
        ]:
            with self.subTest(reply=bad), self.assertRaises(ValueError):
                manual_ai.apply_reply(self.case, bad)
        self.assertEqual(pipeline.read_json(self.folder / "geometry.json"), self.geometry)
        self.assertFalse((self.folder / "puzzle.json").exists())
        self.assertEqual(pipeline.public_case(self.case)["status"], "needs_agent")

    def test_full_partition_and_grouped_objects(self):
        self.reply.update(room_labels=[{"name": "Hall", "cells": [f"{r},{c}" for r in range(3) for c in range(3)]}],
                          objects=[{"kind": "chair", "cells": ["0,0", "1,0"]}],
                          windows=[{"cell": "0,0", "side": "W"}])
        manual_ai.apply_reply(self.case, json.dumps(self.reply))
        puzzle = pipeline.public_case(self.case)["puzzle"]
        self.assertEqual(len(puzzle["rooms"]), 1)
        self.assertEqual([o["kindId"] for o in puzzle["objects"]], ["window", "chair", "chair"])

    def test_automatic_run_is_separate_and_falls_back_without_cli(self):
        pipeline.update_status(self.case, manual=False)
        with self.assertRaises(ValueError):
            manual_ai.apply_reply(self.case, json.dumps(self.reply))
        with patch("authoring_agent.harness_command", return_value=None):
            authoring_agent.try_harness(self.case)
        self.assertTrue(pipeline.public_case(self.case)["manual"])
        self.assertIn(self.case, manual_ai.prompt(self.case))


if __name__ == "__main__":
    unittest.main()
