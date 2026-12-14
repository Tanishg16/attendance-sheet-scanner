"""Build the standalone FastAPI + RapidOCR sidecar bundle using PyInstaller (--onedir).

Outputs the runnable bundle to ../src-tauri/resources/backend/ so Tauri can
package it directly inside the Windows/macOS/Linux desktop installer.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent
TAURI_BACKEND_DIR = REPO_ROOT / "src-tauri" / "resources" / "backend"
BUILD_DIST_DIR = BACKEND_DIR / "dist"
BUILD_WORK_DIR = BACKEND_DIR / "build"


def main() -> None:
    sep = ";" if os.name == "nt" else ":"
    model_src = BACKEND_DIR / "models" / "en_PP-OCRv3_rec_infer.onnx"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "attendance-backend",
        "--distpath",
        str(BUILD_DIST_DIR),
        "--workpath",
        str(BUILD_WORK_DIR),
        "--specpath",
        str(BACKEND_DIR),
        "--paths",
        str(BACKEND_DIR),
        "--collect-all",
        "rapidocr_onnxruntime",
        "--collect-all",
        "onnxruntime",
        "--collect-submodules",
        "uvicorn",
        "--hidden-import",
        "multipart",
        "--hidden-import",
        "python_multipart",
    ]

    if os.name == "nt":
        cmd.append("--noconsole")

    if model_src.is_file():
        cmd.extend(["--add-data", f"{model_src}{sep}models"])

    cmd.append(str(BACKEND_DIR / "desktop_sidecar.py"))

    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=str(BACKEND_DIR))

    built_dir = BUILD_DIST_DIR / "attendance-backend"
    if not built_dir.is_dir():
        raise RuntimeError(f"Expected PyInstaller output at {built_dir}")

    if TAURI_BACKEND_DIR.exists():
        shutil.rmtree(TAURI_BACKEND_DIR)
    shutil.copytree(built_dir, TAURI_BACKEND_DIR)
    (TAURI_BACKEND_DIR / ".gitkeep").touch()
    print(f"Sidecar bundle copied to {TAURI_BACKEND_DIR}")


if __name__ == "__main__":
    main()
