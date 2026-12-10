import json
import os
import uuid
import urllib.request
from typing import Optional, Tuple
import cv2
import numpy as np


def is_oxr_enabled() -> bool:
    return bool(os.getenv("OXR_BASE_URL", "").strip())


def parse_cell_with_oxr(crop: np.ndarray, timeout_sec: float = 8.0) -> Optional[str]:
    """
    Optional connector for a self-hosted SoMarkAI/OXR Docker service (/v1/parse/sync).
    Only called when OXR_BASE_URL is explicitly configured in environment variables.
    """
    base_url = os.getenv("OXR_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        return None

    api_key = os.getenv("OXR_API_KEY", "dummy").strip()
    ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        return None

    boundary = f"----OXRBoundary{uuid.uuid4().hex}"
    parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"api_key\"\r\n\r\n{api_key}\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"output_formats\"\r\n\r\nmarkdown\r\n".encode(),
        (
            f"--{boundary}\r\n"
            f"Content-Disposition: form-data; name=\"file\"; filename=\"cell.jpg\"\r\n"
            f"Content-Type: image/jpeg\r\n\r\n"
        ).encode()
        + buf.tobytes()
        + f"\r\n--{boundary}--\r\n".encode(),
    ]
    body = b"".join(parts)

    req = urllib.request.Request(
        f"{base_url}/v1/parse/sync",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            # SoMark/OXR sync response contains markdown/content under outputs or markdown field
            md = (
                data.get("markdown")
                or data.get("outputs", {}).get("markdown")
                or data.get("data", {}).get("markdown")
                or ""
            )
            return md.strip() or None
    except Exception:
        return None
