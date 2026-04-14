"""Launch the Hermes Streamlit UI (repo root as cwd for Gmail OAuth files)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def main() -> None:
    app = Path(__file__).resolve().parent / "streamlit_app.py"
    repo_root = Path(__file__).resolve().parents[2]
    cmd = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app),
        "--server.address=localhost",
    ]
    raise SystemExit(subprocess.call(cmd, cwd=str(repo_root)))
