from pathlib import Path
from typing import Iterator, Tuple
import cv2
import numpy as np
import pymupdf


def get_pdf_page_count(pdf_path: Path) -> int:
    doc = pymupdf.open(pdf_path)
    count = len(doc)
    doc.close()
    return count


def iter_pdf_pages_as_images(pdf_path: Path, dpi: int = 250) -> Iterator[Tuple[int, np.ndarray]]:
    """Yield (1-based page_number, BGR image) one page at a time to bound memory."""
    doc = pymupdf.open(pdf_path)
    try:
        for idx, page in enumerate(doc):
            pix = page.get_pixmap(dpi=dpi)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            if pix.n == 4:
                img = cv2.cvtColor(img, cv2.COLOR_RGBA2BGR)
            elif pix.n == 1:
                img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            else:
                img = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            yield idx + 1, img
    finally:
        doc.close()
