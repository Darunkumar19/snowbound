"""Copy snowbound_core/ into backend/.layer/python/ so SAM can upload it as the CoreLayer.

Run before every `sam build`:
    python scripts/build_layer.py && cd backend && sam build
Plain Python, so it works the same on Windows, macOS and Linux (no make needed).
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "snowbound_core"
DEST = ROOT / "backend" / ".layer" / "python" / "snowbound_core"


def main() -> None:
    if DEST.parent.parent.exists():
        shutil.rmtree(DEST.parent.parent)
    shutil.copytree(SRC, DEST, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    files = sum(1 for p in DEST.rglob("*") if p.is_file())
    print(f"layer ready: {DEST.relative_to(ROOT)} ({files} files)")


if __name__ == "__main__":
    main()
