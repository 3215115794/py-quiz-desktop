from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from functools import lru_cache
from os import environ
from pathlib import Path


REPAIR_DATA_FILENAME = "numeric_stem_repair.json"


@dataclass(frozen=True)
class NumericStemRepairMatch:
    question_id: int
    old_stem: str
    new_stem: str


def repair_stem(stem: str) -> str | None:
    fixed = numeric_stem_repair_map().get(stem)
    return fixed if fixed and fixed != stem else None


def numeric_stem_repair_count() -> int:
    return len(numeric_stem_repair_map())


@lru_cache(maxsize=1)
def numeric_stem_repair_map() -> dict[str, str]:
    path = _find_repair_data_path()
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    repairs = payload.get("repairs", [])
    mapping: dict[str, str] = {}
    for item in repairs:
        if not isinstance(item, dict):
            continue
        old_stem = str(item.get("old_stem", "")).strip()
        new_stem = str(item.get("new_stem", "")).strip()
        if old_stem and new_stem and old_stem != new_stem:
            mapping[old_stem] = new_stem
    return mapping


def _find_repair_data_path() -> Path | None:
    for path in _candidate_repair_data_paths():
        if path.exists():
            return path
    return None


def _candidate_repair_data_paths() -> tuple[Path, ...]:
    module_path = Path(__file__).resolve()
    local_app_data = Path(
        environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    )
    candidates = [
        local_app_data / "PyQuizDesktop" / REPAIR_DATA_FILENAME,
        module_path.parent / "data" / REPAIR_DATA_FILENAME,
        module_path.parents[2] / "data" / REPAIR_DATA_FILENAME,
    ]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "data" / REPAIR_DATA_FILENAME)
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.append(Path(bundle_root) / "quiz_app" / "data" / REPAIR_DATA_FILENAME)
    return tuple(candidates)
