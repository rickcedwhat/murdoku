"""Look for legible groups of clues in a live frame without running OCR."""
import cv2
import numpy as np


CLIPPED = "Move back to include all the clues."


def _lines(ink):
    # Join neighboring characters along one axis without joining lines.
    joined = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((2, 8), np.uint8))
    stats = cv2.connectedComponentsWithStats(joined)[2][1:]
    _, _, w, h, area = stats.T
    return stats[(w > 3*h) & (w > 32) & (h >= 5) & (h < 34) & (area > .4*h*w)]


def _layout(ink, extra):
    across, down = _lines(ink), _lines(ink.T)
    sideways = len(down) > len(across)
    lines = down if sideways else across
    guide = "Frame the people and their clues." if not extra else "Frame the separate clues."
    if len(lines) < (2 if extra else 8):
        return None, guide

    x, y, w, h, _ = lines.T
    cx, cy = x + w/2, y + h/2
    height, width = ink.T.shape if sideways else ink.shape
    if not extra:
        # Limit the pairwise work on highly textured backgrounds.
        if len(lines) > 220:
            return None, guide
        overlaps = np.abs(cx[:, None] - cx) < .45 * (w[:, None] + w)
        nearby = np.abs(cy[:, None] - cy) < 1.5 * (h[:, None] + h)
        stacked = (overlaps & nearby).sum(axis=1) > 1
        if stacked.sum() < 8:
            return None, guide
        span = min(width, height)
        if (np.ptp(cx[stacked]) < .17*span or np.ptp(cx) < .28*span
                or np.ptp(cy[stacked]) < .17*height):
            return None, "Include all the columns and rows of portraits."
        if (np.min(x[stacked]) < 3 or np.max((x+w)[stacked]) > width-3
                or np.min(y[stacked]) < 3 or np.max((y+h)[stacked]) > height-3):
            return None, CLIPPED

    if np.median(h) < 9:
        return None, "Move closer so the text fills the frame."
    return sideways, None


def analyze(image, *, extra=False):
    """Detect a page change by the clue layout, independent of the board ID.

    A map has isolated room names. A people page has multiple stacks of
    short lines spread across both axes, with a title and sometimes a footer.
    """
    if min(image.shape[:2]) < 120:
        return {"issue": "Move closer so the text fills the frame."}
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    scale = min(1., 1440 / max(gray.shape))
    gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    mask = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                 cv2.THRESH_BINARY_INV, 21, 18)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    _, _, w, h, area = stats.T
    short, long = np.minimum(w, h), np.maximum(w, h)
    # A board legend also contains stacked text. The printed grid is a
    # connected region much larger and denser than a portrait or page edge.
    if not extra and np.any((short[1:] > .36*min(gray.shape)) & (area[1:] > .065*w[1:]*h[1:])):
        return {"issue": "Move from the board to the people page."}
    letters = ((short >= 2) & (long >= 5) & (long < 42) & (long < short*5)
               & (area > 7) & (area < .92*w*h))
    ink = np.uint8(letters)[labels]
    sideways, issue = _layout(ink, extra)
    if issue and issue != CLIPPED and not extra and np.count_nonzero(letters) >= 100:
        # Try slight wrist tilt in either direction. Only the line check
        # uses the rotated mask. Measure motion in the camera coordinates.
        height, width = ink.shape
        for angle in (-7, 7):
            matrix = cv2.getRotationMatrix2D((width/2, height/2), angle, 1)
            turned = cv2.warpAffine(ink, matrix, (width, height), flags=cv2.INTER_NEAREST)
            candidate, problem = _layout(turned, extra)
            if not problem:
                sideways, issue = candidate, None
                break
    if issue:
        return {"issue": issue}

    sharpness = float(np.percentile(np.abs(cv2.Laplacian(gray, cv2.CV_32F))[ink > 0], 70))
    if sharpness < 24:
        return {"issue": "Hold still and let the text come into focus."}

    # Compare the layout between frames, independent of auto-exposure.
    signature = cv2.resize(ink*255, (32, 32), interpolation=cv2.INTER_AREA)
    return {"issue": None, "sideways": sideways, "quality": sharpness,
            "signature": signature.ravel().tolist()}
