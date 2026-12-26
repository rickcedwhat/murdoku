"""Fast, diagram-led geometry from a photographed board page.

Rows and columns are zero based. H,r,c is the edge above (r,c), V,r,c
the one on its left. Only interior edges are returned. No case IDs, saved
geometry, OCR, models or reference files are inputs to detection.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import cv2
import numpy as np

import step2_rooms

PITCH = 64
Edge = tuple[str, int, int]


@dataclass
class Panel:
    corners: np.ndarray
    rows: int
    cols: int
    strength: float
    area: float
    texture: float
    shape_error: float


def _rectify(image, corners, width, height):
    target = np.float32([[0, 0], [width-1, 0], [width-1, height-1], [0, height-1]])
    matrix = cv2.getPerspectiveTransform(np.float32(corners), target)
    return cv2.warpPerspective(image, matrix, (width, height))


def _pitch(image):
    """Vote across strips so a bowed grid still has a clear frequency peak."""
    gray = image.astype(np.float32)
    contrast = cv2.GaussianBlur(gray, (1, 25), 5) - gray
    ink = np.clip((contrast - 3) / 22, 0, 1)
    strips = ink.reshape(640, 10, 64).mean(axis=2).T
    strips[:, :10] = strips[:, -10:] = 0
    power = np.abs(np.fft.rfft(strips, axis=1)).mean(axis=0)[4:21]
    peak = int(np.argmax(power))
    return peak + 4, float(power[peak] / max(np.median(power), 1))


def _repair_frame(contour, corners):
    """Intersect long printed sides when a tip of the hull includes the gutter."""
    points = cv2.approxPolyDP(contour, 5, True).reshape(-1, 2).astype(float)
    vec = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(vec, axis=1)
    lines = []
    for start, end in zip(corners, np.roll(corners, -1, axis=0)):
        size = np.linalg.norm(end - start)
        normal = np.array([end[1]-start[1], start[0]-end[0]]) / size
        near = np.abs((points - start) @ normal) < .14*size
        parallel = np.abs(vec @ normal) < .16*lengths
        which = np.argmax(near * parallel * lengths)
        if not (near[which] and parallel[which] and lengths[which] > size*.45):
            return corners
        n = np.array([vec[which, 1], -vec[which, 0]]) / lengths[which]
        lines.append([*n, -points[which] @ n])
    crosses = np.cross(np.roll(lines, 1, axis=0), lines)
    if np.min(np.abs(crosses[:, 2])) < .5:
        return corners
    fit = crosses[:, :2] / crosses[:, 2:]
    if np.max(np.abs(fit-corners)) > .16*np.sqrt(cv2.contourArea(corners)):
        return corners
    return np.float32(fit)


def _find_panels(gray):
    height, width = gray.shape
    scale = min(1., 1500 / height, 2400 / width)
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = small.shape
    found = []
    # Larger neighborhoods rescue dim outlines. A higher local threshold
    # separates the book gutter from the map in a wide webcam frame.
    for block, offset in ((35, 7), (73, 14), (31, 12)):
        mask = cv2.adaptiveThreshold(small, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                     cv2.THRESH_BINARY_INV, block, offset)
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True):
            area = cv2.contourArea(contour)
            if area < .025 * min(h, w)**2:
                break
            _, _, a, b = cv2.boundingRect(contour)
            if a < .17*min(w, h) or b < .13*h or b > .76*h or area < .665*a*b:
                continue
            hull = cv2.convexHull(contour)
            poly = cv2.approxPolyDP(hull, .03*cv2.arcLength(hull, True), True).reshape(-1, 2)
            if len(poly) != 4:
                continue
            pts = np.roll(poly, -np.argmin(poly.sum(axis=1)), axis=0).astype(np.float32)
            if pts[1, 0] < pts[3, 0]:
                pts = pts[[0, 3, 2, 1]]
            if area < .9 * cv2.contourArea(pts):
                pts = _repair_frame(contour, pts)
            if any(np.abs(p.corners*scale - pts).max() < 5 for p in found):
                continue
            test = _rectify(small, pts, 640, 640)
            rows, sy = _pitch(test)
            cols, sx = _pitch(test.T)
            texture = float(np.mean(np.abs(cv2.Laplacian(test, cv2.CV_32F))))
            found.append(Panel(pts / scale, rows, cols, min(sy, sx),
                               area / (w*h), texture, area / cv2.contourArea(pts) - 1))
    return sorted(found, key=lambda p: -p.area)


def _curve_offsets(gray):
    """Find local stroke centers, using neighboring lines to follow page curl."""
    h, w = gray.shape
    lines = np.arange(PITCH, h, PITCH)
    centers = np.arange(8, w, 16)
    # Detect dark ridges against the local paper, including fine rulings.
    ink = gray.astype(np.float32)
    difference = cv2.blur(ink, (29, 19)) - cv2.blur(ink, (29, 3))
    response = cv2.GaussianBlur(np.clip(difference/36, 0, 1), (1, 7), 1.4)
    shifts = np.arange(-28, 29)
    scores = response[(lines[:, None] + shifts)[..., None], centers]
    # Regularize with the common displacement in this strip. A glyph, a
    # furniture outline or a label may hide an individual grid line.
    common = scores.mean(axis=0) - .00025 * shifts[:, None]**2
    drift = shifts[common.argmax(axis=0)]
    drift = cv2.GaussianBlur(np.float32([drift]), (7, 1), 1.25)
    energy = scores - .003 * (shifts[:, None] - drift)**2
    offsets = shifts[energy.argmax(axis=1)]
    offsets = cv2.GaussianBlur(np.float32(offsets), (7, 1), 1.2)
    knots = np.vstack((np.zeros(len(centers)), offsets, np.zeros(len(centers))))
    # Anchor the exterior to the detected print frame. Resample a displacement
    # field, never another crop, so no previously detected rows disappear.
    return cv2.resize(np.float32(knots), (w, h+PITCH), interpolation=cv2.INTER_LINEAR)[PITCH//2:-PITCH//2]


def _fit(page, panel):
    height, width = panel.rows * PITCH, panel.cols * PITCH
    flat = _rectify(page, panel.corners, width, height)
    gray = cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY)
    dy, dx = _curve_offsets(gray), _curve_offsets(gray.T).T
    yy, xx = np.indices(gray.shape, dtype=np.float32)
    return cv2.remap(flat, xx + dx, yy + dy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _profiles(gray):
    """Sample the middle of each unit edge, away from crossing strokes."""
    for direction, image in [('H', gray), ('V', gray.T)]:
        for pos in range(PITCH, len(image), PITCH):
            strip = image[pos-16:pos+17].reshape(33, -1, PITCH)
            for cell in range(strip.shape[1]):
                r, c = pos//PITCH, cell
                edge = ('H', r, c) if direction == 'H' else ('V', c, r)
                yield edge, strip[:, cell, 7:-7]


def _measure(image, diagram):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    edges, profiles = zip(*_profiles(gray))
    profiles = np.stack(profiles)
    # Judge focus where the rulings actually are. Averaging sharpness over
    # the whole panel penalizes small grids with lots of blank paper/water.
    # Use the median along each edge so a few sharp icons cannot pass it.
    slopes = np.abs(np.diff(profiles[:, 8:25], axis=1)).max(axis=1)
    detail = np.percentile(np.median(slopes, axis=1), 75)
    # Measure a continuous dark run around the line, relative to both sides.
    left = np.percentile(profiles[:, :9], 75, axis=1)
    right = np.percentile(profiles[:, -9:], 75, axis=1)
    light = np.minimum(left, right)
    depth = light - profiles[:, 13:20].min(axis=1)
    cutoff = light - np.maximum(11, depth*.45)
    dark = profiles < cutoff[:, None, :]
    center = 13 + profiles[:, 13:20].argmin(axis=1)
    distances = np.arange(1, 13)[None, :, None]
    def extent(direction):
        indices = center[:, None, :] + direction * distances
        return np.take_along_axis(dark, indices, axis=1).cumprod(axis=1).sum(axis=1)
    widths = (1 + extent(-1) + extent(1)) * (depth >= 11)
    # Separate door-shaped bars from ordinary walls before grouping rooms.
    middle = np.median(widths[:, 12:-12], axis=1)
    ends = np.median(widths[:, [0, 1, 2, 3, -4, -3, -2, -1]], axis=1)
    # A blurry chair outline can thicken the line at its midpoint. A bar
    # stays wide along most of the edge, well beyond that short contact.
    doors = (np.mean(widths >= 11, axis=1) >= .60) & (middle > ends+3) & (ends >= 4)
    if diagram:
        # Integrated contrast keeps blurry thin lines distinct from walls.
        mass = np.maximum(0, light[:, None, :] - profiles[:, 12:21]).sum(axis=1)
        values = np.median(mass / np.maximum(light, 64), axis=1)
        values = np.minimum(values, 3.)
    else:
        values = np.percentile(widths, 35, axis=1)
    # Find the two populations, then place the threshold midway between
    # their medians, rather than at the last faint line of the lower group.
    histogram = np.rint(np.minimum(values, 9)*25).astype(np.uint8)
    lo, _ = cv2.threshold(histogram, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    weak, strong = values[histogram <= lo], values[histogram > lo]
    thin = np.median(weak) if weak.size else 0
    thick = np.median(strong) if strong.size else 0
    threshold = (thin+thick)/2 if weak.size and strong.size else 0
    if diagram:
        # On faded pages both populations shrink together. Only lower the
        # wall cutoff when the stronger strokes remain clearly separated.
        distinct = weak.size and thick >= max(.9, 2.5*thin)
        threshold = np.clip(threshold, .60 if distinct else 1.05, 1.8)
        # Defocus can join nearby chair outlines. A real door still has
        # at least as much integrated ink as the wall it sits on.
        doors &= values >= threshold
    else:
        threshold = np.clip(threshold, 4, 6)
    bars = {e for e, marked in zip(edges, doors) if marked} if diagram else set()
    return dict(zip(edges, values)), threshold, bars, detail


def _endpoints(edge):
    direction, r, c = edge
    return (r, c), (r + int(direction == 'V'), c + int(direction == 'H'))


def reconstruct(rows: int, cols: int, walls: set[Edge]):
    horizontal = np.zeros((rows+1, cols), np.uint8)
    vertical = np.zeros((rows, cols+1), np.uint8)
    horizontal[[0, -1], :] = 1
    vertical[:, [0, -1]] = 1
    for direction, r, c in walls:
        (horizontal if direction == 'H' else vertical)[r, c] = 1
    rooms = step2_rooms.components(horizontal, vertical)
    return [[f"{r},{c}" for r, c in sorted(room)] for room in rooms]


def reconcile(rows, cols, diagram, threshold, bars, map_walls):
    """A map disagreement alone never erases a clear diagram wall."""
    walls = {e for e, value in diagram.items() if value >= threshold} | bars
    rooms = reconstruct(rows, cols, walls)
    owner = {key: i for i, room in enumerate(rooms) for key in room}
    degree = np.zeros((rows+1, cols+1), int)
    for edge in walls:
        for vertex in _endpoints(edge):
            degree[vertex] += 1
    degree[[0, -1], :] = 0
    degree[:, [0, -1]] = 0
    uncertain = []
    for edge, value in diagram.items():
        direction, r, c = edge
        neighbor = f"{r-1},{c}" if direction == 'H' else f"{r},{c-1}"
        dangling = any(degree[vertex] == 1 for vertex in _endpoints(edge))
        disagrees = (edge in walls) != (edge in map_walls)
        if dangling and (disagrees or edge in walls):
            reason = "Broken wall junction"
        elif edge in walls and owner[neighbor] == owner[f"{r},{c}"]:
            reason = "Wall returns to the same room"
        elif abs(value-threshold) < (.22 if disagrees else .12):
            reason = "Faint or obscured line"
        else:
            continue
        uncertain.append({"edge": edge, "reason": reason})
    return {"rows": rows, "cols": cols, "walls": sorted(walls), "rooms": rooms,
            "bars": sorted(bars), "uncertain": uncertain,
            "disagreements": sorted(walls ^ map_walls)}


def _outline(panel, width, height, rotation):
    # Convert corners of the upright page back to the original viewfinder.
    x, y = (panel.corners / [width, height]).T
    for _ in range(rotation):
        x, y = y, 1-x
    return np.stack([x, y], axis=1).round(4).tolist()


def _preview(image):
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ValueError("Unable to encode the fitted grid.")
    return "data:image/jpeg;base64," + base64.b64encode(buf).decode("ascii")


@dataclass
class Scan:
    result: dict
    diagram: np.ndarray
    color: np.ndarray

    def preview(self):
        return {**self.result, "diagram": _preview(self.diagram), "map": _preview(self.color)}


def analyze(page: np.ndarray) -> Scan | dict:
    """Return either a transient fitted scan or guidance for the next frame."""
    # A landscape camera may see a portrait page with space on either side.
    # Try both axes and use the positions of the two boards to orient the book.
    gray = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY)
    for rotation in (0, 1):
        if rotation:
            gray = cv2.rotate(gray, cv2.ROTATE_90_CLOCKWISE)
        height, width = gray.shape
        panels = _find_panels(gray)
        pairs = [(m, d) for m in panels for d in panels
                 if m.area > 1.25*d.area and d.strength >= 2.0
                 and m.texture > d.texture
                 and (m.corners[:, 1].max() < d.corners[:, 1].min() + .04*height
                      or d.corners[:, 1].max() < m.corners[:, 1].min() + .04*height)]
        if pairs:
            break
    else:
        return {"issue": "Fit the color map and the small diagram in view."}
    if rotation:
        page = cv2.rotate(page, cv2.ROTATE_90_CLOCKWISE)
    def pair_score(pair):
        m, d = pair
        # A slightly wider shadow contour can surround the true printed grid.
        match = (m.rows, m.cols) == (d.rows, d.cols)
        return m.area * d.area * d.strength * (1.2 if match else 1)

    color, diagram = max(pairs, key=pair_score)
    if diagram.corners[:, 1].mean() < color.corners[:, 1].mean():
        page = cv2.rotate(page, cv2.ROTATE_180)
        for panel in [color, diagram]:
            panel.corners = np.roll(np.float32([width-1, height-1]) - panel.corners, 2, axis=0)
        rotation = (rotation + 2) % 4
    outlines = [_outline(p, width, height, rotation) for p in (color, diagram)]
    rows, cols = diagram.rows, diagram.cols
    # Outlines are always in the original camera coordinates.
    frame = {"outlines": outlines, "rows": rows, "cols": cols, "rotation": rotation}
    if np.min(outlines) <= .004 or np.max(outlines) >= .996:
        return {**frame, "issue": "Move back slightly to include all four borders."}
    if diagram.shape_error > .055:
        return {**frame, "issue": "The outline looks irregular. Fit the whole grid and flatten the page."}
    sides = np.roll(diagram.corners, -1, axis=0) - diagram.corners
    if min(np.linalg.norm(sides, axis=1) / [cols, rows, cols, rows]) < 20:
        hint = "Move closer so the small diagram is readable."
        if page.shape[1] > page.shape[0] and rotation % 2 == 0:
            hint = "Turn the book sideways and move closer to fill the frame."
        return {**frame, "issue": hint}
    if (color.rows, color.cols) != (rows, cols):
        return {**frame, "issue": f"Grids differ ({color.rows} × {color.cols} and {rows} × {cols}). Straighten the page."}

    def process(panel, is_diagram):
        image = _fit(page, panel)
        return image, *_measure(image, is_diagram)

    with ThreadPoolExecutor(max_workers=2) as executor:
        future = executor.submit(process, color, False)
        schematic, values, threshold, bars, diagram_detail = process(diagram, True)
        illustrated, scores, cutoff, _, map_detail = future.result()
    if diagram_detail < 6:
        return {**frame, "issue": "The small diagram is too faint. Add light or move a little closer."}
    if map_detail < 12:
        return {**frame, "issue": "The map is too soft. Add light and let the camera refocus."}
    support = np.mean([v > min(.15, threshold/7) for v in values.values()])
    if support < .84:
        return {**frame, "issue": "Some lines on the small diagram are missing. Check for glare or shadows."}
    map_walls = {edge for edge, value in scores.items() if value >= cutoff}
    geometry = reconcile(rows, cols, values, threshold, bars, map_walls)
    if len(geometry["uncertain"]) > max(rows, cols):
        return {**frame, "issue": "Room lines are unclear on the small diagram. Flatten the page or adjust the light."}
    quality = min(diagram.texture, 8) + .15*min(color.texture, 20) + 2*support
    return Scan({**frame, **geometry, "quality": round(float(quality), 3),
                 "issue": None}, schematic, illustrated)


MAX_FRAME_BYTES = 12 * 1024 * 1024


def decode_frame(data: bytes) -> np.ndarray:
    if not data or len(data) > MAX_FRAME_BYTES:
        raise ValueError("Expected a camera frame up to 12 MB.")
    if not data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        raise ValueError("Expected a JPEG or PNG image.")
    try:
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise ValueError("Unreadable camera frame.") from exc
    if image is None:
        raise ValueError("Unreadable camera frame.")
    return image


def scan_bytes(data: bytes) -> Scan | dict:
    return analyze(decode_frame(data))
