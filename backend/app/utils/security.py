import re
import time
from pathlib import Path


def mask_contact(contact: str) -> str:
    digits = re.sub(r"\D", "", str(contact or ""))
    if len(digits) >= 10:
        return f"******{digits[-4:]}"
    if len(digits) >= 4:
        return f"{'*' * (len(digits) - 4)}{digits[-4:]}"
    return "****" if digits else ""


def mask_aadhaar(aadhaar: str) -> str:
    digits = re.sub(r"\D", "", str(aadhaar or ""))
    if len(digits) >= 4:
        return f"XXXX-XXXX-{digits[-4:]}"
    return "XXXX-XXXX-XXXX" if digits else ""


def normalize_digits(val: str) -> str:
    return re.sub(r"\D", "", str(val or "").strip())


def normalize_name(name: str) -> str:
    s = str(name or "").upper().strip()
    s = re.sub(r"[^A-Z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def normalize_center(center: str) -> str:
    s = str(center or "").upper().strip()
    # Remove trailing center code in parentheses like (370618)
    s = re.sub(r"\(\s*\d+\s*\)", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def cleanup_old_files(directory: Path, max_age_seconds: int = 86400) -> int:
    """Remove temporary files older than max_age_seconds."""
    if not directory.exists():
        return 0
    now = time.time()
    removed = 0
    for p in directory.iterdir():
        try:
            if now - p.stat().st_mtime > max_age_seconds:
                if p.is_file():
                    p.unlink()
                    removed += 1
        except OSError:
            pass
    return removed
