#!/usr/bin/env python3
"""Compare fresh pipeline handoffs against Case 28 golden locks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np


def _load(path: Path) -> Any:
    return json.loads(path.read_text())


def walls_report(pred: dict, gold: dict) -> dict:
    Hb_p = np.asarray(pred["Hb"], np.uint8)
    Vb_p = np.asarray(pred["Vb"], np.uint8)
    Hb_g = np.asarray(gold["Hb"], np.uint8)
    Vb_g = np.asarray(gold["Vb"], np.uint8)
    return {
        "Hb_agree": int((Hb_p == Hb_g).sum()),
        "Hb_total": int(Hb_g.size),
        "Hb_hamming": int((Hb_p != Hb_g).sum()),
        "Hb_counts": [int(Hb_p.sum()), int(Hb_g.sum())],
        "Vb_agree": int((Vb_p == Vb_g).sum()),
        "Vb_total": int(Vb_g.size),
        "Vb_hamming": int((Vb_p != Vb_g).sum()),
        "Vb_counts": [int(Vb_p.sum()), int(Vb_g.sum())],
        "thr_pred": pred.get("thr"),
        "thr_gold": gold.get("thr"),
    }


def doors_report(pred_doors: list, gold_doors: list) -> dict:
    def key(d):
        return (d.get("kind"), int(d["r"]), int(d["c"]))

    ps, gs = {key(d) for d in pred_doors}, {key(d) for d in gold_doors}
    return {
        "pred": sorted(ps),
        "gold": sorted(gs),
        "missing": sorted(gs - ps),
        "extra": sorted(ps - gs),
        "ok": ps == gs,
    }


def rooms_report(pred_rooms: list, gold_rooms: list) -> dict:
    def sizes(rooms):
        return sorted(int(r.get("size") or len(r.get("cells") or [])) for r in rooms)

    def cell_sets(rooms):
        return {frozenset(r.get("cells") or []) for r in rooms}

    ps, gs = sizes(pred_rooms), sizes(gold_rooms)
    return {
        "sizes_pred": ps,
        "sizes_gold": gs,
        "sizes_ok": ps == gs,
        "sets_ok": cell_sets(pred_rooms) == cell_sets(gold_rooms),
    }


def objects_report(pred: dict, gold: dict) -> dict:
    def norm(objs):
        out = []
        for o in objs:
            cells = o.get("cells") or [o["cell"]]
            out.append((o["kind"], tuple(sorted(cells))))
        return sorted(out)

    po, go = norm(pred.get("objects") or []), norm(gold.get("objects") or [])
    return {
        "counts_pred": pred.get("counts"),
        "counts_gold": gold.get("counts"),
        "counts_ok": pred.get("counts") == gold.get("counts"),
        "set_ok": po == go,
        "n_pred": len(po),
        "n_gold": len(go),
        "missing": [x for x in go if x not in po][:10],
        "extra": [x for x in po if x not in go][:10],
    }


def people_report(pred: dict, gold: dict) -> dict:
    def names(d):
        return [s["name"] for s in d.get("suspects") or []]

    pn, gn = names(pred), names(gold)
    return {
        "names_ok": pn == gn,
        "victim_ok": pred.get("victim") == gold.get("victim"),
        "outlaw_ok": pred.get("outlawCount") == gold.get("outlawCount"),
        "caseClues_ok": pred.get("caseClues") == gold.get("caseClues"),
        "clues_ok": all(
            (a.get("clue") == b.get("clue") and bool(a.get("isVictim")) == bool(b.get("isVictim")))
            for a, b in zip(pred.get("suspects") or [], gold.get("suspects") or [])
        )
        if len(pn) == len(gn)
        else False,
        "portrait_matched": pred.get("portrait_matched"),
        "portrait_missing": pred.get("portrait_missing"),
    }


def portraits_poi_report(poi: dict, expected_names: list[str]) -> dict:
    matched = set(poi.get("matched") or [])
    missing = [n for n in expected_names if n not in matched]
    return {
        "matched_n": len(matched),
        "expected_n": len(expected_names),
        "missing": missing,
        "interp": poi.get("missing") or [],
        "ok": not missing and not (poi.get("missing") or []),
        "side_main": poi.get("side_main"),
        "side_right": poi.get("side_right"),
    }
