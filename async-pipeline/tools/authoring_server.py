#!/usr/bin/env python3
"""Local authoring API for image upload, pipeline status, review, and library."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

# Bound decompression before OpenCV allocates a camera frame.
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(32 * 1024 * 1024))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from authoring_agent import available_agents, try_harness  # noqa: E402
import manual_ai  # noqa: E402
import board_geometry  # noqa: E402
import people_capture  # noqa: E402
from object_assets import catalog_public, seed_catalog  # noqa: E402
from authoring_pipeline import (  # noqa: E402
    LIBRARY,
    ROOT,
    RUNS,
    accept_case,
    apply_agent_result,
    cancel_case,
    case_dir,
    create_case,
    library_cases,
    list_cases,
    manual_mode,
    process_case,
    public_case,
    queue_review,
    read_json,
    recover_interrupted,
    remove_case,
    retry_case,
    save_prep,
)

HOST = "127.0.0.1"
PORT = 5181
# The API can return scans and start an agent. Browser requests come from
# the local Vite app or the API itself. CLI clients usually omit Origin.
LOCAL_ORIGINS = {
    f"http://{host}:{port}"
    for host in ("localhost", "127.0.0.1", "[::1]")
    for port in (5180, PORT)
}
IMAGE_NAMES = {
    "board.jpg",
    "people.jpg",
    "clues.jpg",
    "map_labeled.jpg",
    "diagram_labeled.jpg",
    "diagram_aligned.jpg",
    "diagram_walls.jpg",
    "diagram_walls_src.jpg",
    "diagram_deshade.jpg",
    "diagram_allshade.jpg",
    "cmap_crop.jpg",
    "thr_sweep.jpg",
    "rooms_cv_proposal.jpg",
    "rooms_locked.jpg",
}


def allowed_image(name: str) -> bool:
    if name in IMAGE_NAMES:
        return True
    return bool(re.fullmatch(r"thr_option_\d+_\d+\.jpg", name))


def checked_page(data, label):
    if not data:
        raise ValueError(f"Missing {label}.")
    try:
        return board_geometry.decode_frame(data)
    except ValueError as exc:
        raise ValueError(f"Check the {label}. {exc}") from exc


def parse_multipart(body: bytes, content_type: str) -> dict[str, dict]:
    match = re.search(r"boundary=(.+)", content_type)
    if not match:
        raise ValueError("missing multipart boundary")
    boundary = match.group(1).strip().strip('"').encode()
    parts = body.split(b"--" + boundary)
    fields: dict[str, dict] = {}
    for part in parts:
        if not part or part in (b"--", b"--\r\n", b"--\n"):
            continue
        if part.startswith(b"--"):
            continue
        if part.startswith(b"\r\n"):
            part = part[2:]
        header_blob, _, data = part.partition(b"\r\n\r\n")
        if not _:
            header_blob, _, data = part.partition(b"\n\n")
        if data.endswith(b"\r\n"):
            data = data[:-2]
        elif data.endswith(b"\n"):
            data = data[:-1]
        headers = header_blob.decode("utf-8", "replace")
        name_match = re.search(r'name="([^"]+)"', headers)
        if not name_match:
            continue
        filename_match = re.search(r'filename="([^"]*)"', headers)
        fields[name_match.group(1)] = {
            "filename": filename_match.group(1) if filename_match else "",
            "data": data,
        }
    return fields


def watch_agent_results() -> None:
    seen: dict[str, float] = {}
    while True:
        try:
            if RUNS.exists():
                for folder in RUNS.iterdir():
                    status = read_json(folder / "status.json", {})
                    if manual_mode(status) or status.get("agentRunning"):
                        continue
                    if status.get("status") not in {"needs_agent", "fixing", "running"}:
                        continue
                    thr_choice = folder / "thr_choice.json"
                    if status.get("stage") == "thr" and thr_choice.exists():
                        stamp = f"thr:{thr_choice.stat().st_mtime}"
                        if seen.get(folder.name) != stamp:
                            seen[folder.name] = stamp
                            try:
                                from authoring_pipeline import apply_thr_choice
                                from authoring_agent import try_harness

                                apply_thr_choice(folder.name)
                                try_harness(folder.name)
                            except Exception as exc:
                                from authoring_pipeline import update_status

                                update_status(folder.name, status="error", message=str(exc))
                        continue
                    rooms_lock = folder / "rooms_lock.json"
                    if status.get("stage") == "rooms" and rooms_lock.exists():
                        stamp = f"rooms:{rooms_lock.stat().st_mtime}"
                        if seen.get(folder.name) != stamp:
                            seen[folder.name] = stamp
                            try:
                                from authoring_pipeline import apply_rooms_lock
                                from authoring_agent import try_harness

                                apply_rooms_lock(folder.name)
                                try_harness(folder.name)
                                if not manual_mode(read_json(folder / "status.json")) and (folder / "agent_result.json").exists():
                                    apply_agent_result(folder.name)
                            except Exception as exc:
                                from authoring_pipeline import update_status

                                update_status(folder.name, status="error", message=str(exc))
                        continue
                    result = folder / "agent_result.json"
                    if not result.exists() or status.get("stage") in {"thr", "rooms"}:
                        continue
                    stamp = f"id:{result.stat().st_mtime}"
                    if seen.get(folder.name) == stamp:
                        continue
                    seen[folder.name] = stamp
                    try:
                        apply_agent_result(folder.name)
                    except Exception as exc:
                        from authoring_pipeline import update_status

                        update_status(folder.name, status="error", message=str(exc))
            if LIBRARY.exists():
                pass
        except Exception:
            pass
        time.sleep(1.0)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[authoring] " + (fmt % args) + "\n")

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in LOCAL_ORIGINS:
            self.send_error(403, "Use the local authoring app")
            return False
        return True

    def _cors(self) -> None:
        self.send_header("Vary", "Origin")
        origin = self.headers.get("Origin")
        if origin in LOCAL_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code: int, payload) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/health":
                agents = available_agents()
                self._json(200, {"ok": True, "hasAgent": bool(agents), "agents": agents})
                return
            if path == "/cases":
                self._json(200, {"cases": list_cases()})
                return
            if path == "/library":
                self._json(200, {"cases": library_cases()})
                return
            if path == "/assets":
                self._json(200, catalog_public())
                return
            if path == "/pending":
                self._json(200, {"cases": [item for item in list_cases()
                                          if item.get("status") == "needs_agent" and not manual_mode(item) and not item.get("agentRunning")]})
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)", path)
            if match:
                self._json(200, public_case(match.group(1)))
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/manual", path)
            if match:
                self._json(200, {"prompt": manual_ai.prompt(match.group(1))})
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/image/([A-Za-z0-9_.-]+)", path)
            if match:
                case_id, name = match.group(1), match.group(2)
                if name == "manual.jpg":
                    data = manual_ai.reference(case_id)
                elif re.fullmatch(r"r\d+-\d+\.jpg", name):
                    # Vite may not have indexed a just-created public portrait yet.
                    data = (ROOT / "public" / "people" / case_id / name).read_bytes()
                elif not allowed_image(name):
                    self._json(404, {"error": "unknown image"})
                    return
                else:
                    file_path = case_dir(case_id) / name
                    if not file_path.exists():
                        self._json(404, {"error": "image not ready"})
                        return
                    data = file_path.read_bytes()
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self._json(404, {"error": "not found"})
        except FileNotFoundError:
            self._json(404, {"error": "case not found"})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path in ("/scan", "/scan/people", "/scan/clues"):
                if not 0 < int(self.headers.get("Content-Length") or 0) <= 12 * 1024 * 1024:
                    self._json(413, {"error": "Expected a frame up to 12 MB."})
                    return
                frame = board_geometry.decode_frame(self._read())
                if path != "/scan":
                    self._json(200, people_capture.analyze(frame, extra=path == "/scan/clues"))
                    return
                scan = board_geometry.analyze(frame)
                self._json(200, scan.preview() if isinstance(scan, board_geometry.Scan) else scan)
                return
            if path == "/cases" or path.endswith("/prep"):
                count = 3 if path == "/cases" else 1
                limit = count * board_geometry.MAX_FRAME_BYTES + 64 * 1024
                if not 0 < int(self.headers.get("Content-Length") or 0) <= limit:
                    self._json(413, {"error": "Send up to 12 MB per page."})
                    return
            if path == "/cases":
                fields = parse_multipart(self._read(), self.headers.get("Content-Type", ""))
                board = fields.get("board", {}).get("data") or b""
                people = fields.get("people", {}).get("data") or b""
                clues = fields.get("clues", {}).get("data") or b""
                title = (fields.get("title", {}).get("data") or b"").decode("utf-8", "replace")
                prep_raw = (fields.get("prep", {}).get("data") or b"").decode("utf-8", "replace").strip()
                prep = json.loads(prep_raw) if prep_raw else None
                checked_page(people, "people page with portraits and clues")
                if clues:
                    checked_page(clues, "extra clue page")
                board_image = checked_page(board, "board page with both the map and diagram")
                camera = fields.get("source", {}).get("data") == b"camera"
                scan = None
                if camera:
                    # Revalidate the exact winning frame. Never trust browser geometry.
                    scan = board_geometry.analyze(board_image)
                    if not isinstance(scan, board_geometry.Scan):
                        self._json(400, {"error": scan["issue"]})
                        return
                    prep = None
                elif not prep or not isinstance(prep, dict) or not prep.get("diagram"):
                    self._json(400, {"error": "Crop the diagram on the board page before running the pipeline."})
                    return
                mode = fields.get("mode", {}).get("data", b"manual").decode("utf8")
                agent = mode if camera and mode in available_agents() else None
                case_id = create_case(
                    board,
                    people,
                    clues or None,
                    title,
                    fields.get("board", {}).get("filename") or "board.jpg",
                    fields.get("people", {}).get("filename") or "people.jpg",
                    prep=prep,
                    camera=camera,
                    manual=camera and not agent, agent=agent,
                )
                threading.Thread(target=process_case, args=(case_id, scan), daemon=True).start()
                self._json(201, public_case(case_id))
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/manual", path)
            if match:
                if not 0 < int(self.headers.get("Content-Length") or 0) <= 256 * 1024:
                    self._json(413, {"error": "Paste a text reply of up to 256 KB."})
                    return
                case_id = match.group(1)
                manual_ai.apply_reply(case_id, self._read().decode("utf-8"))
                self._json(200, public_case(case_id))
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/prep", path)
            if match:
                content_type = self.headers.get("Content-Type", "")
                body = self._read()
                board = None
                prep: dict | None = None
                if content_type.startswith("multipart/"):
                    fields = parse_multipart(body, content_type)
                    prep_raw = (fields.get("prep", {}).get("data") or b"").decode("utf-8", "replace").strip()
                    prep = json.loads(prep_raw) if prep_raw else None
                    board_data = fields.get("board", {}).get("data") or b""
                    if "board" in fields:
                        checked_page(board_data, "replacement board page")
                        board = board_data
                else:
                    payload = json.loads(body or b"{}")
                    prep = payload.get("prep") if isinstance(payload, dict) else None
                if not isinstance(prep, dict):
                    self._json(400, {"error": "Send diagram and optional map crop boxes."})
                    return
                status = save_prep(match.group(1), prep, board)
                self._json(200, {**public_case(match.group(1)), **status})
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/review", path)
            if match:
                payload = json.loads(self._read() or b"{}")
                note = str(payload.get("note") or "").strip()
                cell = payload.get("cell")
                if not note and not cell:
                    self._json(400, {"error": "Describe what looks wrong."})
                    return
                if not note and cell:
                    note = f"Check cell {cell}."
                status = queue_review(match.group(1), note, cell if isinstance(cell, str) else None)
                if not manual_mode(status):
                    threading.Thread(target=try_harness, args=(match.group(1),), daemon=True).start()
                self._json(200, {**public_case(match.group(1)), **status})
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/accept", path)
            if match:
                accept_case(match.group(1))
                self._json(200, public_case(match.group(1)))
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/cancel", path)
            if match:
                cancel_case(match.group(1))
                self._json(200, public_case(match.group(1)))
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/retry", path)
            if match:
                action = retry_case(match.group(1))
                if action == "restart":
                    threading.Thread(target=process_case, args=(match.group(1),), daemon=True).start()
                elif action in {"identify", "thr", "rooms"}:
                    threading.Thread(target=try_harness, args=(match.group(1),), daemon=True).start()
                self._json(200, public_case(match.group(1)))
                return
            match = re.fullmatch(r"/cases/([a-zA-Z0-9_-]+)/remove", path)
            if match:
                remove_case(match.group(1))
                self._json(200, {"ok": True, "id": match.group(1)})
                return
            self._json(404, {"error": "not found"})
        except FileNotFoundError:
            self._json(404, {"error": "case not found"})
        except (ValueError, RuntimeError) as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": str(exc)})


def main() -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    LIBRARY.mkdir(parents=True, exist_ok=True)
    seed_catalog()
    recover_interrupted()
    threading.Thread(target=watch_agent_results, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"authoring server http://{HOST}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
