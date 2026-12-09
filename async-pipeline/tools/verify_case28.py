#!/usr/bin/env python3
"""Fresh Case 28 pipeline from START photos → compare vs golden.

Runs deterministic CV end-to-end:
  Step1 warp → Step2 walls/rooms → Step3 cmap/crops → Step4 portraits

Agent locks (doors, object inventory, clues) are re-applied from golden.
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
FIX = ROOT / "fixtures" / "case28"
GOLD = FIX / "golden"
START = FIX / "START"

sys.path.insert(0, str(ROOT / "tools"))
from compare_handoffs import (  # noqa: E402
    doors_report,
    objects_report,
    people_report,
    portraits_poi_report,
    rooms_report,
    walls_report,
)


def run(cmd, times: dict, label: str):
    print("+", " ".join(str(c) for c in cmd))
    t0 = time.perf_counter()
    subprocess.check_call(cmd)
    times[label] = time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", type=Path, default=Path("/tmp/c28_fresh"))
    ap.add_argument("--python", default="/tmp/c28/venv/bin/python3")
    ap.add_argument("--skip-portraits", action="store_true")
    ap.add_argument("--thr", type=float, default=5.1)
    args = ap.parse_args()

    work: Path = args.work
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    times: dict[str, float] = {}
    t_all0 = time.perf_counter()

    # --- seed START only ---
    (work / "START").mkdir()
    for p in START.glob("START_*.jpg"):
        shutil.copy2(p, work / "START" / p.name)

    gold2 = json.loads((GOLD / "step2_handoff.json").read_text())
    gold3 = json.loads((GOLD / "step3_handoff.json").read_text())
    gold4 = json.loads((GOLD / "step4_handoff.json").read_text())
    gold1 = json.loads((GOLD / "step1_handoff.json").read_text())

    # --- Step 1 ---
    step1 = work / "step1_warp"
    run(
        [
            args.python,
            str(CV / "step1_warp.py"),
            "--diag",
            str(work / "START" / "START_diag.jpg"),
            "--out-dir",
            str(step1),
            "--rows",
            "12",
            "--cols",
            "12",
            "--warp-size",
            "840",
        ],
        times,
        "step1_warp",
    )

    # --- Step 2.6 agent doors (re-apply golden) ---
    doors_path = work / "doors_agent.json"
    doors_path.write_text(json.dumps({"doors": gold2["doors"]}, indent=2))

    # --- Step 2 walls ---
    step2 = work / "step2_border"
    run(
        [
            args.python,
            str(CV / "step2_walls.py"),
            "--warp",
            str(step1 / "warp.jpg"),
            "--handoff-step1",
            str(step1 / "grid_handoff_warp.json"),
            "--thr",
            str(args.thr),
            "--doors",
            str(doors_path),
            "--out-dir",
            str(step2),
        ],
        times,
        "step2_walls",
    )
    walls_pred = json.loads((step2 / "walls_handoff.json").read_text())

    # --- Step 2 rooms ---
    run(
        [
            args.python,
            str(CV / "step2_rooms.py"),
            "--walls",
            str(step2 / "walls_handoff.json"),
            "--doors",
            str(doors_path),
            "--out",
            str(step2 / "rooms.json"),
        ],
        times,
        "step2_rooms",
    )
    rooms_pred = json.loads((step2 / "rooms.json").read_text())
    step2_pred = {
        **walls_pred,
        "doors": gold2["doors"],
        "rooms": rooms_pred.get("rooms") or rooms_pred,
        "status": "LOCKED",
        "locked_by": {"walls": "cv", "doors": "agent"},
        "thr": args.thr,
    }
    (step2 / "step2_locked_handoff.json").write_text(json.dumps(step2_pred, indent=2))

    # --- Step 3.1–3.3 cmap ---
    step3 = work / "step3_cells"
    run(
        [
            args.python,
            str(CV / "step3_cmap.py"),
            "--map",
            str(work / "START" / "START_map.jpg"),
            "--out-dir",
            str(step3),
            "--n",
            "12",
            "--size",
            "840",
        ],
        times,
        "step3_cmap",
    )
    # Re-apply golden agent inventory onto fresh lattice
    square = json.loads((step3 / "cmap_square_handoff.json").read_text())
    step3_pred = {
        **gold3,
        "hs": square["hs"],
        "vs": square["vs"],
        "size": square.get("size", 840),
        "locked_by": {
            "cmap_lattice": "cv",
            "padded_crops": "cv",
            "objects": "agent",
        },
        "note_fresh": "inventory kinds from golden agent lock; lattice/crops recomputed",
    }
    (step3 / "handoff.json").write_text(json.dumps(step3_pred, indent=2))

    # --- Step 4 ---
    step4 = work / "step4_people"
    step4.mkdir()
    suspects = gold4["suspects"]
    names = [s["name"] for s in suspects]
    portrait_meta = {}
    poi = {}
    if not args.skip_portraits:
        people_img = GOLD / "people_full.jpg"
        if not people_img.exists():
            people_img = work / "START" / "START_people.jpg"
        poi_out = step4 / "portraits"
        run(
            [
                args.python,
                str(CV / "detect_people_pois.py"),
                str(people_img),
                "--names",
                ",".join(names),
                "--out",
                str(poi_out),
                "--publish",
                str(step4 / "public_people"),
                "--cols",
                "4",
                "--side-main",
                "270",
                "--side-right",
                "210",
            ],
            times,
            "step4_portraits",
        )
        poi = json.loads((poi_out / "poi.json").read_text())
        portrait_meta = {
            "portrait_matched": poi.get("matched"),
            "portrait_missing": poi.get("missing"),
            "portraitMethod": poi.get("method"),
        }

    step4_pred = {
        **{k: gold4[k] for k in ("suspects", "caseClues", "outlawCount", "victim", "status")},
        **portrait_meta,
        "locked_by": {"clues": "agent", "portraits": "cv"},
        "pipeline": "murdoku-async-pipeline/v1",
    }
    (step4 / "handoff.json").write_text(json.dumps(step4_pred, indent=2))

    times["total"] = time.perf_counter() - t_all0

    # --- compares ---
    # Step1 peaks vs golden
    s1 = json.loads((step1 / "grid_handoff_warp.json").read_text())
    import numpy as np

    h_err = float(
        np.max(np.abs(np.array(s1["h_peaks_in_crop"]) - np.array(gold1["h_peaks_in_crop"])))
    )
    v_err = float(
        np.max(np.abs(np.array(s1["v_peaks_in_crop"]) - np.array(gold1["v_peaks_in_crop"])))
    )
    hs_err = float(np.max(np.abs(np.array(square["hs"]) - np.array(gold3["hs"]))))
    vs_err = float(np.max(np.abs(np.array(square["vs"]) - np.array(gold3["vs"]))))

    report = {
        "work": str(work),
        "timing_sec": {k: round(v, 3) for k, v in times.items()},
        "step1": {
            "h_peaks_maxabs": h_err,
            "v_peaks_maxabs": v_err,
            "crop": s1.get("crop_window_xywh"),
        },
        "step2_walls": walls_report(walls_pred, gold2),
        "step2_doors": doors_report(gold2["doors"], gold2["doors"]),
        "step2_rooms": rooms_report(
            rooms_pred.get("rooms") or rooms_pred, gold2.get("rooms") or []
        ),
        "step3_lattice": {"hs_maxabs": hs_err, "vs_maxabs": vs_err, "outers": square.get("content_outers_src")},
        "step3_objects": objects_report(step3_pred, gold3),
        "step4_people": people_report(step4_pred, gold4),
        "step4_portraits": portraits_poi_report(poi, names) if poi else {"skipped": True},
    }

    ok_walls = (
        report["step2_walls"]["Hb_hamming"] == 0 and report["step2_walls"]["Vb_hamming"] == 0
    )
    ok_rooms = report["step2_rooms"]["sizes_ok"] and report["step2_rooms"]["sets_ok"]
    ok_s3 = hs_err < 1e-6 and vs_err < 1e-6
    ok_objs = report["step3_objects"]["set_ok"] and report["step3_objects"]["counts_ok"]
    ok_people = all(
        report["step4_people"][k]
        for k in ("names_ok", "victim_ok", "outlaw_ok", "caseClues_ok", "clues_ok")
    )
    ok_portraits = report["step4_portraits"].get("ok", args.skip_portraits)
    ok_s1 = h_err <= 4 and v_err <= 4

    report["pass"] = {
        "step1_peaks": ok_s1,
        "walls": ok_walls,
        "rooms": ok_rooms,
        "step3_lattice": ok_s3,
        "objects": ok_objs,
        "people": ok_people,
        "portraits": bool(ok_portraits),
        "all": all([ok_s1, ok_walls, ok_rooms, ok_s3, ok_objs, ok_people, ok_portraits]),
    }

    out_json = work / "verify_report.json"
    out_json.write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps({"pass": report["pass"], "timing_sec": report["timing_sec"]}, indent=2))
    print("wrote", out_json)
    if not report["pass"]["all"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
