#!/usr/bin/env python3
"""Step-first bench hub for Murdoku async-pipeline.

Layout (under runs/bench/):
  index.html          — step picker
  step1.html …        — one page per major step; case switcher + substeps
  data.json           — catalog + per case×substep run metadata
  comments.json       — pending step×case notes (API-backed)
  cases/<id>/<sub>/   — artifact.jpg + meta.json

Stale = any tracked source file is newer than the recorded source_mtime_max
for that case×step (or case×substep). Rebuild with --refresh to recompute
stale flags without re-seeding.

Comments (agent sync — prefer API, no file download):
  curl -sS http://127.0.0.1:5329/api/health
  curl -sS http://127.0.0.1:5329/api/comments
  curl -sS -X POST http://127.0.0.1:5329/api/comments/<id>/consume
  python3 tools/bench_hub.py inbox
  python3 tools/bench_hub.py consume <id>   # or --all
"""

from __future__ import annotations

import argparse
import json
import shutil
import threading
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "runs" / "bench"
COMMENTS_PATH = BENCH / "comments.json"
DEFAULT_PORT = 5329
DEFAULT_BASE = f"http://127.0.0.1:{DEFAULT_PORT}"
_COMMENTS_LOCK = threading.Lock()

# Import case packs + substep contracts from the clean runner.
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_clean_cases import (  # noqa: E402
    CASES,
    STEP1_SUBSTEPS,
    STEP2_SUBSTEPS,
    STEP3_SUBSTEPS,
)

STEPS = [
    {
        "id": 1,
        "slug": "step1",
        "title": "Grid / warp",
        "handoff": "step1_warp/grid_handoff_warp.json",
        "sources": [
            "cv/step1_warp.py",
            "PIPELINE.md",
        ],
        "substeps": STEP1_SUBSTEPS,
    },
    {
        "id": 2,
        "slug": "step2",
        "title": "Borders / doors / rooms",
        "handoff": "step2_border/handoff.json",
        "sources": [
            "cv/step2_walls.py",
            "cv/step2_rooms.py",
            "PIPELINE.md",
        ],
        "substeps": STEP2_SUBSTEPS,
    },
    {
        "id": 3,
        "slug": "step3",
        "title": "Objects / cell inventory",
        "handoff": "step3_cells/handoff.json",
        "sources": [
            "cv/step3_page.py",
            "cv/step3_cmap.py",
            "PIPELINE.md",
        ],
        "substeps": STEP3_SUBSTEPS,
    },
    {
        "id": 4,
        "slug": "step4",
        "title": "People / portraits",
        "handoff": "step4_people/clues_handoff.json",
        "sources": [
            "cv/detect_people_pois.py",
            "PIPELINE.md",
        ],
        "substeps": [
            {
                "id": "4.1",
                "title": "People page",
                "what": "Full people / clues photograph.",
                "how": "Case prep — not computed.",
                "inp": "case START pack",
                "out": "step4_people_page.jpg",
                "asset": "step4_people_page.jpg",
            },
            {
                "id": "4.3",
                "title": "POI overlay",
                "what": "Name-anchored points of interest.",
                "how": "CV / agent on people page.",
                "inp": "4.1",
                "out": "step4_poi_overlay.jpg",
                "asset": "step4_poi_overlay.jpg",
            },
            {
                "id": "4.4",
                "title": "Portrait crops",
                "what": "Per-suspect portrait tiles.",
                "how": "Crop around POIs.",
                "inp": "4.3",
                "out": "step4_portraits.jpg",
                "asset": "step4_portraits.jpg",
            },
        ],
    },
    {
        "id": 5,
        "slug": "step5",
        "title": "Solve",
        "handoff": "step5_solve/summary.json",
        "sources": ["PIPELINE.md"],
        "substeps": [
            {
                "id": "5.1",
                "title": "Solve summary",
                "what": "Constraint solve + answer check.",
                "how": "Case-specific solver / west+solvelib.",
                "inp": "Steps 1–4 handoffs",
                "out": "summary.json",
                "asset": "step5_summary.json",
            },
        ],
    },
]


CSS = """
:root{
  --ink:#1c2a2e; --muted:#556; --line:#d8d2c4; --paper:#f6f3ea;
  --card:#fff; --ok:#1a7f37; --bad:#b00020; --warn:#8a6d00; --pend:#888;
  --accent:#2f5d50; --accent-soft:#e7f0ec;
}
*{box-sizing:border-box}
body{margin:0;font-family:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
  background:var(--paper);color:var(--ink);line-height:1.45}
.wrap{max-width:1100px;margin:0 auto;padding:28px 18px 72px}
nav.top{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:22px}
nav.top a{color:var(--accent);text-decoration:none;padding:6px 10px;border-radius:6px}
nav.top a:hover{background:var(--accent-soft)}
nav.top a.active{background:var(--accent);color:#fff}
h1{font-size:28px;margin:0 0 8px;letter-spacing:-.02em}
.lede{color:var(--muted);margin:0 0 22px;max-width:62ch}
.case-bar{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 18px;position:sticky;top:0;z-index:40;
  padding:10px 0 12px;background:color-mix(in srgb, var(--paper) 92%, transparent);
  backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);
  border-bottom:1px solid transparent}
.case-bar.is-stuck{border-bottom-color:var(--line)}
.case-bar button{appearance:none;border:1px solid var(--line);background:var(--card);
  color:var(--ink);padding:8px 12px;border-radius:8px;cursor:pointer;font:inherit}
.case-bar button.active{border-color:var(--accent);background:var(--accent-soft);
  box-shadow:inset 0 0 0 1px var(--accent)}
.case-bar .meta{font-size:13px;color:var(--muted);align-self:center;margin-left:6px}
.badge{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.03em;
  padding:2px 8px;border-radius:999px;border:1px solid var(--line);vertical-align:middle}
.badge.ok{color:var(--ok);border-color:#b7d8c0;background:#e7f5ea}
.badge.stale{color:var(--warn);border-color:#e0d09a;background:#fff6d8}
.badge.missing{color:var(--pend);background:#eee}
.badge.fresh{color:var(--ok);border-color:#b7d8c0;background:#e7f5ea}
.step-status{padding:12px 14px;border-radius:10px;background:var(--card);
  border:1px solid var(--line);margin:0 0 22px}
.substep{margin:0 0 28px;padding:16px 18px;background:var(--card);
  border:1px solid var(--line);border-radius:12px}
.substep h2{margin:0 0 6px;font-size:18px}
.substep .meta{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;
  font-size:13px;color:#445;margin:10px 0 14px}
.substep .meta b{color:var(--ink)}
figure{margin:0} img{max-width:100%;height:auto;border:1px solid var(--line);
  background:#fff;border-radius:8px;display:block}
figcaption{color:var(--muted);font-size:13px;margin-top:6px}
.card-grid{display:grid;gap:12px}
@media(min-width:720px){.card-grid{grid-template-columns:1fr 1fr}}
a.card{display:block;padding:16px 18px;background:var(--card);border:1px solid var(--line);
  border-radius:12px;text-decoration:none;color:inherit}
a.card:hover{border-color:var(--accent)}
a.card strong{display:block;font-size:18px;margin-bottom:4px}
a.card .sub{color:var(--muted);font-size:13px}
.placeholder{padding:28px;border:1px dashed var(--line);border-radius:8px;
  color:var(--pend);background:#faf8f2;text-align:center}
code{background:#eee;padding:1px 5px;border-radius:4px;font-size:0.92em}
.server-banner{display:none;padding:10px 14px;border-radius:8px;margin:0 0 16px;
  background:#fde8e8;border:1px solid #e0a0a0;color:#7a1020;font-size:14px}
.server-banner.show{display:block}
.substep-head{display:flex;align-items:flex-start;gap:10px;justify-content:space-between}
.substep-head h2{flex:1;margin:0}
.anno-btn{appearance:none;flex:0 0 auto;border:1px solid var(--line);background:#faf8f2;
  color:var(--ink);width:36px;height:36px;border-radius:999px;cursor:pointer;
  font:inherit;font-size:15px;line-height:1;padding:0;position:relative}
.anno-btn:hover,.anno-btn.open{border-color:var(--accent);background:var(--accent-soft)}
.anno-btn:disabled{opacity:.45;cursor:not-allowed}
.anno-btn .anno-count{position:absolute;top:-5px;right:-5px;min-width:16px;height:16px;
  padding:0 4px;border-radius:999px;background:var(--accent);color:#fff;
  font-size:10px;font-weight:700;line-height:16px;text-align:center}
.anno-btn .anno-count:empty,.anno-btn .anno-count[data-n="0"]{display:none}
.anno-panel{display:none;margin:12px 0 4px;padding:12px 14px;border:1px solid var(--accent);
  border-radius:10px;background:#f3f8f6}
.anno-panel.open{display:block}
.anno-panel textarea{width:100%;min-height:64px;resize:vertical;font:inherit;
  padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:#fff}
.anno-panel .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}
.anno-panel button.primary{appearance:none;font:inherit;padding:7px 12px;border-radius:8px;
  border:1px solid var(--accent);background:var(--accent);color:#fff;cursor:pointer}
.anno-panel button.primary:disabled{opacity:.5;cursor:not-allowed}
.anno-panel .status{font-size:13px;color:var(--muted)}
.anno-list{list-style:none;padding:0;margin:0 0 10px}
.anno-list li{padding:8px 10px;border:1px solid var(--line);border-radius:8px;
  margin:0 0 6px;background:#fff;font-size:14px}
.anno-list .when{color:var(--muted);font-size:12px;margin-top:4px}
.anno-list .empty{color:var(--pend);border-style:dashed;background:transparent}
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except FileNotFoundError:
        return None


def _source_mtimes(rel_paths: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for rel in rel_paths:
        p = ROOT / rel
        mt = _mtime(p)
        if mt is not None:
            out[rel] = mt
    return out


def _fig11_source(case_id: int) -> Path | None:
    """Same Fig 1.1 resolution as run_clean_cases (page > diag)."""
    cfg = CASES[case_id]
    start = cfg["start"]
    page = start.get("page")
    if page is not None and Path(page).exists():
        return Path(page)
    diag = start.get("diag")
    if diag is not None and Path(diag).exists():
        return Path(diag)
    return None


def _fig11_source_rel(case_id: int) -> str | None:
    src = _fig11_source(case_id)
    if src is None:
        return None
    try:
        return str(src.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(src)


def case_dir(case_id: int) -> Path:
    return BENCH / "cases" / str(case_id)


def substep_dir(case_id: int, sub_id: str) -> Path:
    return case_dir(case_id) / sub_id


def write_meta(
    case_id: int,
    sub_id: str,
    *,
    sources: list[str],
    asset_name: str,
    note: str | None = None,
) -> dict:
    d = substep_dir(case_id, sub_id)
    d.mkdir(parents=True, exist_ok=True)
    sm = _source_mtimes(sources)
    meta = {
        "case": case_id,
        "substep": sub_id,
        "ran_at": _utc_now(),
        "sources": sources,
        "source_mtimes": sm,
        "source_mtime_max": max(sm.values()) if sm else None,
        "asset": asset_name,
        "note": note,
    }
    (d / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def _empty_comments() -> dict:
    return {"version": 1, "pending": []}


def load_comments() -> dict:
    with _COMMENTS_LOCK:
        if not COMMENTS_PATH.exists():
            return _empty_comments()
        try:
            data = json.loads(COMMENTS_PATH.read_text())
        except json.JSONDecodeError:
            return _empty_comments()
        if not isinstance(data, dict):
            return _empty_comments()
        data.setdefault("version", 1)
        data.setdefault("pending", [])
        if not isinstance(data["pending"], list):
            data["pending"] = []
        return data


def save_comments(data: dict) -> None:
    with _COMMENTS_LOCK:
        BENCH.mkdir(parents=True, exist_ok=True)
        tmp = COMMENTS_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n")
        tmp.replace(COMMENTS_PATH)


def list_pending_comments(
    *, step: int | None = None, case: int | None = None, substep: str | None = None
) -> list[dict]:
    pending = list(load_comments().get("pending") or [])
    out = []
    for c in pending:
        if step is not None and int(c.get("step", -1)) != int(step):
            continue
        if case is not None and int(c.get("case", -1)) != int(case):
            continue
        if substep is not None and str(c.get("substep") or "") != str(substep):
            continue
        out.append(c)
    return out


def add_comment(
    *,
    step: int,
    case: int,
    text: str,
    substep: str | None = None,
) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty comment")
    if step not in {s["id"] for s in STEPS}:
        raise ValueError(f"unknown step {step}")
    if case not in CASES:
        raise ValueError(f"unknown case {case}")
    item = {
        "id": uuid.uuid4().hex[:12],
        "step": int(step),
        "case": int(case),
        "substep": substep or None,
        "text": text,
        "created_at": _utc_now(),
    }
    data = load_comments()
    data["pending"].append(item)
    save_comments(data)
    return item


def consume_comment(comment_id: str) -> dict | None:
    data = load_comments()
    pending = data.get("pending") or []
    keep = []
    found = None
    for c in pending:
        if str(c.get("id")) == str(comment_id):
            found = c
        else:
            keep.append(c)
    if found is None:
        return None
    data["pending"] = keep
    save_comments(data)
    return found


def consume_all_comments(
    *, step: int | None = None, case: int | None = None
) -> list[dict]:
    data = load_comments()
    pending = data.get("pending") or []
    kept = []
    taken = []
    for c in pending:
        match = True
        if step is not None and int(c.get("step", -1)) != int(step):
            match = False
        if case is not None and int(c.get("case", -1)) != int(case):
            match = False
        if match:
            taken.append(c)
        else:
            kept.append(c)
    data["pending"] = kept
    save_comments(data)
    return taken


def seed_step_1_1(case_ids: list[int]) -> None:
    """Drop prior bench artifacts and seed only Fig 1.1 per case."""
    preserved_comments = None
    if COMMENTS_PATH.exists():
        preserved_comments = COMMENTS_PATH.read_text()
    if BENCH.exists():
        shutil.rmtree(BENCH)
    BENCH.mkdir(parents=True)
    if preserved_comments is not None:
        COMMENTS_PATH.write_text(preserved_comments)

    for cid in case_ids:
        src = _fig11_source(cid)
        if src is None:
            print(f"case {cid}: no Fig 1.1 source — skipped", flush=True)
            continue
        rel = _fig11_source_rel(cid) or str(src)
        dest = substep_dir(cid, "1.1")
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest / "s1_1_start.jpg")
        write_meta(
            cid,
            "1.1",
            sources=[rel],
            asset_name="s1_1_start.jpg",
            note="seeded Fig 1.1 from case START pack (prep; not CV)",
        )
        print(f"case {cid}: seeded 1.1 ← {rel}", flush=True)


def _is_stale(meta: dict) -> bool:
    recorded = meta.get("source_mtime_max")
    if recorded is None:
        return False
    sources = meta.get("sources") or []
    current = _source_mtimes(list(sources))
    if not current:
        return False
    return max(current.values()) > float(recorded) + 0.001


def _load_sub_meta(case_id: int, sub_id: str) -> dict | None:
    p = substep_dir(case_id, sub_id) / "meta.json"
    if not p.exists():
        return None
    return json.loads(p.read_text())


def build_data(case_ids: list[int]) -> dict:
    cases = [{"id": cid, "name": CASES[cid]["name"]} for cid in case_ids]
    steps_out = []
    runs: dict[str, dict] = {}

    for step in STEPS:
        step_id = step["id"]
        steps_out.append(
            {
                "id": step_id,
                "slug": step["slug"],
                "title": step["title"],
                "sources": step["sources"],
                "substeps": [
                    {
                        "id": s["id"],
                        "title": s["title"],
                        "what": s["what"],
                        "how": s["how"],
                        "inp": s["inp"],
                        "out": s["out"],
                        "asset": s["asset"],
                    }
                    for s in step["substeps"]
                ],
            }
        )
        for cid in case_ids:
            key = str(cid)
            runs.setdefault(key, {})
            step_runs = []
            for sub in step["substeps"]:
                sid = sub["id"]
                meta = _load_sub_meta(cid, sid)
                asset_path = substep_dir(cid, sid) / sub["asset"]
                if meta is None or not asset_path.exists():
                    entry = {
                        "status": "missing",
                        "ran_at": None,
                        "stale": False,
                        "asset_url": None,
                        "note": None,
                    }
                else:
                    stale = _is_stale(meta)
                    entry = {
                        "status": "stale" if stale else "fresh",
                        "ran_at": meta.get("ran_at"),
                        "stale": stale,
                        "asset_url": f"cases/{cid}/{sid}/{sub['asset']}",
                        "note": meta.get("note"),
                        "sources": meta.get("sources"),
                    }
                    step_runs.append(meta.get("ran_at"))
                runs[key][sid] = entry

            # Step×case rollup: latest substep run; stale if any present substep
            # is stale OR step sources newer than newest run's recorded max.
            present = [
                runs[key][s["id"]]
                for s in step["substeps"]
                if runs[key][s["id"]]["status"] != "missing"
            ]
            if not present:
                roll = {
                    "status": "missing",
                    "ran_at": None,
                    "stale": False,
                    "n_present": 0,
                    "n_substeps": len(step["substeps"]),
                }
            else:
                ran_ats = [p["ran_at"] for p in present if p.get("ran_at")]
                any_stale = any(p["stale"] for p in present)
                # Also stale if step-level sources edited after last run.
                step_src_mt = _source_mtimes(step["sources"])
                step_src_max = max(step_src_mt.values()) if step_src_mt else None
                last = max(ran_ats) if ran_ats else None
                if last and step_src_max:
                    last_ts = datetime.fromisoformat(last.replace("Z", "+00:00")).timestamp()
                    if step_src_max > last_ts + 0.001:
                        any_stale = True
                roll = {
                    "status": "stale" if any_stale else "fresh",
                    "ran_at": last,
                    "stale": any_stale,
                    "n_present": len(present),
                    "n_substeps": len(step["substeps"]),
                }
            runs[key][f"step{step_id}"] = roll

    return {
        "generated_at": _utc_now(),
        "bench_root": str(BENCH.relative_to(ROOT)),
        "cases": cases,
        "steps": steps_out,
        "runs": runs,
    }


SERVER_BANNER_JS = r"""
(function(){
  const el = document.getElementById("server-banner");
  if (!el) return;
  function setDown(msg) {
    el.textContent = msg;
    el.classList.add("show");
  }
  function setUp() {
    el.classList.remove("show");
    el.textContent = "";
  }
  async function ping() {
    try {
      const r = await fetch("/api/health", { cache: "no-store" });
      if (!r.ok) throw new Error("bad status");
      const j = await r.json();
      if (!j.ok) throw new Error("not ok");
      setUp();
    } catch (e) {
      setDown("Bench API is down — comments will not sync. Restart with: python3 tools/bench_hub.py --serve");
    }
  }
  ping();
  setInterval(ping, 15000);
})();
"""


def _html_shell(title: str, body: str, *, active_step: int | None = None) -> str:
    links = ['<a href="index.html">Steps</a>']
    for s in STEPS:
        cls = ' class="active"' if active_step == s["id"] else ""
        links.append(f'<a href="{s["slug"]}.html"{cls}>Step {s["id"]}</a>')
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
        '<meta charset="utf-8"/>\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1"/>\n'
        f"<title>{title}</title>\n"
        f"<style>{CSS}</style>\n"
        "</head>\n<body>\n"
        '<div class="wrap">\n'
        f'<nav class="top">{"".join(links)}</nav>\n'
        '<div id="server-banner" class="server-banner" role="status"></div>\n'
        f"{body}\n"
        "</div>\n"
        "<script>\n"
        + SERVER_BANNER_JS
        + "\n</script>\n"
        "</body>\n</html>\n"
    )


def write_index(data: dict) -> None:
    cards = []
    for s in data["steps"]:
        # Aggregate across cases for the card blurb
        statuses = []
        for c in data["cases"]:
            roll = data["runs"][str(c["id"])].get(f"step{s['id']}", {})
            statuses.append(roll.get("status", "missing"))
        n_fresh = statuses.count("fresh")
        n_stale = statuses.count("stale")
        n_miss = statuses.count("missing")
        bits = []
        if n_fresh:
            bits.append(f"{n_fresh} fresh")
        if n_stale:
            bits.append(f"{n_stale} stale")
        if n_miss:
            bits.append(f"{n_miss} not run")
        cards.append(
            f'<a class="card" href="{s["slug"]}.html">'
            f'<strong>Step {s["id"]} — {s["title"]}</strong>'
            f'<div class="sub">{len(s["substeps"])} substeps · {", ".join(bits) or "empty"}</div>'
            f"</a>"
        )
    body = (
        "<h1>Pipeline bench</h1>"
        '<p class="lede">Organized by step. Open a step, switch cases, and check '
        "whether each case×step is fresh or stale after code edits.</p>"
        f'<div class="card-grid">{"".join(cards)}</div>'
        f'<p class="lede" style="margin-top:22px">Generated {_esc(data["generated_at"])}</p>'
    )
    (BENCH / "index.html").write_text(
        _html_shell("Pipeline bench", body), encoding="utf-8"
    )


def _esc(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


STEP_PAGE_JS = r"""
const data = window.BENCH_DATA;
const stepId = window.BENCH_STEP_ID;
const step = data.steps.find(s => s.id === stepId);
const params = new URLSearchParams(location.search);
let caseId = Number(params.get("case") || (data.cases[0] && data.cases[0].id));
let apiUp = true;
let pendingComments = [];
let openSubstep = null;

function fmtWhen(iso) {
  if (!iso) return "never";
  try {
    const d = new Date(iso);
    return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  } catch { return iso; }
}

function badge(status) {
  if (status === "fresh") return '<span class="badge fresh">fresh</span>';
  if (status === "stale") return '<span class="badge stale">stale</span>';
  return '<span class="badge missing">not run</span>';
}

function commentsForSub(subId) {
  return pendingComments.filter(c =>
    Number(c.step) === stepId &&
    Number(c.case) === caseId &&
    String(c.substep || "") === String(subId)
  );
}

function setCase(id) {
  caseId = id;
  openSubstep = null;
  const url = new URL(location.href);
  url.searchParams.set("case", String(id));
  history.replaceState(null, "", url);
  render();
  loadComments();
}

function renderCaseBar() {
  const bar = document.getElementById("case-bar");
  const counts = {};
  for (const c of pendingComments) {
    if (Number(c.step) !== stepId) continue;
    counts[c.case] = (counts[c.case] || 0) + 1;
  }
  bar.innerHTML = data.cases.map(c => {
    const roll = data.runs[String(c.id)][`step${stepId}`] || {};
    const cls = c.id === caseId ? "active" : "";
    const n = counts[c.id] || 0;
    const noteBadge = n ? ` <span class="badge stale">${n}</span>` : "";
    return `<button type="button" class="${cls}" data-case="${c.id}">` +
      `Case ${c.id}<br/><span style="font-size:12px;color:#556">${c.name}</span>` +
      ` ${badge(roll.status || "missing")}${noteBadge}</button>`;
  }).join("") + `<span class="meta" id="case-roll"></span>`;
  bar.querySelectorAll("button[data-case]").forEach(btn => {
    btn.addEventListener("click", () => setCase(Number(btn.dataset.case)));
  });
}

async function loadComments() {
  try {
    const r = await fetch(`/api/comments?step=${stepId}`, { cache: "no-store" });
    if (!r.ok) throw new Error("bad status");
    const j = await r.json();
    apiUp = true;
    pendingComments = j.comments || [];
  } catch (e) {
    apiUp = false;
    pendingComments = [];
  }
  renderCaseBar();
  updateAnnoUI();
}

function toggleAnno(subId) {
  openSubstep = (openSubstep === subId) ? null : subId;
  updateAnnoUI();
  if (openSubstep) {
    const ta = document.querySelector(`.anno-panel[data-sub="${CSS.escape(openSubstep)}"] textarea`);
    if (ta) ta.focus();
  }
}

function updateAnnoUI() {
  document.querySelectorAll(".anno-btn").forEach(btn => {
    const sub = btn.dataset.sub;
    const n = commentsForSub(sub).length;
    const count = btn.querySelector(".anno-count");
    if (count) {
      count.textContent = n ? String(n) : "";
      count.dataset.n = String(n);
    }
    btn.classList.toggle("open", openSubstep === sub);
    btn.disabled = !apiUp;
    btn.title = apiUp ? `Annotate Fig. ${sub}` : "API down — cannot annotate";
  });
  document.querySelectorAll(".anno-panel").forEach(panel => {
    const sub = panel.dataset.sub;
    const open = openSubstep === sub;
    panel.classList.toggle("open", open);
    if (!open) return;
    const list = panel.querySelector(".anno-list");
    const status = panel.querySelector(".status");
    const postBtn = panel.querySelector("button.primary");
    if (postBtn) postBtn.disabled = !apiUp;
    const mine = commentsForSub(sub);
    if (!apiUp) {
      if (status) status.textContent = "API down — notes will not sync.";
    } else if (status) {
      status.textContent = "";
    }
    if (!list) return;
    if (!mine.length) {
      list.innerHTML = `<li class="empty">No pending notes on Fig. ${sub} for this case.</li>`;
    } else {
      list.innerHTML = mine.map(c =>
        `<li><div>${_escJs(c.text)}</div>` +
        `<div class="when">${fmtWhen(c.created_at)} · id <code>${c.id}</code></div></li>`
      ).join("");
    }
  });
}

async function postAnno(subId) {
  const panel = document.querySelector(`.anno-panel[data-sub="${CSS.escape(subId)}"]`);
  if (!panel) return;
  const ta = panel.querySelector("textarea");
  const status = panel.querySelector(".status");
  const text = (ta && ta.value || "").trim();
  if (!text) {
    if (status) status.textContent = "Write a note first.";
    return;
  }
  try {
    const r = await fetch("/api/comments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ step: stepId, case: caseId, substep: subId, text }),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.error || ("HTTP " + r.status));
    }
    if (ta) ta.value = "";
    if (status) status.textContent = "Saved to agent inbox.";
    await loadComments();
  } catch (e) {
    if (status) status.textContent = "Failed: " + e.message;
  }
}

function render() {
  renderCaseBar();
  const c = data.cases.find(x => x.id === caseId) || data.cases[0];
  const roll = data.runs[String(caseId)][`step${stepId}`] || {};
  document.getElementById("case-roll").innerHTML =
    `Case ${caseId} · last run <b>${fmtWhen(roll.ran_at)}</b> · ` +
    `${roll.n_present || 0}/${roll.n_substeps || step.substeps.length} substeps ` +
    badge(roll.status || "missing");

  document.getElementById("step-status").innerHTML =
    `<b>Step ${stepId} × Case ${caseId} — ${c ? c.name : ""}</b><br/>` +
    `Last run: ${fmtWhen(roll.ran_at)} · ${badge(roll.status || "missing")}` +
    (roll.stale ? " — sources edited since this case last ran this step." : "") +
    `<div style="margin-top:8px;font-size:13px;color:#556">Tracked sources: ` +
    (step.sources || []).map(s => `<code>${s}</code>`).join(" ") +
    ` · click <b>✎</b> on a substep to leave a note</div>`;

  const root = document.getElementById("substeps");
  root.innerHTML = step.substeps.map(sub => {
    const r = data.runs[String(caseId)][sub.id] || { status: "missing" };
    const n = commentsForSub(sub.id).length;
    const img = r.asset_url
      ? `<figure><img src="${r.asset_url}" alt=""/><figcaption><b>Fig. ${sub.id}</b> — ${sub.title}</figcaption></figure>`
      : `<div class="placeholder">No artifact yet for Case ${caseId} · ${sub.id}</div>`;
    return `<section class="substep" id="fig-${sub.id}">
      <div class="substep-head">
        <h2>Fig. ${sub.id} — ${sub.title} ${badge(r.status)}</h2>
        <button type="button" class="anno-btn" data-sub="${sub.id}" aria-label="Annotate Fig. ${sub.id}">
          ✎<span class="anno-count" data-n="${n}">${n ? n : ""}</span>
        </button>
      </div>
      <div class="anno-panel" data-sub="${sub.id}">
        <ul class="anno-list"></ul>
        <textarea placeholder="Note for the agent about Fig. ${sub.id}…"></textarea>
        <div class="row">
          <button type="button" class="primary" data-post="${sub.id}">Add note</button>
          <span class="status"></span>
        </div>
      </div>
      <div style="font-size:13px;color:#556;margin-bottom:8px">
        Last run: <b>${fmtWhen(r.ran_at)}</b>
        ${r.note ? ` · ${_escJs(r.note)}` : ""}
      </div>
      <div class="meta">
        <b>What</b><span>${_escJs(sub.what)}</span>
        <b>How</b><span>${_escJs(sub.how)}</span>
        <b>Input</b><span>${_escJs(sub.inp)}</span>
        <b>Output</b><span><code>${_escJs(sub.out)}</code></span>
      </div>
      ${img}
    </section>`;
  }).join("");

  root.querySelectorAll(".anno-btn").forEach(btn => {
    btn.addEventListener("click", () => toggleAnno(btn.dataset.sub));
  });
  root.querySelectorAll("button[data-post]").forEach(btn => {
    btn.addEventListener("click", () => postAnno(btn.dataset.post));
  });
  updateAnnoUI();
}

function _escJs(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

(function stickCaseBar() {
  const bar = document.getElementById("case-bar");
  if (!bar || !("IntersectionObserver" in window)) return;
  const sentinel = document.createElement("div");
  sentinel.setAttribute("aria-hidden", "true");
  sentinel.style.cssText = "height:1px;margin:0;padding:0;";
  bar.parentNode.insertBefore(sentinel, bar);
  const io = new IntersectionObserver(([e]) => {
    bar.classList.toggle("is-stuck", !e.isIntersecting);
  }, { threshold: [1] });
  io.observe(sentinel);
})();

render();
loadComments();
"""


def write_step_pages(data: dict) -> None:
    data_js = json.dumps(data, indent=2)
    (BENCH / "data.json").write_text(data_js + "\n", encoding="utf-8")
    for step in data["steps"]:
        # Build without an f-string around STEP_PAGE_JS (it contains `{...}`).
        body = (
            f"<h1>Step {step['id']} — {_esc(step['title'])}</h1>\n"
            '<p class="lede">Switch cases to compare the same substeps. '
            "Fresh = artifact present and sources unchanged since last run; "
            "stale = code/fixtures edited after that run.</p>\n"
            '<div class="case-bar" id="case-bar"></div>\n'
            '<div class="step-status" id="step-status"></div>\n'
            '<div id="substeps"></div>\n'
            "<script>\n"
            f"window.BENCH_DATA = {data_js};\n"
            f"window.BENCH_STEP_ID = {step['id']};\n"
            + STEP_PAGE_JS
            + "\n</script>\n"
        )
        (BENCH / f"{step['slug']}.html").write_text(
            _html_shell(
                f"Step {step['id']} — {step['title']}",
                body,
                active_step=step["id"],
            ),
            encoding="utf-8",
        )


def write_hub(case_ids: list[int]) -> dict:
    data = build_data(case_ids)
    write_index(data)
    write_step_pages(data)
    print(f"HUB {BENCH / 'index.html'}", flush=True)
    return data


def drop_old_case_runs() -> None:
    """Remove prior case-centric clean_* bench outputs under runs/."""
    runs = ROOT / "runs"
    if not runs.exists():
        return
    removed = []
    for p in sorted(runs.iterdir()):
        if p.is_dir() and p.name.startswith("clean_"):
            shutil.rmtree(p)
            removed.append(p.name)
        if p.is_dir() and p.name.startswith("step1_"):
            shutil.rmtree(p)
            removed.append(p.name)
    # keep bench/; drop other large tmp report trees if present
    for name in removed:
        print(f"removed runs/{name}", flush=True)


def _json_response(handler: SimpleHTTPRequestHandler, code: int, payload: Any) -> None:
    raw = json.dumps(payload, indent=2).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(raw)


def _read_json_body(handler: SimpleHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length") or 0)
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


class BenchHandler(SimpleHTTPRequestHandler):
    """Static hub + comments API."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BENCH), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            _json_response(
                self,
                HTTPStatus.OK,
                {
                    "ok": True,
                    "bench": str(BENCH),
                    "pending_comments": len(list_pending_comments()),
                },
            )
            return
        if parsed.path == "/api/comments":
            qs = parse_qs(parsed.query)
            step = int(qs["step"][0]) if qs.get("step") else None
            case = int(qs["case"][0]) if qs.get("case") else None
            sub = qs["substep"][0] if qs.get("substep") else None
            comments = list_pending_comments(step=step, case=case, substep=sub)
            _json_response(
                self,
                HTTPStatus.OK,
                {"ok": True, "count": len(comments), "comments": comments},
            )
            return
        return super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        try:
            if path == "/api/comments":
                body = _read_json_body(self)
                item = add_comment(
                    step=int(body["step"]),
                    case=int(body["case"]),
                    text=str(body.get("text") or ""),
                    substep=(str(body["substep"]) if body.get("substep") else None),
                )
                _json_response(self, HTTPStatus.CREATED, {"ok": True, "comment": item})
                return
            if path == "/api/comments/consume/all":
                try:
                    body = _read_json_body(self)
                except json.JSONDecodeError:
                    body = {}
                taken = consume_all_comments(
                    step=int(body["step"]) if body.get("step") is not None else None,
                    case=int(body["case"]) if body.get("case") is not None else None,
                )
                _json_response(
                    self,
                    HTTPStatus.OK,
                    {"ok": True, "count": len(taken), "consumed": taken},
                )
                return
            if path.startswith("/api/comments/") and path.endswith("/consume"):
                cid = path[len("/api/comments/") : -len("/consume")].strip("/")
                if not cid or cid == "consume":
                    _json_response(
                        self,
                        HTTPStatus.BAD_REQUEST,
                        {"ok": False, "error": "missing comment id"},
                    )
                    return
                found = consume_comment(cid)
                if found is None:
                    _json_response(
                        self, HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"}
                    )
                    return
                _json_response(self, HTTPStatus.OK, {"ok": True, "consumed": found})
                return
        except (KeyError, ValueError, TypeError, json.JSONDecodeError) as e:
            _json_response(
                self, HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)}
            )
            return
        _json_response(self, HTTPStatus.NOT_FOUND, {"ok": False, "error": "not found"})


def serve(port: int = DEFAULT_PORT) -> None:
    if not BENCH.exists():
        raise SystemExit("no bench yet — run with --reset or --refresh first")
    if not (BENCH / "index.html").exists():
        write_hub([26, 27, 28, 29])
    if not COMMENTS_PATH.exists():
        save_comments(_empty_comments())
    httpd = ThreadingHTTPServer(("127.0.0.1", port), BenchHandler)
    print(f"BENCH http://127.0.0.1:{port}/  (API /api/health /api/comments)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", flush=True)


def _api_get(base: str, path: str) -> dict:
    url = base.rstrip("/") + path
    try:
        with urlopen(url, timeout=2.5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except URLError as e:
        raise SystemExit(
            f"WARN: bench server down at {base} ({e}). "
            f"Start with: python3 tools/bench_hub.py --serve"
        ) from e
    except TimeoutError as e:
        raise SystemExit(
            f"WARN: bench server timed out at {base}. "
            f"Start with: python3 tools/bench_hub.py --serve"
        ) from e


def _api_post(base: str, path: str, payload: dict | None = None) -> dict:
    url = base.rstrip("/") + path
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, method="POST")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urlopen(req, timeout=2.5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except URLError as e:
        raise SystemExit(
            f"WARN: bench server down at {base} ({e}). "
            f"Start with: python3 tools/bench_hub.py --serve"
        ) from e


def cmd_inbox(base: str, *, step: int | None, case: int | None) -> None:
    health = _api_get(base, "/api/health")
    if not health.get("ok"):
        raise SystemExit(f"WARN: bench health not ok: {health}")
    q = []
    if step is not None:
        q.append(f"step={step}")
    if case is not None:
        q.append(f"case={case}")
    path = "/api/comments" + (("?" + "&".join(q)) if q else "")
    data = _api_get(base, path)
    comments = data.get("comments") or []
    print(json.dumps({"ok": True, "count": len(comments), "comments": comments}, indent=2))
    if not comments:
        print("(inbox empty)", flush=True)


def cmd_consume(base: str, comment_id: str | None, *, all_pending: bool) -> None:
    _api_get(base, "/api/health")
    if all_pending:
        data = _api_post(base, "/api/comments/consume/all", {})
    else:
        if not comment_id:
            raise SystemExit("pass a comment id or --all")
        data = _api_post(base, f"/api/comments/{comment_id}/consume")
    print(json.dumps(data, indent=2))


def _fig11_path(case_id: int) -> Path:
    """Prefer bench artifact, else fixture START page/diag."""
    bench = substep_dir(case_id, "1.1") / "s1_1_start.jpg"
    if bench.exists():
        return bench
    src = _fig11_source(case_id)
    if src is None or not src.exists():
        raise FileNotFoundError(f"case {case_id}: no Fig 1.1 source")
    return src


def run_substep_1_2(case_id: int) -> dict:
    """Paper detect (Fig 1.2) from Fig 1.1 page photo."""
    import cv2
    import numpy as np

    sys.path.insert(0, str(ROOT / "cv"))
    from step1_warp import _draw_paper_overlay  # noqa: E402
    from step3_page import detect_paper_mask, flatten_gutter_shadow  # noqa: E402

    src = _fig11_path(case_id)
    page = cv2.imread(str(src))
    if page is None:
        raise FileNotFoundError(f"cannot read {src}")
    paper, paper_xywh, paper_meta = detect_paper_mask(page)
    # Early harsh-shadow lift (facing-page / gutter) inside the paper mask.
    # Fig 1.2 stays on the original photo; the experiment is a separate BA.
    flat, flat_meta = flatten_gutter_shadow(page, paper)
    viz = _draw_paper_overlay(page, paper, paper_xywh)

    dest = substep_dir(case_id, "1.2")
    dest.mkdir(parents=True, exist_ok=True)
    asset = "s1_2_paper.jpg"
    cv2.imwrite(str(dest / asset), viz)
    shadow_ba_asset = None
    if flat_meta.get("applied"):
        cv2.imwrite(str(dest / "s1_2_flat.jpg"), flat)
        # Standalone experiment: 1.1 | shadow-removed, no boxes.
        ba = np.hstack([page, flat])
        h, w = ba.shape[:2]
        bar_h = max(36, h // 40)
        bar = np.full((bar_h, w, 3), 24, np.uint8)
        cv2.putText(
            bar,
            "1.1 original",
            (16, int(bar_h * 0.72)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.9,
            (180, 255, 180),
            2,
            cv2.LINE_AA,
        )
        cv2.putText(
            bar,
            "shadow removed (alone)",
            (page.shape[1] + 16, int(bar_h * 0.72)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.9,
            (180, 255, 180),
            2,
            cv2.LINE_AA,
        )
        shadow_ba_asset = "s1_2_shadow_ba.jpg"
        cv2.imwrite(str(dest / shadow_ba_asset), np.vstack([bar, ba]))

    # Only code/fixtures that change the 1.2 paper artifact. Edits to
    # step1_warp / PIPELINE (later substeps) must not mark 1.2 stale.
    sources = ["cv/step3_page.py"]
    try:
        sources.append(str(src.resolve().relative_to(ROOT.resolve())))
    except ValueError:
        pass
    heal_bits = []
    if paper_meta.get("edge_heal"):
        side = paper_meta.get("edge_heal_side", "left")
        heal_bits.append(
            f"edge_heal[{side}] +{paper_meta.get('pixels_added', 0)}px "
            f"left_std {paper_meta.get('left_edge_std_before')}→{paper_meta.get('left_edge_std_after')}"
        )
    note = f"paper_xywh={paper_xywh} method={paper_meta.get('method')}"
    if heal_bits:
        note += " · " + "; ".join(heal_bits)
    if flat_meta.get("applied"):
        note += (
            f" · gutter_flat[{flat_meta.get('method')}] ΔL={flat_meta.get('delta')} "
            f"→ {shadow_ba_asset}"
        )
    elif flat_meta.get("reason"):
        note += f" · gutter_flat skipped ({flat_meta.get('reason')})"
    meta = write_meta(
        case_id,
        "1.2",
        sources=sources,
        asset_name=asset,
        note=note,
    )
    # Persist CV details beside the artifact for later substeps.
    (dest / "paper.json").write_text(
        json.dumps(
            {
                "paper_xywh": [int(v) for v in paper_xywh],
                "paper": paper_meta,
                "flatten": flat_meta,
                "flat_asset": "s1_2_flat.jpg" if flat_meta.get("applied") else None,
                "shadow_ba_asset": shadow_ba_asset,
                "input": str(src),
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"case {case_id}: 1.2 paper_xywh={paper_xywh} ← {src.name}"
        + (
            f" · flat ΔL={flat_meta.get('delta')} → {shadow_ba_asset}"
            if flat_meta.get("applied")
            else ""
        ),
        flush=True,
    )
    return meta


def _generated_deshadow_path(case_id: int) -> Path | None:
    """One-pass generated deshadow, when a cached agent result exists."""
    candidates = [
        substep_dir(case_id, "1.2b") / "agent_deshadow.jpg",
        substep_dir(case_id, "1.2") / "feather_sweep" / "agent_A1_soften.jpg",
        substep_dir(case_id, "1.2") / "agent_deshadow.jpg",
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def run_substep_1_2b(case_id: int) -> dict:
    """Fig 1.2b — stitch a generated deshadow into the original when needed."""
    import cv2
    import numpy as np

    sys.path.insert(0, str(ROOT / "cv"))
    from step3_page import (  # noqa: E402
        detect_paper_mask,
        gutter_shadow_delta,
        stitch_generated_shadow,
    )

    src = _fig11_path(case_id)
    page = cv2.imread(str(src))
    if page is None:
        raise FileNotFoundError(f"cannot read {src}")
    paper_path = substep_dir(case_id, "1.2") / "paper.json"
    if not paper_path.exists():
        raise FileNotFoundError(
            f"case {case_id}: missing 1.2/paper.json — run `bench_hub.py run 1.2` first"
        )
    paper, _xywh, _paper_meta = detect_paper_mask(page)
    gate = gutter_shadow_delta(page, paper)
    dest = substep_dir(case_id, "1.2b")
    dest.mkdir(parents=True, exist_ok=True)

    gen_path = _generated_deshadow_path(case_id)
    needed = float(gate.get("delta") or 0.0) >= 40.0
    applied = False
    reason = "shadow_not_needed"
    stitch_meta: dict = {}
    out = page
    if needed and gen_path is None:
        reason = "needed_but_no_generated_deshadow"
    elif needed and gen_path is not None:
        generated = cv2.imread(str(gen_path))
        if generated is None:
            reason = "generated_unreadable"
        else:
            out, stitch_meta = stitch_generated_shadow(page, generated, paper)
            applied = bool(stitch_meta.get("applied"))
            reason = str(stitch_meta.get("reason") or "stitched")
            if stitch_meta.get("mask") is not None:
                cv2.imwrite(
                    str(dest / "s1_2b_mask.jpg"),
                    (np.clip(stitch_meta["mask"], 0, 1) * 255).astype(np.uint8),
                )
            if stitch_meta.get("registered") is not None:
                cv2.imwrite(str(dest / "s1_2b_registered.jpg"), stitch_meta["registered"])
    if not applied:
        out = page

    asset = "s1_2b_shadow.jpg"
    cv2.imwrite(str(dest / asset), out)
    ba = np.hstack([page, out])
    bar_h = max(36, page.shape[0] // 40)
    bar = np.full((bar_h, ba.shape[1], 3), 24, np.uint8)
    cv2.putText(bar, "1.1 original", (16, int(bar_h * 0.72)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (180, 255, 180), 2, cv2.LINE_AA)
    cv2.putText(
        bar,
        "1.2b shadow stitch" if applied else "1.2b unchanged",
        (page.shape[1] + 16, int(bar_h * 0.72)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (180, 255, 180),
        2,
        cv2.LINE_AA,
    )
    cv2.imwrite(str(dest / "s1_2b_shadow_ba.jpg"), np.vstack([bar, ba]))

    payload = {
        "applied": applied,
        "needed": needed,
        "reason": reason,
        "gate": gate,
        "generated": str(gen_path) if gen_path else None,
        "stitch": {k: v for k, v in stitch_meta.items() if k not in ("mask", "registered")},
        "asset": asset,
        "input": str(src),
    }
    (dest / "shadow.json").write_text(json.dumps(payload, indent=2) + "\n")

    sources = ["cv/step3_page.py"]
    try:
        sources.append(str(src.resolve().relative_to(ROOT.resolve())))
    except ValueError:
        pass
    if gen_path is not None:
        try:
            sources.append(str(gen_path.resolve().relative_to(ROOT.resolve())))
        except ValueError:
            sources.append(str(gen_path))
    note = (
        f"applied={applied} needed={needed} reason={reason} "
        f"delta={gate.get('delta')} cover={stitch_meta.get('cover_frac')}"
    )
    meta = write_meta(case_id, "1.2b", sources=sources, asset_name=asset, note=note)
    print(f"case {case_id}: 1.2b {note}", flush=True)
    return meta


def _load_page_and_paper(case_id: int) -> tuple:
    """Return (page_bgr, paper_xywh, paper_meta, page_path, page_viz).

    `page_bgr` is the 1.2b shadow-stitched page when that step applied,
    otherwise the original Fig 1.1 photo. `page_viz` matches `page_bgr`.
    """
    import cv2

    src = _fig11_path(case_id)
    page = cv2.imread(str(src))
    if page is None:
        raise FileNotFoundError(f"cannot read {src}")
    paper_path = substep_dir(case_id, "1.2") / "paper.json"
    if not paper_path.exists():
        raise FileNotFoundError(
            f"case {case_id}: missing 1.2/paper.json — run `bench_hub.py run 1.2` first"
        )
    pdata = json.loads(paper_path.read_text())
    paper_xywh = [int(v) for v in pdata["paper_xywh"]]
    paper_meta = pdata.get("paper") or {}
    shadow_meta_path = substep_dir(case_id, "1.2b") / "shadow.json"
    shadow_img_path = substep_dir(case_id, "1.2b") / "s1_2b_shadow.jpg"
    if shadow_meta_path.exists() and shadow_img_path.exists():
        sdata = json.loads(shadow_meta_path.read_text())
        if sdata.get("applied"):
            loaded = cv2.imread(str(shadow_img_path))
            if loaded is not None and loaded.shape[:2] == page.shape[:2]:
                page = loaded
                src = shadow_img_path
    page_viz = page
    return page, paper_xywh, paper_meta, src, page_viz


def _locate_schematic_in_paper(
    page,
    paper_xywh: list[int],
    *,
    hint_rows: int,
    hint_cols: int,
    schematic_xywh: list[int] | None,
) -> dict:
    """Same locate policy as step1_warp.run (1.3)."""
    import numpy as np

    sys.path.insert(0, str(ROOT / "cv"))
    from step1_warp import locate_schematic_crop  # noqa: E402

    px, py, pw, ph = [int(v) for v in paper_xywh]
    paper_roi = page[py : py + ph, px : px + pw]
    if schematic_xywh is not None and len(schematic_xywh) == 4:
        x0_c, y0_c, cw_c, ch_c = [int(v) for v in schematic_xywh]
        return {
            "coarse_xywh": [x0_c, y0_c, cw_c, ch_c],
            "locate_band": "locked",
            "crop_meta": {
                "roi": "schematic_xywh_locked",
                "locked_by": "agent",
                "aspect_err": 0.0,
                "cell_err": 0.0,
                "frac": 0.0,
                "locate_band": "locked",
                "paper_xywh": paper_xywh,
            },
        }

    search_rois: list[tuple[str, object, int, int]] = [
        ("paper", paper_roi, px, py),
    ]
    y_cut = int(0.42 * ph)
    if ph - y_cut >= 120:
        bot = paper_roi[y_cut:, :]
        search_rois.append(("paper_bottom", bot, px, py + y_cut))
        for frac, tag in ((0.78, "paper_bottom_L78"), (0.70, "paper_bottom_L70")):
            x_cut = int(frac * pw)
            if x_cut >= 160:
                search_rois.append((tag, bot[:, :x_cut], px, py + y_cut))

    # Prefer successful bottom* bands over full-paper (cmap+schematic can
    # score a better aspect_err than the schematic alone — Case 28).
    best_bottom: tuple | None = None
    best_any: tuple | None = None
    last_err: Exception | None = None
    for band_name, roi_img, ox, oy in search_rois:
        try:
            x0_l, y0_l, bw, bh, meta = locate_schematic_crop(
                roi_img, rows=hint_rows, cols=hint_cols
            )
            ax, ay = int(x0_l + ox), int(y0_l + oy)
            if meta.get("outer_hl") is not None:
                meta["outer_hl"] = [
                    float(meta["outer_hl"][0]) + oy,
                    float(meta["outer_hl"][1]) + oy,
                ]
            if meta.get("outer_vl") is not None:
                meta["outer_vl"] = [
                    float(meta["outer_vl"][0]) + ox,
                    float(meta["outer_vl"][1]) + ox,
                ]
            err = float(meta.get("aspect_err", meta.get("cell_err", 1.0)))
            cand = (err, band_name, ax, ay, int(bw), int(bh), meta)
            if best_any is None or cand[0] < best_any[0]:
                best_any = cand
            if band_name.startswith("paper_bottom"):
                if best_bottom is None or cand[0] < best_bottom[0]:
                    best_bottom = cand
            last_err = None
        except Exception as e:
            last_err = e
            continue
    best = best_bottom if best_bottom is not None else best_any
    if best is None:
        raise RuntimeError(
            f"schematic locate failed (tried {[n for n, *_ in search_rois]}): {last_err}"
        )
    err, band, x0_c, y0_c, cw_c, ch_c, crop_meta = best
    crop_meta = {
        **crop_meta,
        "locate_aspect_err": float(err),
        "locate_band": band,
        "paper_xywh": paper_xywh,
    }
    return {
        "coarse_xywh": [int(x0_c), int(y0_c), int(cw_c), int(ch_c)],
        "locate_band": band,
        "crop_meta": crop_meta,
    }


def run_substep_1_3(case_id: int) -> dict:
    """Fig 1.3 — floating parchment scrap inside 1.2 paper."""
    import cv2

    sys.path.insert(0, str(ROOT / "cv"))
    from step1_warp import detect_schematic_parchment, draw_page_box  # noqa: E402
    from step3_page import detect_paper_mask  # noqa: E402

    page, paper_xywh, _paper_meta, src, page_viz = _load_page_and_paper(case_id)
    paper_mask, _xywh_live, _ = detect_paper_mask(page)
    cfg = CASES[case_id]
    locked = cfg.get("schematic_xywh")
    found = detect_schematic_parchment(
        page,
        paper_mask,
        paper_xywh,
        rows=int(cfg["rows"]),
        cols=int(cfg["cols"]),
        schematic_xywh=list(locked) if locked else None,
    )
    # Orange box = ink core + thin pad, clamped to parchment (not full scrap).
    # Draw on the 1.2b page so the shadow stitch is visible when it applied.
    xywh = [int(v) for v in (found.get("tight_xywh") or found["parchment_xywh"])]
    viz = draw_page_box(page_viz, tuple(xywh), (255, 180, 0), 2)

    dest = substep_dir(case_id, "1.3")
    dest.mkdir(parents=True, exist_ok=True)
    asset = "s1_3_coarse_roi.jpg"
    cv2.imwrite(str(dest / asset), viz)
    # Optional mask for debug / later substeps (not a happy-path fig).
    cv2.imwrite(str(dest / "parchment_mask.png"), found["parchment_mask"])
    crop_meta = dict(found.get("crop_meta") or {})
    crop_meta["outer_hl"] = found["outer_hl"]
    crop_meta["outer_vl"] = found["outer_vl"]
    crop_meta["core_xywh"] = found["core_xywh"]
    crop_meta["parchment_xywh"] = found["parchment_xywh"]
    crop_meta["method"] = found.get("method")
    crop_meta["grow_steps"] = found.get("grow_steps")
    payload = {
        "coarse_xywh": xywh,
        "tight_xywh": xywh,
        "parchment_xywh": found["parchment_xywh"],
        "core_xywh": found["core_xywh"],
        "outer_hl": found["outer_hl"],
        "outer_vl": found["outer_vl"],
        "locate_band": found["locate_band"],
        "crop_meta": crop_meta,
        "paper_xywh": paper_xywh,
        "hint_rows": int(cfg["rows"]),
        "hint_cols": int(cfg["cols"]),
        "method": found.get("method"),
        "grow_steps": found.get("grow_steps"),
        "input": str(src),
    }
    (dest / "coarse.json").write_text(json.dumps(payload, indent=2) + "\n")

    sources = ["cv/step1_warp.py", "PIPELINE.md"]
    try:
        sources.append(str(src.resolve().relative_to(ROOT.resolve())))
    except ValueError:
        pass
    note = (
        f"tight={xywh} core={found['core_xywh']} "
        f"parch={found['parchment_xywh']} band={found['locate_band']}"
    )
    meta = write_meta(
        case_id, "1.3", sources=sources, asset_name=asset, note=note
    )
    print(
        f"case {case_id}: 1.3 parchment={xywh} band={found['locate_band']}",
        flush=True,
    )
    return meta


def run_substep_1_4(case_id: int) -> dict:
    """Ruled outer borders (Fig 1.4) from 1.3 parchment / diagram core."""
    import cv2
    import numpy as np

    sys.path.insert(0, str(ROOT / "cv"))
    from step1_warp import (  # noqa: E402
        _snap_outers_to_ruled,
        detect_peaks_in_image,
        draw_ruled_outers_page,
    )

    page, _paper_xywh, _paper_meta, src, page_viz = _load_page_and_paper(case_id)
    coarse_path = substep_dir(case_id, "1.3") / "coarse.json"
    if not coarse_path.exists():
        raise FileNotFoundError(
            f"case {case_id}: missing 1.3/coarse.json — run `bench_hub.py run 1.3` first"
        )
    coarse = json.loads(coarse_path.read_text())
    x0, y0, cw, ch = [int(v) for v in coarse["coarse_xywh"]]
    crop_meta = coarse.get("crop_meta") or {}
    hint_rows = int(coarse.get("hint_rows") or CASES[case_id]["rows"])
    hint_cols = int(coarse.get("hint_cols") or CASES[case_id]["cols"])
    n_h, n_v = hint_rows + 1, hint_cols + 1

    # Prefer outers from 1.3; re-snap with inward-ink preference (shadow loses).
    loc_hl = coarse.get("outer_hl") or crop_meta.get("outer_hl")
    loc_vl = coarse.get("outer_vl") or crop_meta.get("outer_vl")
    crop = page[y0 : y0 + ch, x0 : x0 + cw]
    source = "parchment_core"
    if loc_hl is not None and loc_vl is not None:
        hl, vl, g, hm, vm = detect_peaks_in_image(crop, n_h, n_v)
        # Seed outers from 1.3, then snap (bottom/right prefer inward ink).
        hl = np.asarray(hl, float)
        vl = np.asarray(vl, float)
        hl[0] = float(loc_hl[0] - y0)
        hl[-1] = float(loc_hl[1] - y0)
        vl[0] = float(loc_vl[0] - x0)
        vl[-1] = float(loc_vl[1] - x0)
        hl, vl = _snap_outers_to_ruled(g, hm, vm, hl, vl)
        outer_hl = [float(hl[0] + y0), float(hl[-1] + y0)]
        outer_vl = [float(vl[0] + x0), float(vl[-1] + x0)]
    else:
        source = "redetect_in_parchment"
        hl, vl, g, hm, vm = detect_peaks_in_image(crop, n_h, n_v)
        hl, vl = _snap_outers_to_ruled(g, hm, vm, hl, vl)
        outer_hl = [float(hl[0] + y0), float(hl[-1] + y0)]
        outer_vl = [float(vl[0] + x0), float(vl[-1] + x0)]

    viz = draw_ruled_outers_page(page_viz, outer_hl, outer_vl)
    dest = substep_dir(case_id, "1.4")
    dest.mkdir(parents=True, exist_ok=True)
    asset = "s1_4_ruled_outers.jpg"
    cv2.imwrite(str(dest / asset), viz)
    payload = {
        "outer_hl": outer_hl,
        "outer_vl": outer_vl,
        "source": source,
        "coarse_xywh": [x0, y0, cw, ch],
        "parchment_xywh": coarse.get("parchment_xywh") or [x0, y0, cw, ch],
        "core_xywh": coarse.get("core_xywh"),
        "hint_rows": hint_rows,
        "hint_cols": hint_cols,
        "input": str(src),
    }
    (dest / "outers.json").write_text(json.dumps(payload, indent=2) + "\n")

    sources = ["cv/step1_warp.py", "PIPELINE.md"]
    try:
        sources.append(str(src.resolve().relative_to(ROOT.resolve())))
    except ValueError:
        pass
    note = (
        f"outers hl={[round(v,1) for v in outer_hl]} "
        f"vl={[round(v,1) for v in outer_vl]} source={source}"
    )
    meta = write_meta(
        case_id, "1.4", sources=sources, asset_name=asset, note=note
    )
    print(
        f"case {case_id}: 1.4 outers source={source} "
        f"hl={[round(v,1) for v in outer_hl]} vl={[round(v,1) for v in outer_vl]}",
        flush=True,
    )
    return meta


def run_substep(sub_id: str, case_ids: list[int]) -> None:
    runners = {
        "1.2": run_substep_1_2,
        "1.2b": run_substep_1_2b,
        "1.3": run_substep_1_3,
        "1.4": run_substep_1_4,
    }
    # Allow "1.3,1.4" or "1.3".
    parts = [p.strip() for p in str(sub_id).split(",") if p.strip()]
    unknown = [p for p in parts if p not in runners]
    if unknown:
        raise SystemExit(
            f"unsupported substep {unknown!r}; available: {', '.join(sorted(runners))}"
        )
    for sid in parts:
        fn = runners[sid]
        for cid in case_ids:
            fn(cid)
    write_hub(case_ids)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cases", default="28,29")
    ap.add_argument(
        "--reset",
        action="store_true",
        help="Wipe prior clean_* runs and reseeds bench with only Step 1.1",
    )
    ap.add_argument(
        "--refresh",
        action="store_true",
        help="Rebuild HTML + stale flags from existing case artifacts (no reseed)",
    )
    ap.add_argument(
        "--serve",
        action="store_true",
        help=f"Serve hub + comments API on 127.0.0.1:{DEFAULT_PORT}",
    )
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument(
        "--base",
        default=DEFAULT_BASE,
        help="Bench base URL for inbox/consume (default http://127.0.0.1:5329)",
    )
    sub = ap.add_subparsers(dest="cmd")
    p_inbox = sub.add_parser("inbox", help="List pending comments via API (warns if down)")
    p_inbox.add_argument("--step", type=int)
    p_inbox.add_argument("--case", type=int)
    p_consume = sub.add_parser("consume", help="Consume (delete) comment(s) via API")
    p_consume.add_argument("id", nargs="?", help="Comment id")
    p_consume.add_argument("--all", action="store_true", help="Consume all pending")
    p_run = sub.add_parser("run", help="Run a bench substep for selected cases")
    p_run.add_argument(
        "substep",
        help="Substep id to run (e.g. 1.2)",
    )
    p_run.add_argument(
        "--cases",
        default="28,29",
        help="Comma-separated case ids (overrides top-level --cases for this command)",
    )
    args = ap.parse_args()
    # Subcommands may override --cases (argparse keeps the last defined attr).
    cases_arg = getattr(args, "cases", "28,29")
    case_ids = [int(x) for x in str(cases_arg).split(",") if x.strip()]
    for cid in case_ids:
        if cid not in CASES:
            raise SystemExit(f"unknown case {cid}")

    if args.cmd == "inbox":
        cmd_inbox(args.base, step=args.step, case=args.case)
        return
    if args.cmd == "consume":
        cmd_consume(args.base, args.id, all_pending=args.all)
        return
    if args.cmd == "run":
        run_substep(str(args.substep), case_ids)
        return

    if args.serve:
        if not (BENCH / "index.html").exists():
            write_hub(case_ids)
        serve(args.port)
        return

    if args.reset:
        drop_old_case_runs()
        seed_step_1_1(case_ids)
        write_hub(case_ids)
        return

    if args.refresh or BENCH.exists():
        if not BENCH.exists():
            raise SystemExit("no bench yet — run with --reset first")
        write_hub(case_ids)
        return

    # Default: seed if empty, else refresh
    seed_step_1_1(case_ids)
    write_hub(case_ids)


if __name__ == "__main__":
    main()
