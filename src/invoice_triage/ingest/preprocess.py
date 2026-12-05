"""Clean up a scanned or photographed page before OCR and QR decoding.

Only for pages without a text layer. Steps, in order:
1. perspective: find the sheet of paper on a darker background and warp it to a flat rectangle;
2. orientation: turn pages whose text runs vertically (90/270) or upside down (180);
3. deskew: straighten a small tilt measured from the detected text lines;
4. contrast: CLAHE on the luminance channel, for faded pages only.

Orientation and skew come from RapidOCR's own text detector and 0/180 angle classifier,
so no new model is added. preprocess() returns the cleaned image and a record of what it did,
which prepare() stores in the cache for the audit file. The record also holds "matrix", the 3x3
transform from the rendered page to the cleaned one, so OCR boxes can be mapped back onto the
rendered page (to_source_box) and the UI's evidence boxes stay where the page image shows them.
"""

from dataclasses import asdict, dataclass

import cv2
import numpy as np
from PIL import Image

MAX_SKEW = 10.0  # degrees; larger tilts are left alone (likely a layout feature, not a tilt)
MIN_SKEW = 1.0  # degrees; smaller tilts cost OCR more in blur than they gain (DA23)
LOW_CONTRAST = 120  # CLAHE only when the 1st-99th percentile luminance range is below this
MIN_LINES_180 = 8  # text lines the angle classifier needs before a page is turned upside down
DET_SIDE = 1280  # long side used for text detection when measuring orientation and skew


@dataclass
class Applied:
    rotation: int = 0  # degrees clockwise turned: 0, 90, 180 or 270
    skew: float = 0.0  # degrees corrected (positive = page was turned counter-clockwise)
    warped: bool = False  # perspective warp of the page outline
    clahe: bool = False
    matrix: list = None  # 3x3 transform, rendered page -> cleaned page


def _order_quad(pts: np.ndarray) -> np.ndarray:
    """Corners as top-left, top-right, bottom-right, bottom-left."""
    pts = pts.reshape(4, 2).astype(np.float32)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).ravel()
    return np.array(
        [pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]],
        dtype=np.float32,
    )


def find_page_quad(rgb: np.ndarray) -> np.ndarray | None:
    """The four corners of a light sheet of paper on a darker background, or None.

    None when no clear page outline is found, or when the page already fills the frame
    (a flatbed scan), so scans are never cropped.
    """
    h, w = rgb.shape[:2]
    scale = 800 / max(h, w)
    small = cv2.resize(rgb, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    _, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    page = max(contours, key=cv2.contourArea)
    area = cv2.contourArea(page)
    frame = small.shape[0] * small.shape[1]
    if not 0.25 * frame < area < 0.97 * frame:
        return None
    # the page must be clearly lighter than what surrounds it
    inside = np.zeros_like(mask)
    cv2.drawContours(inside, [page], -1, 255, -1)
    if gray[inside > 0].mean() - gray[inside == 0].mean() < 40:
        return None
    hull = cv2.convexHull(page)
    quad = None
    for eps in (0.01, 0.02, 0.03, 0.05):
        approx = cv2.approxPolyDP(hull, eps * cv2.arcLength(hull, True), True)
        if len(approx) == 4:
            quad = approx
            break
    if quad is None:
        rect = cv2.minAreaRect(hull)
        quad = cv2.boxPoints(rect)
    quad = _order_quad(np.asarray(quad)) / scale
    if cv2.contourArea(quad) < 0.8 * area / scale**2:  # a poor fit: leave the photo as it is
        return None
    return quad


def warp_page(rgb: np.ndarray, quad: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Warp the quadrilateral to a flat rectangle; also the 3x3 matrix.

    The rectangle keeps the page's proportions but is scaled up to the frame's height, so small
    print (footer UIDs) keeps the pixel height it had in the render instead of shrinking.
    """
    tl, tr, br, bl = quad
    width = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    height = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    grow = min(2.0, max(1.0, rgb.shape[0] / height))
    width, height = round(width * grow), round(height * grow)
    target = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], np.float32
    )
    matrix = cv2.getPerspectiveTransform(quad.astype(np.float32), target)
    flat = cv2.warpPerspective(
        rgb, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
    )
    return flat, matrix


def _engine():
    from invoice_triage.ocr.rapid import _engine as ocr_engine

    return ocr_engine()


def _detect(rgb: np.ndarray) -> tuple[np.ndarray, list[np.ndarray]]:
    """Text boxes (4 corner points each, in the scaled image) and that scaled image."""
    h, w = rgb.shape[:2]
    scale = min(1.0, DET_SIDE / max(h, w))
    small = cv2.resize(rgb, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
    boxes, _ = _engine().text_det(small)
    return small, [] if boxes is None else list(boxes)


def _box_geometry(box: np.ndarray) -> tuple[float, float, float]:
    """Length of the long side, of the short side, and the long side's angle in degrees."""
    box = np.asarray(box, dtype=np.float32)
    e1, e2 = box[1] - box[0], box[3] - box[0]
    long_edge, short = (e1, e2) if np.linalg.norm(e1) >= np.linalg.norm(e2) else (e2, e1)
    angle = float(np.degrees(np.arctan2(long_edge[1], long_edge[0])))
    return float(np.linalg.norm(long_edge)), float(np.linalg.norm(short)), angle


def _line_boxes(boxes: list[np.ndarray]) -> list[tuple[float, float, float]]:
    """Geometry of the boxes that are clearly text lines (long and thin)."""
    return [g for g in map(_box_geometry, boxes) if g[0] >= 3 * g[1] and g[0] >= 40]


def vertical_text(boxes: list[np.ndarray]) -> bool:
    """True when most text lines run up/down, so the page lies on its side."""
    lines = _line_boxes(boxes)
    if len(lines) < 5:
        return False
    vertical = sum(length for length, _, angle in lines if 45 < abs(angle) < 135)
    return vertical > 0.6 * sum(length for length, _, _ in lines)


def upside_down(small: np.ndarray, boxes: list[np.ndarray]) -> bool:
    """True when RapidOCR's angle classifier reads most text lines as turned 180 degrees."""
    engine = _engine()
    lines = sorted(
        (b for b in boxes if _box_geometry(b)[0] >= 3 * _box_geometry(b)[1]),
        key=lambda b: -_box_geometry(b)[0],
    )[:40]
    if (
        len(lines) < MIN_LINES_180
    ):  # a sparse page (a footer and a few lines) is too easy to misread
        return False
    crops = engine.get_crop_img_list(small, [np.asarray(b, np.float32) for b in lines])
    _, results, _ = engine.text_cls(crops)
    weights = {"0": 0.0, "180": 0.0}
    for (label, score), box in zip(results, lines):
        if label in weights:
            weights[label] += score * _box_geometry(box)[0]
    return weights["180"] > 3 * weights["0"]


def skew_angle(boxes: list[np.ndarray]) -> float:
    """Median tilt of the horizontal text lines in degrees (0 when unclear)."""
    lines = [(length, angle) for length, _, angle in _line_boxes(boxes) if abs(angle) < 30]
    if len(lines) < 5:
        return 0.0
    angles = np.array([a for _, a in lines])
    weights = np.array([length for length, _ in lines])
    order = np.argsort(angles)
    cumulative = np.cumsum(weights[order])
    median = float(angles[order][np.searchsorted(cumulative, cumulative[-1] / 2)])
    spread = np.abs(angles - median)
    if np.average(spread, weights=weights) > 3.0:  # lines disagree: no single tilt
        return 0.0
    return median


def _profile_score(ink: np.ndarray, angle: float) -> float:
    """How sharply the rows of ink separate after turning by angle (higher = text lines level)."""
    h, w = ink.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    turned = cv2.warpAffine(ink, matrix, (w, h), flags=cv2.INTER_NEAREST)
    rows = turned.sum(axis=1, dtype=np.float64)
    return float(np.square(np.diff(rows)).sum())


def refine_skew(rgb: np.ndarray, guess: float, span: float = 3.0) -> float:
    """Sharpen a rough tilt with a row-projection search around it (coarse, then fine)."""
    h, w = rgb.shape[:2]
    scale = min(1.0, 1200 / max(h, w))
    gray = cv2.cvtColor(
        cv2.resize(rgb, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA),
        cv2.COLOR_RGB2GRAY,
    )
    ink = cv2.adaptiveThreshold(
        gray, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 15
    ).astype(np.uint8)
    best = guess
    for half, step in ((span, 0.25), (0.3, 0.05)):
        candidates = np.arange(best - half, best + half + 1e-9, step)
        best = float(max(candidates, key=lambda a: _profile_score(ink, a)))
    return best


def rotate_bound(rgb: np.ndarray, angle: float) -> tuple[np.ndarray, np.ndarray]:
    """Turn counter-clockwise by angle degrees, growing the canvas, padded with white; and the matrix."""
    h, w = rgb.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(matrix[0, 0]), abs(matrix[0, 1])
    new_w, new_h = int(h * sin + w * cos), int(h * cos + w * sin)
    matrix[0, 2] += new_w / 2 - w / 2
    matrix[1, 2] += new_h / 2 - h / 2
    turned = cv2.warpAffine(
        rgb, matrix, (new_w, new_h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255)
    )
    return turned, np.vstack([matrix, [0, 0, 1]])


def low_contrast(rgb: np.ndarray) -> bool:
    """True for a faded page: dark print and paper are close in luminance."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    low, high = np.percentile(gray[::4, ::4], [1, 99])
    return high - low < LOW_CONTRAST


def clahe(rgb: np.ndarray, clip: float = 2.0, tile: int = 8) -> np.ndarray:
    """Local contrast boost on the L channel; colours stay as they are."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=clip, tileGridSize=(tile, tile)).apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


_TURN = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}


def _turn(rgb: np.ndarray, degrees: int) -> tuple[np.ndarray, np.ndarray]:
    """Turn clockwise by 90 or 180 degrees, and the 3x3 matrix of that turn."""
    h, w = rgb.shape[:2]
    if degrees == 90:
        matrix = np.array([[0, -1, h - 1], [1, 0, 0], [0, 0, 1]], np.float64)
    else:
        matrix = np.array([[-1, 0, w - 1], [0, -1, h - 1], [0, 0, 1]], np.float64)
    return cv2.rotate(rgb, _TURN[degrees]), matrix


def to_source_box(box: list[float], matrix: list | None) -> list[float]:
    """An [x0, y0, x1, y1] box on the cleaned page, as the enclosing box on the rendered page."""
    if matrix is None:
        return box
    x0, y0, x1, y1 = box
    corners = np.array([[[x0, y0], [x1, y0], [x1, y1], [x0, y1]]], np.float64)
    back = cv2.perspectiveTransform(corners, np.linalg.inv(np.asarray(matrix, np.float64)))[0]
    return [
        float(back[:, 0].min()),
        float(back[:, 1].min()),
        float(back[:, 0].max()),
        float(back[:, 1].max()),
    ]


def preprocess(image: Image.Image, use_clahe: bool = True) -> tuple[Image.Image, dict]:
    """The cleaned page and what was applied: {rotation, skew, warped, clahe, matrix}.

    use_clahe allows the contrast step; it only runs on faded pages (on normal scans it dropped
    faint footer lines in DA23).
    """
    rgb = np.asarray(image.convert("RGB"))
    done = Applied()
    total = np.eye(3)

    quad = find_page_quad(rgb)
    if quad is not None:
        rgb, step = warp_page(rgb, quad)
        total = step @ total
        done.warped = True

    small, boxes = _detect(rgb)
    if vertical_text(boxes):
        # turn so text runs left to right; the 180 check below settles 90 versus 270
        rgb, step = _turn(rgb, 90)
        total = step @ total
        done.rotation = 90
        small, boxes = _detect(rgb)
    if upside_down(small, boxes):
        rgb, step = _turn(rgb, 180)
        total = step @ total
        done.rotation = (done.rotation + 180) % 360
        small, boxes = _detect(rgb)

    angle = skew_angle(boxes)
    if abs(angle) <= MAX_SKEW and len(_line_boxes(boxes)) >= 5:
        angle = refine_skew(rgb, angle)
    if MIN_SKEW <= abs(angle) <= MAX_SKEW:
        rgb, step = rotate_bound(rgb, angle)
        total = step @ total
        done.skew = round(angle, 2)

    if use_clahe and low_contrast(rgb):
        rgb = clahe(rgb)
        done.clahe = True

    done.matrix = None if np.allclose(total, np.eye(3)) else np.round(total, 6).tolist()
    return Image.fromarray(rgb), asdict(done)
