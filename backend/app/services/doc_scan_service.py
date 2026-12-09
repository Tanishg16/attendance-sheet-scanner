import io
import math
from typing import List, Tuple
import cv2
import numpy as np
import pymupdf


def decode_image_bytes(data: bytes, max_dim: int = 2200) -> np.ndarray:
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Could not decode image file.")
    h, w = img.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return img


def encode_jpeg(img: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("Failed to encode image.")
    return buf.tobytes()


def _order_points(pts: np.ndarray) -> np.ndarray:
    rect = np.zeros((4, 2), dtype="float32")
    s = pts.sum(axis=1)
    rect[0] = pts[np.argmin(s)]      # top-left
    rect[2] = pts[np.argmax(s)]      # bottom-right
    diff = np.diff(pts, axis=1)
    rect[1] = pts[np.argmin(diff)]   # top-right
    rect[3] = pts[np.argmax(diff)]   # bottom-left
    return rect


def detect_document_corners(img: np.ndarray) -> Tuple[List[List[float]], bool]:
    """
    Detect 4 normalized document corners [x, y] in 0..1 coordinates.
    Returns (corners, confident). Falls back to inset full-frame if uncertain.
    """
    h, w = img.shape[:2]
    proc_h = 600
    ratio = h / proc_h
    proc_w = max(1, int(w / ratio))
    small = cv2.resize(img, (proc_w, proc_h), interpolation=cv2.INTER_AREA)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edged = cv2.Canny(blurred, 50, 150)
    edged = cv2.dilate(edged, np.ones((3, 3), np.uint8), iterations=1)

    contours, _ = cv2.findContours(edged, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    contours = sorted(contours, key=cv2.contourArea, reverse=True)[:8]

    img_area = proc_w * proc_h
    for c in contours:
        area = cv2.contourArea(c)
        if area < img_area * 0.18:
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        if len(approx) == 4:
            pts = _order_points(approx.reshape(4, 2).astype("float32"))
            norm = [[round(float(x / proc_w), 4), round(float(y / proc_h), 4)] for x, y in pts]
            return norm, True

    # Fallback: safe inset rectangle so we never over-crop uncertain documents
    return [[0.04, 0.04], [0.96, 0.04], [0.96, 0.96], [0.04, 0.96]], False


def perspective_warp(img: np.ndarray, norm_corners: List[List[float]]) -> np.ndarray:
    h, w = img.shape[:2]
    pts = np.array([[c[0] * w, c[1] * h] for c in norm_corners], dtype="float32")
    rect = _order_points(pts)
    (tl, tr, br, bl) = rect

    width_a = math.hypot(br[0] - bl[0], br[1] - bl[1])
    width_b = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    max_w = max(100, int(max(width_a, width_b)))

    height_a = math.hypot(tr[0] - br[0], tr[1] - br[1])
    height_b = math.hypot(tl[0] - bl[0], tl[1] - bl[1])
    max_h = max(100, int(max(height_a, height_b)))

    dst = np.array(
        [[0, 0], [max_w - 1, 0], [max_w - 1, max_h - 1], [0, max_h - 1]],
        dtype="float32",
    )
    M = cv2.getPerspectiveTransform(rect, dst)
    return cv2.warpPerspective(img, M, (max_w, max_h), flags=cv2.INTER_CUBIC)


def reduce_shadows(img: np.ndarray) -> np.ndarray:
    """Normalize uneven illumination / shadows while preserving text and ink."""
    planes = cv2.split(img)
    out_planes = []
    for p in planes:
        dilated = cv2.dilate(p, np.ones((7, 7), np.uint8))
        bg = cv2.medianBlur(dilated, 21)
        diff = 255 - cv2.absdiff(p, bg)
        norm = cv2.normalize(diff, None, alpha=0, beta=255, norm_type=cv2.NORM_MINMAX, dtype=cv2.CV_8UC1)
        out_planes.append(norm)
    return cv2.merge(out_planes)


def apply_document_enhancements(
    img: np.ndarray,
    filter_mode: str = "magic",
    brightness: int = 0,
    contrast: float = 1.0,
    rotate_deg: int = 0,
    sharpen: bool = True,
) -> np.ndarray:
    """Apply rotation, shadow reduction, filter, brightness/contrast, and sharpening."""
    out = img.copy()

    # Rotation (0, 90, 180, 270)
    rot = rotate_deg % 360
    if rot == 90:
        out = cv2.rotate(out, cv2.ROTATE_90_CLOCKWISE)
    elif rot == 180:
        out = cv2.rotate(out, cv2.ROTATE_180)
    elif rot == 270:
        out = cv2.rotate(out, cv2.ROTATE_90_COUNTERCLOCKWISE)

    mode = (filter_mode or "original").lower()
    if mode == "magic":
        out = reduce_shadows(out)
        lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l_ch = clahe.apply(l_ch)
        out = cv2.cvtColor(cv2.merge((l_ch, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    elif mode == "grayscale":
        g = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
        out = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    elif mode == "bw":
        g = cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
        g = cv2.GaussianBlur(g, (3, 3), 0)
        bw = cv2.adaptiveThreshold(
            g, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 10
        )
        out = cv2.cvtColor(bw, cv2.COLOR_GRAY2BGR)

    # Brightness (-100..100) and contrast (0.5..2.0)
    if brightness != 0 or abs(contrast - 1.0) > 0.01:
        out = cv2.convertScaleAbs(out, alpha=float(contrast), beta=int(brightness))

    if sharpen and mode != "bw":
        kernel = np.array([[0, -0.5, 0], [-0.5, 3.0, -0.5], [0, -0.5, 0]], dtype=np.float32)
        out = cv2.filter2D(out, -1, kernel)

    return out


def images_to_pdf_bytes(jpeg_pages: List[bytes]) -> bytes:
    """Combine ordered JPEG page bytes into a single multi-page PDF."""
    doc = pymupdf.open()
    try:
        for jb in jpeg_pages:
            img_doc = pymupdf.open(stream=jb, filetype="jpeg")
            rect = img_doc[0].rect
            page = doc.new_page(width=rect.width, height=rect.height)
            page.insert_image(rect, stream=jb)
            img_doc.close()
        out = io.BytesIO()
        doc.save(out, deflate=True)
        return out.getvalue()
    finally:
        doc.close()
