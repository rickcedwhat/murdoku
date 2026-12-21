#!/usr/bin/env python3
"""Heuristic auto-grader for async-pipeline clean/bench runs.

Catches obvious Step 1 failures without a human pass:
  - Fig 1.1 is the map stub (or otherwise not the schematic Step 1 used)
  - Fig 1.2 coarse ROI is a side strip / low coverage / bad aspect
  - Fig 1.5 rows×cols disagree with the case hint

Writes grade.json next to the hub and patches hub + per-case report index.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import cv2

ROOT = Path(__file__).resolve().parents[1]


def _md5(path: Path) -> str | None:
    if not path.exists():
        return None
    return hashlib.md5(path.read_bytes()).hexdigest()


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def _case_config(case_id: int) -> dict:
    # Keep in sync with run_clean_cases.CASES; import lazily to avoid side effects.
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    from run_clean_cases import CASES  # type: ignore

    return CASES[case_id]


def grade_case(case_dir: Path, case_id: int) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    step1 = case_dir / "step1_warp"
    start = case_dir / "START"
    assets = case_dir / "report" / "assets"
    hand_path = step1 / "grid_handoff_warp.json"
    if not hand_path.exists():
        return {
            "case": case_id,
            "verdict": "FAIL",
            "first_fail": "1.1",
            "issues": [
                {
                    "step": "1.1",
                    "severity": "fail",
                    "code": "missing_handoff",
                    "msg": "no grid_handoff_warp.json",
                }
            ],
        }

    hand = _load_json(hand_path)
    cm = hand.get("crop_meta") or {}
    cfg = _case_config(case_id)
    hint_r, hint_c = int(cfg["rows"]), int(cfg["cols"])
    rows = int(hand.get("rows") or 0)
    cols = int(hand.get("cols") or 0)
    roi = str(cm.get("roi") or "")
    aspect_err = float(cm.get("aspect_err") or 0.0)
    cell_err = float(cm.get("cell_err") or 0.0)
    frac = float(cm.get("frac") or 0.0)
    coarse = cm.get("coarse_crop_xywh") or hand.get("crop_window_xywh")
    if not isinstance(coarse, list) or len(coarse) != 4:
        coarse = [0, 0, 0, 0]
    cx, cy, cw, ch = [int(v) for v in coarse]

    diag = start / "START_diag.jpg"
    page = start / "START_page.jpg"
    amap = start / "START_map.jpg"
    fig11 = assets / "START_page.jpg"
    s1_1 = assets / "s1_1_start.jpg"

    diag_md5 = _md5(diag)
    page_md5 = _md5(page)
    map_md5 = _md5(amap)
    fig11_md5 = _md5(fig11)
    s1_1_md5 = _md5(s1_1)

    # --- 1.1: must be the full unedited page photo (not map stub / not diag crop) ---
    shown_md5 = s1_1_md5 or fig11_md5
    if shown_md5 and map_md5 and shown_md5 == map_md5 and diag_md5 and diag_md5 != map_md5:
        issues.append(
            {
                "step": "1.1",
                "severity": "fail",
                "code": "fig11_is_map_stub",
                "msg": "Fig 1.1 is START_map — expected full page (or schematic start photo)",
            }
        )
    if (
        shown_md5
        and diag_md5
        and page_md5
        and shown_md5 == diag_md5
        and page_md5 != diag_md5
        and page_md5 != map_md5
    ):
        # Real START_page exists but Fig 1.1 shows the tight diag crop (Case 29 regression).
        issues.append(
            {
                "step": "1.1",
                "severity": "fail",
                "code": "fig11_is_diag_crop",
                "msg": "Fig 1.1 is START_diag crop while a full START_page exists",
            }
        )
    elif page_md5 and map_md5 and page_md5 == map_md5 and diag_md5 and diag_md5 != map_md5:
        issues.append(
            {
                "step": "1.1",
                "severity": "warn",
                "code": "split_pack_no_real_page",
                "msg": "No real START_page in pack — Fig 1.1 falls back to START_diag",
            }
        )

    # --- 1.2: paper bbox must exist and cover a real sheet ---
    paper_xywh = hand.get("paper_xywh") or (cm.get("paper") or {}).get("paper_xywh")
    if not paper_xywh:
        issues.append(
            {
                "step": "1.2",
                "severity": "fail",
                "code": "missing_paper",
                "msg": "no paper_xywh in step1 handoff (Fig 1.2 skipped?)",
            }
        )

    # --- 1.3: coarse ROI must still contain the whole board ---
    page_img = s1_1 if s1_1.exists() else (page if page.exists() else diag)
    img = cv2.imread(str(page_img)) if page_img.exists() else None
    if img is not None:
        # In a multi-panel photograph the diagram can take up less than
        # half a page. Measure overlap with the configured diagram panel.
        page_h, page_w = img.shape[:2]
        panel = cfg.get("diag_xywh" if diag_md5 and shown_md5 == diag_md5 else "schematic_xywh")
        x, y, W, H = panel or (0, 0, page_w, page_h)
        width = max(0, min(cx + cw, x + W, page_w) - max(cx, x, 0))
        height = max(0, min(cy + ch, y + H, page_h) - max(cy, y, 0))
        width_frac = width / max(1, W)
        height_frac = height / max(1, H)
        cover = width_frac * height_frac
        square_hint = abs(hint_r - hint_c) <= 2
        side_roi = roi in {"left", "right", "left_notop", "right_notop"}

        if side_roi and square_hint:
            issues.append(
                {
                    "step": "1.3",
                    "severity": "fail",
                    "code": "side_roi_on_square_hint",
                    "msg": f"coarse ROI={roi} on near-square hint {hint_r}×{hint_c}",
                }
            )
        if cx - x > 0.18 * W and width_frac < 0.75:
            issues.append(
                {
                    "step": "1.3",
                    "severity": "fail",
                    "code": "roi_starts_too_far_right",
                    "msg": f"coarse x offset={cx - x}/{W} with width_frac={width_frac:.2f}",
                }
            )
        if square_hint and width_frac < 0.55:
            issues.append(
                {
                    "step": "1.3",
                    "severity": "fail",
                    "code": "roi_width_too_narrow",
                    "msg": f"coarse width covers {width_frac:.0%} of the reference region",
                }
            )
        if square_hint and height_frac < 0.45:
            issues.append(
                {
                    "step": "1.3",
                    "severity": "fail",
                    "code": "roi_height_too_short",
                    "msg": f"coarse height covers {height_frac:.0%} of the reference region",
                }
            )
        if aspect_err > 0.25:
            issues.append(
                {
                    "step": "1.3",
                    "severity": "fail",
                    "code": "coarse_aspect_err",
                    "msg": f"aspect_err={aspect_err:.3f} (cell_err={cell_err:.3f}, frac={frac:.3f})",
                }
            )
        if cover < 0.08:
            issues.append(
                {
                    "step": "1.3",
                    "severity": "fail",
                    "code": "roi_area_too_small",
                    "msg": f"coarse area covers {cover:.0%} of the reference region",
                }
            )

    # --- 1.6: measured size vs hint ---
    if rows and cols and (rows != hint_r or cols != hint_c):
        issues.append(
            {
                "step": "1.6",
                "severity": "fail",
                "code": "size_mismatch",
                "msg": f"locked {rows}×{cols} vs hint {hint_r}×{hint_c}",
            }
        )

    fails = [i for i in issues if i["severity"] == "fail"]
    first = None
    if fails:
        first = sorted(fails, key=lambda i: float(i["step"]))[0]["step"]

    return {
        "case": case_id,
        "verdict": "FAIL" if fails else ("WARN" if issues else "PASS"),
        "first_fail": first,
        "grid": {"rows": rows, "cols": cols, "hint_rows": hint_r, "hint_cols": hint_c},
        "roi": roi,
        "coarse_xywh": [cx, cy, cw, ch],
        "aspect_err": round(aspect_err, 4),
        "issues": issues,
    }


def _issue_html(issues: list[dict[str, Any]]) -> str:
    if not issues:
        return "<div class='verdict'><b>Auto-grade PASS</b> — no obvious issues.</div>"
    rows = []
    for i in issues:
        color = "#b00020" if i["severity"] == "fail" else "#8a6d00"
        rows.append(
            f"<li style='color:{color}'><b>{i['step']}</b> [{i['severity']}] "
            f"<code>{i['code']}</code> — {i['msg']}</li>"
        )
    return (
        "<div class='warn'><b>Auto-grade</b><ul style='margin:8px 0 0'>"
        + "".join(rows)
        + "</ul></div>"
    )


def patch_case_report(case_dir: Path, grade: dict[str, Any]) -> None:
    report = case_dir / "report" / "index.html"
    if not report.exists():
        return
    html = report.read_text()
    marker = "<!-- AUTO_GRADE -->"
    block = marker + "\n" + _issue_html(grade.get("issues") or [])
    if marker in html:
        # replace prior block through next closing div/section-ish: inject after <h1>…</h1>
        start = html.find(marker)
        # remove until we hit a known following pattern or previous auto block end
        end_tag = "<!-- /AUTO_GRADE -->"
        if end_tag in html[start:]:
            end = html.find(end_tag, start) + len(end_tag)
            html = html[:start] + block + "\n<!-- /AUTO_GRADE -->" + html[end:]
        else:
            # naive: replace marker + following one div
            rest = html[start:]
            # drop old warn/verdict we inserted previously if present
            html = html[:start] + block + "\n<!-- /AUTO_GRADE -->" + ""
            # keep rest after first auto block's likely end — fallback append near h1
            html = report.read_text()
            html = _inject_after_h1(html, block + "\n<!-- /AUTO_GRADE -->")
    else:
        html = _inject_after_h1(html, block + "\n<!-- /AUTO_GRADE -->")
    report.write_text(html)


def _inject_after_h1(html: str, block: str) -> str:
    idx = html.find("</h1>")
    if idx < 0:
        return block + html
    insert_at = idx + len("</h1>")
    # strip any previous AUTO_GRADE block
    if "<!-- AUTO_GRADE -->" in html:
        s = html.find("<!-- AUTO_GRADE -->")
        e = html.find("<!-- /AUTO_GRADE -->")
        if e > s:
            html = html[:s] + html[e + len("<!-- /AUTO_GRADE -->") :]
            idx = html.find("</h1>")
            insert_at = idx + len("</h1>")
    return html[:insert_at] + "\n" + block + "\n" + html[insert_at:]


def write_hub(run_dir: Path, grades: list[dict[str, Any]]) -> None:
    hub = run_dir / "index.html"
    cards = []
    for g in grades:
        verdict = g["verdict"]
        cls = {"PASS": "ok", "WARN": "pend", "FAIL": "bad"}.get(verdict, "bad")
        first = g.get("first_fail") or "—"
        n_fail = sum(1 for i in g.get("issues") or [] if i["severity"] == "fail")
        n_warn = sum(1 for i in g.get("issues") or [] if i["severity"] == "warn")
        grid = g.get("grid") or {}
        cards.append(
            f"<a class='card' href='case{g['case']}/report/'>"
            f"<strong>Case {g['case']}</strong> "
            f"<span class='{cls}'>grade {verdict}</span>"
            f"<div style='color:#666;font-size:13px;margin-top:6px'>"
            f"first fail <b>{first}</b> · "
            f"grid {grid.get('rows')}×{grid.get('cols')} "
            f"(hint {grid.get('hint_rows')}×{grid.get('hint_cols')}) · "
            f"roi={g.get('roi')} · fails={n_fail} warns={n_warn}"
            f"</div></a>"
        )
    body = (
        "<p>Auto-grade (heuristic) over this bench run — "
        "flags obvious Step 1.1 / 1.2 / 1.5 issues without a human pass.</p>"
        + "".join(cards)
        + "<p style='margin-top:18px'><a href='./index.pipeline.html'>Pipeline PASS/FAIL hub</a> "
        "(original completion status)</p>"
    )
    # Preserve original hub as pipeline status if not already moved.
    pipeline_hub = run_dir / "index.pipeline.html"
    if hub.exists() and not pipeline_hub.exists():
        pipeline_hub.write_text(hub.read_text())
    # Reuse minimal style from an existing hub if present.
    style = ""
    if pipeline_hub.exists():
        raw = pipeline_hub.read_text()
        a = raw.find("<style>")
        b = raw.find("</style>")
        if a >= 0 and b > a:
            style = raw[a : b + len("</style>")]
    if not style:
        style = (
            "<style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:0 auto;"
            "padding:24px 16px;background:#f6f3ea;color:#1c2a2e}"
            ".card{display:block;padding:16px 18px;margin:12px 0;background:#fff;"
            "border:1px solid #ddd;border-radius:10px;text-decoration:none;color:inherit}"
            ".ok{color:#1a7f37;font-weight:700}.bad{color:#b00020;font-weight:700}"
            ".pend{color:#8a6d00;font-weight:700}</style>"
        )
    hub.write_text(
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'/>"
        "<title>Bench auto-grade</title>"
        f"{style}</head><body>"
        "<h1>Bench auto-grade</h1>"
        f"{body}</body></html>\n"
    )


def grade_run(run_dir: Path) -> dict[str, Any]:
    grades = []
    for case_dir in sorted(run_dir.glob("case*")):
        if not case_dir.is_dir():
            continue
        try:
            case_id = int(case_dir.name.replace("case", ""))
        except ValueError:
            continue
        g = grade_case(case_dir, case_id)
        grades.append(g)
        (case_dir / "report" / "grade.json").write_text(json.dumps(g, indent=2) + "\n")
        patch_case_report(case_dir, g)
        print(
            f"case {case_id}: {g['verdict']} first_fail={g.get('first_fail')} "
            f"issues={len(g.get('issues') or [])}"
        )
    payload = {"run": str(run_dir), "grades": grades}
    (run_dir / "grade.json").write_text(json.dumps(payload, indent=2) + "\n")
    write_hub(run_dir, grades)
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "run_dir",
        type=Path,
        help="Bench/clean run directory containing case26/…",
    )
    args = ap.parse_args()
    run_dir = args.run_dir.resolve()
    if not run_dir.exists():
        raise SystemExit(f"missing run dir: {run_dir}")
    grade_run(run_dir)
    print("GRADE_HUB", run_dir / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
