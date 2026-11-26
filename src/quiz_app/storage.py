from __future__ import annotations

import os
import sys
from pathlib import Path


def default_db_path() -> Path:
    """Use the project or portable distribution root, regardless of the working directory."""
    db_path = os.environ.get("PYQUIZ_DB_PATH", "").strip()
    if db_path:
        return Path(db_path).expanduser().resolve()

    root = Path(__file__).resolve().parents[2]
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
        # A build launched directly from this checkout shares the source database.
        if root.parent.name == "dist":
            checkout = root.parent.parent
            if (checkout / "run.py").is_file() and (checkout / "src" / "quiz_app").is_dir():
                root = checkout
    return root / "data" / "quiz_app.db"
