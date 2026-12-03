from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import AudioCase


def load_config(path: str | Path) -> dict[str, Any]:
    config_path = Path(path)
    with config_path.open("r", encoding="utf-8") as f:
        if config_path.suffix.lower() == ".json":
            return json.load(f)
        try:
            import yaml
        except ImportError as exc:
            raise RuntimeError("Install PyYAML or use a .json config file.") from exc
        return yaml.safe_load(f)


def load_manifest(path: str | Path) -> dict[str, AudioCase]:
    cases: dict[str, AudioCase] = {}
    with Path(path).open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            case = AudioCase(**item)
            cases[case.audio_id] = case
    return cases


def load_plan(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as f:
        return json.load(f)

