#!/usr/bin/env python3
"""Prepare + Harbor-run one agent pipeline step; collect handoff into case_dir."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import time
from pathlib import Path

from collect_handoff import collect
from prepare_case import prepare

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / "jobs"


def harbor_bin() -> Path:
    env = os.environ.get("HARBOR")
    if env:
        return Path(env)
    which = shutil.which("harbor")
    if which:
        return Path(which)
    fallback = Path.home() / ".local/share/uv/tools/realm-verifier/bin/harbor"
    if fallback.exists():
        return fallback
    raise SystemExit("harbor CLI not found (set HARBOR=...)")


# Match local playwright-smart-vision Harbor jobs unless overridden.
DEFAULT_MODEL = os.environ.get("MURDOKU_HARBOR_MODEL", "openai/gpt-6-sol")
DEFAULT_CODEX_VERSION = os.environ.get("MURDOKU_HARBOR_CODEX_VERSION", "0.174.0")


def run_step(
    case_dir: Path,
    step: str,
    *,
    agent: str = "codex",
    model: str | None = None,
    case_id: int | None = None,
    job_name: str | None = None,
) -> Path:
    prepared = prepare(case_dir, step, case_id)
    cid = case_id
    if cid is None:
        # prepared name: case{N}-task
        stem = prepared.name
        cid = int(stem.split("-")[0].replace("case", "") or 0)
    task_tag = prepared.name  # case28-step3-inventory
    jname = job_name or task_tag
    job_dir = JOBS / jname
    if job_dir.exists():
        shutil.rmtree(job_dir)
    JOBS.mkdir(parents=True, exist_ok=True)

    model_name = model or (DEFAULT_MODEL if agent == "codex" else None)
    cmd = [
        str(harbor_bin()),
        "run",
        "-p",
        str(prepared),
        "-a",
        agent,
        "-n",
        "1",
        "-o",
        str(JOBS),
        "--job-name",
        jname,
        "-y",
    ]
    if model_name:
        cmd.extend(["-m", model_name])
    if agent == "codex" and DEFAULT_CODEX_VERSION:
        cmd.extend(["--ak", f"version={DEFAULT_CODEX_VERSION}"])
    env = os.environ.copy()
    if agent == "codex":
        env.setdefault("CODEX_FORCE_AUTH_JSON", "1")
    print("+", " ".join(cmd), flush=True)
    t0 = time.perf_counter()
    subprocess.check_call(cmd, env=env)
    print(f"harbor {step} done in {time.perf_counter() - t0:.1f}s → {job_dir}", flush=True)
    return collect(job_dir, case_dir, step)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case-dir", type=Path, required=True)
    ap.add_argument("--step", required=True)
    ap.add_argument("--agent", default="codex")
    ap.add_argument("--model", default=None, help=f"default: {DEFAULT_MODEL} for codex")
    ap.add_argument("--case", type=int, default=None)
    ap.add_argument("--job-name", default=None)
    args = ap.parse_args()
    run_step(
        args.case_dir,
        args.step,
        agent=args.agent,
        model=args.model,
        case_id=args.case,
        job_name=args.job_name,
    )


if __name__ == "__main__":
    main()
