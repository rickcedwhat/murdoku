#!/usr/bin/env python3
"""Timed CV pipeline (steps 1–4) for cases 26/27/28 + Case28 step5.

Case 28 also runs golden verify compare via verify_case28.py when --verify-28.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CV = ROOT / "cv"
PY = Path("/tmp/c28/venv/bin/python3")

CASES = {
    26: {
        "name": "Grave Robbers",
        "rows": 9,
        "cols": 9,
        "thr": 5.0,
        "start": {
            "diag": Path("/tmp/c26/async/START_diag.jpg"),
            "map": Path("/tmp/c26/async/START_map.jpg"),
            "people": Path("/tmp/c26/async/START_people.jpg"),
        },
        "names": [
            "Archibald",
            "Brigham",
            "Cynthia",
            "Della",
            "Elizabeth",
            "Finn",
            "Grover",
            "Hartley",
            "Valeria",
        ],
        "portrait_cols": 3,
    },
    27: {
        "name": "The Oregon Trail",
        "rows": 9,
        "cols": 12,
        "thr": 5.0,
        "start": {
            "diag": Path("/tmp/c27/async/START_diag.jpg"),
            "map": Path("/tmp/c27/async/START_map.jpg"),
            "people": Path("/tmp/c27/async/START_people.jpg"),
        },
        "names": [
            "Alice",
            "Buck",
            "Corianna",
            "Diane",
            "Enid",
            "Fabian",
            "Gordon",
            "Hayes",
            "Viviana",
        ],
        "portrait_cols": 3,
    },
    28: {
        "name": "The Duel",
        "rows": 12,
        "cols": 12,
        "thr": 5.1,
        "start": {
            "diag": ROOT / "fixtures/case28/START/START_diag.jpg",
            "map": ROOT / "fixtures/case28/START/START_map.jpg",
            "people": ROOT / "fixtures/case28/START/START_people.jpg",
            "people_full": ROOT / "fixtures/case28/golden/people_full.jpg",
        },
        "names": [
            "Adeline",
            "Bobby",
            "Charlotte",
            "Dalton",
            "Emil",
            "Fred",
            "Geraldine",
            "Hugo",
            "Isaac",
            "Jake",
            "Kate",
            "Vinny",
        ],
        "portrait_cols": 4,
    },
}


def run(cmd: list, times: dict, label: str) -> None:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    t0 = time.perf_counter()
    subprocess.check_call(cmd)
    times[label] = round(time.perf_counter() - t0, 3)


def time_case(case_id: int, work_root: Path, skip_portraits: bool) -> dict:
    cfg = CASES[case_id]
    work = work_root / f"case{case_id}"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    times: dict[str, float] = {}
    t_all = time.perf_counter()
    status: dict = {"case": case_id, "name": cfg["name"], "ok": True, "errors": []}

    for key, src in cfg["start"].items():
        if key == "people_full":
            continue
        if not src.exists():
            status["ok"] = False
            status["errors"].append(f"missing START {key}: {src}")
            status["timing_sec"] = {}
            return status

    # Step 1
    step1 = work / "step1"
    try:
        run(
            [
                str(PY),
                str(CV / "step1_warp.py"),
                "--diag",
                str(cfg["start"]["diag"]),
                "--out-dir",
                str(step1),
                "--rows",
                str(cfg["rows"]),
                "--cols",
                str(cfg["cols"]),
                "--warp-size",
                "840",
            ],
            times,
            "step1_warp",
        )
    except subprocess.CalledProcessError as e:
        status["ok"] = False
        status["errors"].append(f"step1 failed: {e}")
        times["total"] = round(time.perf_counter() - t_all, 3)
        status["timing_sec"] = times
        return status

    # Step 2 walls (no doors — empty agent file)
    doors = work / "doors.json"
    doors.write_text(json.dumps({"doors": []}))
    step2 = work / "step2"
    try:
        run(
            [
                str(PY),
                str(CV / "step2_walls.py"),
                "--warp",
                str(step1 / "warp.jpg"),
                "--handoff-step1",
                str(step1 / "grid_handoff_warp.json"),
                "--thr",
                str(cfg["thr"]),
                "--doors",
                str(doors),
                "--out-dir",
                str(step2),
            ],
            times,
            "step2_walls",
        )
        run(
            [
                str(PY),
                str(CV / "step2_rooms.py"),
                "--walls",
                str(step2 / "walls_handoff.json"),
                "--doors",
                str(doors),
                "--out",
                str(step2 / "rooms.json"),
            ],
            times,
            "step2_rooms",
        )
    except subprocess.CalledProcessError as e:
        status["ok"] = False
        status["errors"].append(f"step2 failed: {e}")

    # Step 3 cmap
    step3 = work / "step3"
    try:
        run(
            [
                str(PY),
                str(CV / "step3_cmap.py"),
                "--map",
                str(cfg["start"]["map"]),
                "--out-dir",
                str(step3),
                "--n",
                str(max(cfg["rows"], cfg["cols"]) if cfg["rows"] == cfg["cols"] else cfg["cols"]),
                # rectangular boards: step3_cmap historically square n — use rows for 26, need check
                "--size",
                "840",
            ]
            if cfg["rows"] == cfg["cols"]
            else [
                str(PY),
                str(CV / "step3_cmap.py"),
                "--map",
                str(cfg["start"]["map"]),
                "--out-dir",
                str(step3),
                "--n",
                str(cfg["cols"]),  # best-effort; may assume square
                "--size",
                "840",
            ],
            times,
            "step3_cmap",
        )
    except subprocess.CalledProcessError as e:
        status["ok"] = False
        status["errors"].append(f"step3 failed: {e}")

    # Step 4 portraits
    if not skip_portraits:
        people = cfg["start"].get("people_full") or cfg["start"]["people"]
        step4 = work / "step4"
        step4.mkdir(exist_ok=True)
        try:
            run(
                [
                    str(PY),
                    str(CV / "detect_people_pois.py"),
                    str(people),
                    "--names",
                    ",".join(cfg["names"]),
                    "--out",
                    str(step4 / "portraits"),
                    "--publish",
                    str(step4 / "public_people"),
                    "--cols",
                    str(cfg["portrait_cols"]),
                    "--side-main",
                    "270",
                    "--side-right",
                    "210",
                ],
                times,
                "step4_portraits",
            )
            poi = json.loads((step4 / "portraits" / "poi.json").read_text())
            status["portraits_matched"] = poi.get("matched")
            status["portraits_missing"] = poi.get("missing")
        except subprocess.CalledProcessError as e:
            status["ok"] = False
            status["errors"].append(f"step4 failed: {e}")

    # Step 5 — Case 28 only (encoded solver in repo)
    if case_id == 28:
        try:
            run(
                [
                    str(PY),
                    str(ROOT / "solve" / "step5_solve.py"),
                    "--fixtures",
                    str(ROOT / "fixtures/case28/golden"),
                    "--out",
                    str(work / "step5"),
                    "--limit",
                    "200000",
                ],
                times,
                "step5_solve",
            )
            summary = json.loads((work / "step5" / "summary.json").read_text())
            status["step5"] = {
                "unique_placements": summary.get("unique_placements"),
                "unique_crime": summary.get("unique_crime"),
                "timing_sec_internal": summary.get("timing_sec"),
                "hash_match": summary.get("answer_hash_matches_registered_key"),
            }
        except subprocess.CalledProcessError as e:
            status["ok"] = False
            status["errors"].append(f"step5 failed: {e}")

    times["total"] = round(time.perf_counter() - t_all, 3)
    status["timing_sec"] = times
    (work / "timing_report.json").write_text(json.dumps(status, indent=2) + "\n")
    return status


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cases", default="26,27,28")
    ap.add_argument("--work", type=Path, default=Path("/tmp/pipeline_timing"))
    ap.add_argument("--skip-portraits", action="store_true")
    ap.add_argument(
        "--verify-28",
        action="store_true",
        help="Also run verify_case28.py (golden compare) and merge its timings",
    )
    args = ap.parse_args()
    case_ids = [int(x) for x in args.cases.split(",") if x.strip()]

    reports = []
    for cid in case_ids:
        print(f"\n===== CASE {cid} =====", flush=True)
        reports.append(time_case(cid, args.work, args.skip_portraits))

    if args.verify_28 and 28 in case_ids:
        print("\n===== CASE 28 GOLDEN VERIFY =====", flush=True)
        t0 = time.perf_counter()
        cmd = [
            str(PY),
            str(ROOT / "tools" / "verify_case28.py"),
            "--work",
            str(args.work / "case28_verify"),
            "--python",
            str(PY),
        ]
        if args.skip_portraits:
            cmd.append("--skip-portraits")
        print("+", " ".join(cmd), flush=True)
        try:
            subprocess.check_call(cmd)
            verify = json.loads((args.work / "case28_verify" / "verify_report.json").read_text())
            reports.append(
                {
                    "case": "28_verify",
                    "name": "The Duel (golden verify)",
                    "ok": verify["pass"]["all"],
                    "timing_sec": verify["timing_sec"],
                    "pass": verify["pass"],
                }
            )
        except subprocess.CalledProcessError:
            reports.append(
                {
                    "case": "28_verify",
                    "name": "The Duel (golden verify)",
                    "ok": False,
                    "timing_sec": {"total": round(time.perf_counter() - t0, 3)},
                    "errors": ["verify_case28 exited non-zero"],
                }
            )

    out = {"reports": reports}
    out_path = args.work / "all_cases_timing.json"
    args.work.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2) + "\n")
    print("\n===== SUMMARY =====")
    print(json.dumps(out, indent=2))
    print("wrote", out_path)


if __name__ == "__main__":
    main()
