#!/usr/bin/env python3
"""Hand pending authoring jobs to a local agent harness when one is available."""

from __future__ import annotations

import json
import os
import shutil
import signal
import tempfile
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


def available_agents() -> list[str]:
    names = ["custom"] if os.environ.get("MURDOKU_AGENT_CMD", "").strip() else []
    return names + [name for name in ("cursor-agent", "agent", "claude", "codex") if shutil.which(name)]


def harness_command(selected=None) -> list[str] | None:
    agents = available_agents()
    name = selected or next(iter(agents), None)
    if name not in agents:
        return None
    if name == "custom":
        return ["sh", "-c", os.environ["MURDOKU_AGENT_CMD"]]
    return [shutil.which(name), "exec" if name == "codex" else "-p"]


def invoke(command, folder, prompt, env=None):
    timeout = int(os.environ.get("MURDOKU_AGENT_TIMEOUT", "600"))
    with subprocess.Popen(command, cwd=folder, env=env, start_new_session=True,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            out, err = proc.communicate(prompt.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            raise
    # Never echo provider output, command arguments or page content into logs/status.
    if proc.returncode or not out.strip():
        diagnostic = (err + out).lower()
        if any(term in diagnostic for term in (b"login", b"log in", b"sign in", b"logged in", b"401", b"authenticat", b"api key")):
            return None, "Sign in to the selected agent before your next scan."
        if any(term in diagnostic for term in (b"quota", b"rate limit", b"usage limit", b"429")):
            return None, "The selected agent reached its usage limit."
        if proc.returncode:
            return None, "The selected agent exited unsuccessfully."
    return out.decode("utf8", "replace"), None


def scan_reply(case_id, command):
    import manual_ai

    prompt = manual_ai.prompt(case_id, automatic=True)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "scan.jpg").write_bytes(manual_ai.reference(case_id, automatic=True))
        if command[1] == "exec":
            args = ["--sandbox", "read-only", "--ephemeral", "--skip-git-repo-check",
                    "--ignore-user-config", "--output-last-message", "reply.txt", "--image", "scan.jpg", "-"]
        else:
            prompt = "Read scan.jpg in the current directory. " + prompt
            args = (["--tools", "Read", "--allowedTools", "Read", "--no-session-persistence"]
                    if Path(command[0]).name == "claude" else ["--mode", "ask"])
        reply, error = invoke(command + args, folder, prompt)
        if error:
            return error
        if command[1] == "exec":
            output = folder / "reply.txt"
            reply = output.read_text() if output.is_file() else ""
        manual_ai.apply_reply(case_id, reply, automatic=True)
    return None


def fallback(case_id, message):
    update_status(case_id, manual=True, agentRunning=False, harness="none",
                  message=message + " Continue with Manual AI using the saved pages.")
    return False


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
    if status.get("manual") or status.get("agentRunning"):
        return False
    command = harness_command(status.get("agent"))
    if status.get("camera") and (command is None or manual_mode(status)):
        return fallback(case_id, "No selected agent is available.")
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
    camera = status.get("camera")
    custom = command[0] == "sh"
    label = "custom" if custom else Path(command[0]).name
    update_status(case_id, harness=label, agentRunning=True, message=message, stage=stage)
    try:
        if camera and not custom:
            error = scan_reply(case_id, command)
        else:
            # Existing shell overrides and legacy crop jobs use the on-disk packet.
            env = {**os.environ, "MURDOKU_JOB": str(folder), "MURDOKU_CASE": case_id}
            prompt = prompt_for(case_id)
            _, error = invoke(command if custom else command + [prompt], folder, prompt if custom else "", env)
            if not error:
                result = read_json(expected_result(case_id), {})
                if not isinstance(result, dict) or not result.get({"rooms": "rooms", "thr": "thr"}.get(stage, "suspects")):
                    error = "The agent returned an incomplete result."
    except subprocess.TimeoutExpired:
        error = "The agent timed out."
    except OSError:
        error = "Could not run the selected agent."
    except Exception:
        error = "The agent returned an incomplete or invalid result."
    if not (folder / "status.json").exists():
        return False
    if error and camera:
        return fallback(case_id, error)
    update_status(case_id, agentRunning=False, **({"message": error} if error else {}))
    return not error


def pending_jobs() -> list[dict]:
    if not RUNS.exists():
        return []
    jobs = []
    for folder in RUNS.iterdir():
        status = read_json(folder / "status.json", {})
        if status.get("status") == "needs_agent" and not manual_mode(status) and not status.get("agentRunning"):
            jobs.append(status)
    return jobs


def process_pending() -> list[str]:
    done = []
    for status in pending_jobs():
        case_id = status["id"]
        stage = status.get("stage")
        if not try_harness(case_id):
            continue
        if read_json(case_dir(case_id) / "status.json", {}).get("status") == "review":
            done.append(case_id)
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
