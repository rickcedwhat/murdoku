#!/usr/bin/env python3
"""Hand pending authoring jobs to a local agent harness when one is available."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from authoring_pipeline import (  # noqa: E402
    RUNS,
    apply_agent_result,
    apply_rooms_lock,
    apply_thr_choice,
    case_dir,
    manual_mode,
    read_json,
    update_status,
)


def harness_command() -> list[str] | None:
    custom = os.environ.get("MURDOKU_AGENT_CMD", "").strip()
    if custom:
        return ["sh", "-c", custom]
    for name, args in (
        ("cursor-agent", ["cursor-agent", "-p"]),
        ("agent", ["agent", "-p"]),
        ("claude", ["claude", "-p"]),
        ("codex", ["codex", "exec"]),
    ):
        found = shutil.which(name)
        if found:
            return [found, *args[1:]]
    return None


def prompt_for(case_id: str) -> str:
    folder = case_dir(case_id)
    text = (folder / "agent_prompt.md").read_text() if (folder / "agent_prompt.md").exists() else ""
    return (
        text
        + "\n\nWrite only the JSON result file named in the prompt. "
        + "Do not change other cases.\n"
    )


def expected_result(case_id: str) -> Path:
    folder = case_dir(case_id)
    stage = read_json(folder / "status.json", {}).get("stage")
    if stage == "thr":
        return folder / "thr_choice.json"
    if stage == "rooms":
        return folder / "rooms_lock.json"
    return folder / "agent_result.json"


def try_harness(case_id: str) -> bool:
    folder = case_dir(case_id)
    status = read_json(folder / "status.json", {})
    stage = status.get("stage") or "identify"
    if status.get("manual"):
        return False
    command = harness_command()
    if status.get("camera") and (command is None or manual_mode(status)):
        update_status(case_id, manual=True, harness="none", message="Ready for a reply from your AI chat.")
        return False
    if command is None:
        if stage == "thr":
            update_status(
                case_id,
                harness="none",
                message="Pick the wall cutoff that best matches the printed diagram. The four options are on the desk.",
                stage="thr",
            )
        elif stage == "rooms":
            update_status(
                case_id,
                harness="none",
                message="Lock the room boundaries from the diagram and map. CV walls are only a hint.",
                stage="rooms",
            )
        else:
            update_status(
                case_id,
                harness="none",
                message="Grid measured and labeled. Waiting for identification of rooms, objects, and clues.",
                stage="identify",
            )
        return False
    if stage == "thr":
        message = "Local agent is choosing the wall cutoff."
    elif stage == "rooms":
        message = "Local agent is locking room boundaries."
    else:
        message = "Local agent is identifying the case."
    update_status(case_id, harness=" ".join(command), message=message, stage=stage)
    env = {**os.environ, "MURDOKU_JOB": str(folder), "MURDOKU_CASE": case_id}
    try:
        subprocess.run(
            command + [prompt_for(case_id)] if command[0] != "sh" else command,
            cwd=str(folder),
            env=env,
            timeout=int(os.environ.get("MURDOKU_AGENT_TIMEOUT", "600")),
            check=False,
            input=prompt_for(case_id) if command[0] == "sh" else None,
            text=True,
        )
    except Exception as exc:
        update_status(case_id, message=f"Local agent could not start: {exc}")
        return False
    return expected_result(case_id).exists()


def pending_jobs() -> list[dict]:
    if not RUNS.exists():
        return []
    jobs = []
    for folder in RUNS.iterdir():
        status = read_json(folder / "status.json", {})
        if status.get("status") == "needs_agent" and not manual_mode(status):
            jobs.append(status)
    return jobs


def process_pending() -> list[str]:
    done = []
    for status in pending_jobs():
        case_id = status["id"]
        stage = status.get("stage")
        if not try_harness(case_id):
            continue
        folder = case_dir(case_id)
        if stage == "thr" and (folder / "thr_choice.json").exists():
            apply_thr_choice(case_id)
            if try_harness(case_id) and (folder / "rooms_lock.json").exists():
                apply_rooms_lock(case_id)
                if try_harness(case_id) and (folder / "agent_result.json").exists():
                    apply_agent_result(case_id)
            done.append(case_id)
        elif stage == "rooms" and (folder / "rooms_lock.json").exists():
            apply_rooms_lock(case_id)
            if try_harness(case_id) and (folder / "agent_result.json").exists():
                apply_agent_result(case_id)
            done.append(case_id)
        elif (folder / "agent_result.json").exists():
            apply_agent_result(case_id)
            done.append(case_id)
    return done


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "pending":
        print(json.dumps(pending_jobs(), indent=2))
    else:
        print(json.dumps({"processed": process_pending()}, indent=2))
