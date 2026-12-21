#!/usr/bin/env python3
"""Pack a clean-run case's CV outputs into a Harbor task for an agent step.

Examples:
  python3 async-pipeline/harbor/prepare_case.py \\
    --case-dir async-pipeline/runs/clean_.../case28 \\
    --step 3.4

  python3 async-pipeline/harbor/prepare_case.py \\
    --case-dir .../case28 --step 2.6
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TASKS = ROOT / "tasks"
PREPARED = ROOT / "prepared"


def _pipeline_excerpt(step_heading: str, next_heading: str) -> str:
    """Pull a PIPELINE.md section, scrubbing golden/case-lock spoilers."""
    path = ROOT.parent / "PIPELINE.md"
    if not path.exists():
        return "See instruction.md\n"
    text = path.read_text()
    # Split on ## Step N headings
    parts = text.split(f"## {step_heading}")
    if len(parts) < 2:
        body = text
    else:
        body = parts[1].split(f"## {next_heading}")[0]
    # Drop case-specific lock spoilers and fixture pointers
    scrubbed = []
    for line in body.splitlines():
        if re.search(r"\*\*Case \d+ lock:\*\*", line):
            continue
        if "fixtures/case" in line and "golden" in line:
            continue
        scrubbed.append(line)
    return "\n".join(scrubbed).strip() + "\n"

STEP_TASK = {
    "3.4": "step3-inventory",
    "3": "step3-inventory",
    "inventory": "step3-inventory",
    "2.6": "step2-doors",
    "2": "step2-doors",
    "doors": "step2-doors",
}


def _copy_if(src: Path, dst: Path) -> None:
    if src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)


def prepare(case_dir: Path, step: str, case_id: int | None) -> Path:
    task_name = STEP_TASK[step]
    template = TASKS / task_name
    if not template.exists():
        raise SystemExit(f"missing task template {template}")

    case_dir = case_dir.resolve()
    meta_path = case_dir / "run_status.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    cid = int(case_id or meta.get("case") or 0)
    title = meta.get("title") or meta.get("name") or f"Case {cid}"

    out = PREPARED / f"case{cid}-{task_name}"
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(template, out)

    inp = out / "environment" / "input"
    inp.mkdir(parents=True, exist_ok=True)

    # Shared START photos (case tree first, then fixtures)
    start = case_dir / "START"
    fixtures_start = ROOT.parent / "fixtures" / f"case{cid}" / "START"
    for name in ("START_diag.jpg", "START_map.jpg", "START_legend.jpg", "START_people.jpg"):
        if (start / name).exists():
            _copy_if(start / name, inp / name)
        else:
            _copy_if(fixtures_start / name, inp / name)

    rows = cols = None
    if step in ("3.4", "3", "inventory"):
        s3 = case_dir / "step3_cells"
        for name in (
            "cmap_square.jpg",
            "cmap_lattice.jpg",
            "padded_mosaic.jpg",
            "crops_handoff.json",
            "cmap_square_handoff.json",
            "batch_rows_0_2.jpg",
            "batch_rows_3_5.jpg",
            "batch_rows_6_8.jpg",
            "batch_rows_9_11.jpg",
        ):
            _copy_if(s3 / name, inp / name)
        _copy_if(s3 / "cells", inp / "cells")
        crops = {}
        if (s3 / "crops_handoff.json").exists():
            crops = json.loads((s3 / "crops_handoff.json").read_text())
        rows = int(crops.get("n") or meta.get("rows") or 0)
        cols = rows
        # Prefer step1 handoff for rectangular boards
        s1 = case_dir / "step1_warp" / "grid_handoff_warp.json"
        if s1.exists():
            h1 = json.loads(s1.read_text())
            rows = int(h1.get("rows") or rows)
            cols = int(h1.get("cols") or cols)
        (inp / "PIPELINE_STEP3.md").write_text(_pipeline_excerpt("Step 3", "Step 4"))

    elif step in ("2.6", "2", "doors"):
        s1 = case_dir / "step1_warp"
        s2 = case_dir / "step2_border"
        _copy_if(s1 / "warp.jpg", inp / "warp.jpg")
        _copy_if(s1 / "grid_handoff_warp.json", inp / "grid_handoff_warp.json")
        _copy_if(s2 / "walls_handoff.json", inp / "walls_handoff.json")
        report_assets = case_dir / "report" / "assets"
        _copy_if(report_assets / "step2_walls.jpg", inp / "step2_walls.jpg")
        if (s1 / "grid_handoff_warp.json").exists():
            h1 = json.loads((s1 / "grid_handoff_warp.json").read_text())
            rows = int(h1.get("rows") or 0)
            cols = int(h1.get("cols") or 0)
        (inp / "PIPELINE_STEP2.md").write_text(_pipeline_excerpt("Step 2", "Step 3"))
    else:
        raise SystemExit(f"unknown step {step}")

    (inp / "case_meta.json").write_text(
        json.dumps(
            {"case": cid, "rows": rows, "cols": cols, "title": title, "step": step},
            indent=2,
        )
        + "\n"
    )

    # Bake input into the image
    docker = out / "environment" / "Dockerfile"
    docker.write_text(
        docker.read_text().rstrip()
        + "\n\n# Prepared case pack\nCOPY input /app/input\nRUN mkdir -p /app/submission\n"
    )

    # Empty submission dir for local inspection
    (out / "environment" / "submission").mkdir(exist_ok=True)

    print(f"prepared {out}")
    print(
        "run:\n"
        f"  HARBOR=$(command -v harbor || echo \"$HOME/.local/share/uv/tools/realm-verifier/bin/harbor\")\n"
        f"  CODEX_FORCE_AUTH_JSON=1 \"$HARBOR\" run -p {out} -a codex "
        f"-m openai/gpt-6-sol --ak version=0.174.0 -n 1 "
        f"-o {ROOT / 'jobs'} --job-name case{cid}-{task_name}"
    )
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case-dir", type=Path, required=True)
    ap.add_argument("--step", required=True, help="2.6 / doors  or  3.4 / inventory")
    ap.add_argument("--case", type=int, default=None)
    args = ap.parse_args()
    prepare(args.case_dir, args.step, args.case)


if __name__ == "__main__":
    main()
