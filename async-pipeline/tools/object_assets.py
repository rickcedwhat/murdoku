#!/usr/bin/env python3
"""Shared object assets: save once, reuse by kind across cases."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "public" / "objects"
LIBRARY = PUBLIC / "library"
CATALOG = LIBRARY / "catalog.json"

ALIASES = {
    "horses": "horse",
    "crates": "crate",
    "box": "crate",
    "boxes": "crate",
    "cacti": "cactus",
    "cactuses": "cactus",
    "shelves": "shelf",
    "bookshelf": "shelf",
    "bookshelves": "shelf",
    "bushes": "bush",
    "shrubs": "shrub",
    "trees": "tree",
    "barrels": "barrel",
    "sacks": "sack",
    "rocks": "rock",
    "boulders": "boulder",
    "statues": "statue",
    "coffins": "coffin",
    "tombstones": "tombstone",
    "pianos": "piano",
    "registers": "register",
    "cash-register": "register",
    "weapon-rack": "weapons-rack",
    "weapons-racks": "weapons-rack",
    "hay-bale": "hay",
    "bale-of-hay": "hay",
    "mud-puddle": "mud",
    "fish-pot": "cauldron",
    "alchemy-table": "alchemy",
    "coal-pile": "coal",
}

EXISTING = {
    "raft": "/objects/pirate-raft.png",
    "blood": "/objects/library/blood.svg",
    "hammock": "/objects/pirate-hammock.svg",
    "cannon": "/objects/pirate-cannon.png",
    "chest": "/objects/egypt-chest.png",
    "rope": "/objects/pirate-rope.svg",
    "shark": "/objects/pirate-shark.svg",
    "palm-tree": "/objects/pirate-palm-tree.png",
    "horse": "/objects/medieval-horse.png",
    "cactus": "/objects/wild-west-cactus.svg",
    "shelf": "/objects/wild-west-shelf.svg",
    "barrel": "/objects/medieval-barrel.svg",
    "sack": "/objects/wild-west-sack.svg",
    "basket": "/objects/egypt-basket.png",
    "safe": "/objects/wild-west-safe.svg",
    "tombstone": "/objects/wild-west-tombstone.svg",
    "bush": "/objects/wild-west-bush.svg",
    "coffin": "/objects/wild-west-coffin.svg",
    "buffalo": "/objects/wild-west-buffalo.svg",
    "carriage": "/objects/wild-west-carriage.svg",
    "ox": "/objects/wild-west-ox.svg",
    "hay": "/objects/wild-west-hay.svg",
    "campfire": "/objects/wild-west-campfire.svg",
    "dynamite": "/objects/wild-west-dynamite.svg",
    "coal": "/objects/wild-west-coal.svg",
    "tracks": "/objects/wild-west-tracks.svg",
    "shovel": "/objects/wild-west-shovel.svg",
    "piano": "/objects/wild-west-piano.png",
    "cow": "/objects/medieval-cow.svg",
    "pig": "/objects/medieval-pig.svg",
    "boar": "/objects/medieval-boar.png",
    "jar": "/objects/medieval-jar.svg",
    "cauldron": "/objects/medieval-jar.svg",
    "pot": "/objects/medieval-pot.png",
    "statue": "/objects/medieval-statue.png",
    "rock": "/objects/medieval-rock.png",
    "rubble": "/objects/medieval-rock.png",
    "well": "/objects/medieval-well.svg",
    "house": "/objects/medieval-house.svg",
    "catapult": "/objects/medieval-catapult.svg",
    "mud": "/objects/medieval-mud.svg",
    "alchemy": "/objects/medieval-alchemy.svg",
    "time-machine": "/objects/medieval-time-machine.svg",
    "waterwheel": "/objects/medieval-waterwheel.png",
    "weapons-rack": "/objects/weapons-rack.png",
    "crate": "/objects/library/crate.svg",
    "tree": "/objects/library/tree.svg",
    "shrub": "/objects/library/shrub.svg",
    "boulder": "/objects/library/boulder.svg",
    "register": "/objects/library/register.svg",
}

BUILTIN_ART = {"chair", "bed", "carpet", "desk", "table", "tv", "plant", "bookcase", "bar"}
SKIP_IDS = {"chair", "bed", "carpet", "desk", "table", "tv", "plant", "bookcase", "window", "door"}


def canonical_kind(value: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", str(value or "").lower()).strip("-")
    return ALIASES.get(text, text or "object")


def public_path(sprite: str) -> Path:
    clean = sprite.split("?", 1)[0]
    if not clean.startswith("/objects/"):
        return Path()
    return ROOT / "public" / clean.lstrip("/")


def sprite_exists(sprite: str | None) -> bool:
    if not sprite:
        return False
    path = public_path(sprite)
    return bool(path) and path.is_file()


def read_catalog() -> dict:
    if CATALOG.exists():
        try:
            payload = json.loads(CATALOG.read_text())
            if isinstance(payload, dict) and isinstance(payload.get("assets"), dict):
                return payload
        except json.JSONDecodeError:
            pass
    return {"version": 1, "assets": {}}


def write_catalog(catalog: dict) -> None:
    LIBRARY.mkdir(parents=True, exist_ok=True)
    CATALOG.write_text(json.dumps(catalog, indent=2) + "\n")


def record_asset(kind: str, name: str, sprite: str, source: str) -> str:
    catalog = read_catalog()
    catalog["assets"][kind] = {"name": name, "sprite": sprite, "source": source}
    write_catalog(catalog)
    return sprite


def seed_catalog() -> dict:
    LIBRARY.mkdir(parents=True, exist_ok=True)
    catalog = read_catalog()
    changed = False
    for kind, sprite in EXISTING.items():
        if kind in catalog["assets"] and sprite_exists(catalog["assets"][kind].get("sprite")):
            continue
        if sprite_exists(sprite):
            catalog["assets"][kind] = {
                "name": kind.replace("-", " ").title(),
                "sprite": sprite,
                "source": "existing" if not sprite.startswith("/objects/library/") else "created",
            }
            changed = True
    if changed or not CATALOG.exists():
        write_catalog(catalog)
    return catalog


def generic_svg(kind: str, name: str) -> str:
    label = (name or kind).replace("&", "and")
    hue = sum(ord(ch) for ch in kind) % 360
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" aria-label="{label}">\n'
        f'  <ellipse cx="50" cy="88" rx="28" ry="6" fill="#2a2523" opacity=".22"/>\n'
        f'  <rect x="22" y="24" width="56" height="56" rx="12" fill="hsl({hue} 38% 62%)" '
        f'stroke="#40372e" stroke-width="3.4"/>\n'
        f'  <circle cx="50" cy="48" r="12" fill="hsl({hue} 42% 42%)"/>\n'
        f'  <path d="M34 68h32" stroke="#40372e" stroke-width="3" stroke-linecap="round"/>\n'
        f"</svg>\n"
    )


def create_asset(kind: str, name: str) -> str:
    LIBRARY.mkdir(parents=True, exist_ok=True)
    dest = LIBRARY / f"{kind}.svg"
    if not dest.exists():
        dest.write_text(generic_svg(kind, name))
    return record_asset(kind, name, f"/objects/library/{kind}.svg", "created")


def ensure_asset(kind_id: str, name: str = "") -> str | None:
    seed_catalog()
    kind = canonical_kind(kind_id or name)
    if not kind or kind in SKIP_IDS:
        return None
    catalog = read_catalog()
    current = catalog["assets"].get(kind)
    if current and sprite_exists(current.get("sprite")):
        return current["sprite"]
    existing = EXISTING.get(kind)
    if existing and sprite_exists(existing):
        return record_asset(kind, name or kind, existing, "existing")
    return create_asset(kind, name or kind)


def ingest_case_assets(folder: Path) -> None:
    assets = folder / "assets"
    if not assets.is_dir():
        return
    seed_catalog()
    catalog = read_catalog()
    for path in sorted(assets.iterdir()):
        if path.suffix.lower() not in {".svg", ".png", ".jpg", ".jpeg", ".webp"}:
            continue
        kind = canonical_kind(path.stem)
        if not kind or kind in SKIP_IDS:
            continue
        current = catalog["assets"].get(kind)
        if current and sprite_exists(current.get("sprite")) and current.get("source") != "created":
            continue
        dest = LIBRARY / f"{kind}{path.suffix.lower()}"
        # The desk polls the preview. Avoid rewriting the same public asset
        # and catalog on every poll, triggering a reload in the dev server.
        if (current and current.get("sprite") == f"/objects/library/{dest.name}"
                and dest.is_file() and dest.read_bytes() == path.read_bytes()):
            continue
        shutil.copy2(path, dest)
        record_asset(kind, kind.replace("-", " ").title(), f"/objects/library/{dest.name}", "created")
        catalog = read_catalog()


def should_attach(kind: dict) -> bool:
    if kind.get("onWall"):
        return False
    kind_id = canonical_kind(str(kind.get("id") or ""))
    name = canonical_kind(str(kind.get("name") or ""))
    if kind_id in SKIP_IDS and kind.get("art") in BUILTIN_ART:
        return False
    if kind.get("art") in BUILTIN_ART and kind_id in BUILTIN_ART and name in BUILTIN_ART:
        return False
    return True


def attach_assets(puzzle: dict, case_folder: Path | None = None) -> dict:
    if case_folder is not None:
        ingest_case_assets(case_folder)
    seed_catalog()
    for kind in puzzle.get("objectKinds") or []:
        if not should_attach(kind):
            continue
        if sprite_exists(kind.get("sprite")):
            ensure_asset(str(kind.get("id") or ""), str(kind.get("name") or ""))
            continue
        sprite = ensure_asset(str(kind.get("id") or kind.get("name") or ""), str(kind.get("name") or ""))
        if sprite:
            kind["sprite"] = sprite
    return puzzle


def catalog_public() -> dict:
    catalog = seed_catalog()
    return {
        "version": catalog.get("version", 1),
        "assets": {
            kind: item.get("sprite")
            for kind, item in catalog.get("assets", {}).items()
            if sprite_exists(item.get("sprite"))
        },
    }
