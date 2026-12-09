#!/usr/bin/env python3
"""Copy Harbor trial submission JSON back into a clean-run case tree."""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JOBS = ROOT / "jobs"

STEP_SUB = {
    "3.4": ("objects_handoff.json", "step3_cells/objects_handoff.json"),
    "3": ("objects_handoff.json", "step3_cells/objects_handoff.json"),
    "inventory": ("objects_handoff.json", "step3_cells/objects_handoff.json"),
    "2.6": ("doors_handoff.json", "step2_border/doors_handoff.json"),
    "2": ("doors_handoff.json", "step2_border/doors_handoff.json"),
    "doors": ("doors_handoff.json", "step2_border/doors_handoff.json"),
}


def find_submission(job_dir: Path, filename: str) -> Path | None:
    job_dir = job_dir.resolve()
    if not job_dir.exists():
        return None
    # Prefer newest trial with a reward or with the file present
    candidates: list[Path] = []
    for p in job_dir.rglob(filename):
        if "submission" in p.parts:
            candidates.append(p)
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def recover_from_session(job_dir: Path, filename: str, dest: Path) -> Path | None:
    """Fallback when Harbor artifacts[] was empty — pull FileChange content from sessions."""
    for sess in sorted(job_dir.rglob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
        if "sessions" not in sess.parts:
            continue
        content = notes = None
        for line in sess.open(errors="ignore"):
            if filename not in line and "NOTES.md" not in line:
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            changes = ((ev.get("payload") or {}).get("item") or {}).get("changes") or {}
            if not isinstance(changes, dict):
                continue
            for path, ch in changes.items():
                if not isinstance(ch, dict):
                    continue
                body = ch.get("content")
                if not body:
                    continue
                if path.endswith(filename):
                    content = body
                elif path.endswith("NOTES.md"):
                    notes = body
        if content:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content if content.endswith("\n") else content + "\n")
            if notes:
                (dest.parent / "agent_NOTES.md").write_text(
                    notes if notes.endswith("\n") else notes + "\n"
                )
            return dest
    return None


def collect(job_dir: Path, case_dir: Path, step: str) -> Path:
    sub_name, rel = STEP_SUB[step]
    dst = case_dir.resolve() / rel
    src = find_submission(job_dir, sub_name)
    if src is not None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        notes = src.parent / "NOTES.md"
        if notes.exists():
            shutil.copy2(notes, dst.parent / "agent_NOTES.md")
        meta = {
            "source": str(src),
            "job_dir": str(job_dir),
            "step": step,
            "copied_to": str(dst),
        }
    else:
        recovered = recover_from_session(job_dir, sub_name, dst)
        if recovered is None:
            raise SystemExit(f"no {sub_name} under {job_dir}/**/submission/ (or sessions)")
        meta = {
            "source": "session FileChange recovery",
            "job_dir": str(job_dir),
            "step": step,
            "copied_to": str(dst),
        }
        src = recovered
    (dst.parent / "harbor_collect.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"collected {src} → {dst}")
    return dst


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job-dir", type=Path, required=True)
    ap.add_argument("--case-dir", type=Path, required=True)
    ap.add_argument("--step", required=True)
    args = ap.parse_args()
    collect(args.job_dir, args.case_dir, args.step)


if __name__ == "__main__":
    main()
