from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .e2e_models import E2ETestCase


def load_home_context(path: str | Path) -> dict[str, Any]:
    """Load home context from JSON or the Markdown-like HOME_CONTEXT export."""
    context_path = Path(path)
    raw = context_path.read_text(encoding="utf-8")
    if context_path.suffix.lower() == ".json":
        return json.loads(raw)
    return parse_home_context_text(raw)


def parse_home_context_text(raw: str) -> dict[str, Any]:
    """Parse the Markdown-like HOME_CONTEXT format exported by the real system.

    The parser intentionally keeps the source vocabulary (device IDs, trait IDs,
    feature names and option values) so the normalized result can be sent to an
    SDK adapter or included in the evaluator prompt without losing information.
    """

    context: dict[str, Any] = {
        "system": {},
        "priority_room": {},
        "scenes": [],
        "traits": [],
        "floors": [],
        "rooms": [],
        "devices": [],
        "cameras": [],
    }
    section = ""
    current: dict[str, Any] | None = None
    current_feature: dict[str, Any] | None = None

    section_names = {
        "System:": "system",
        "Priority Room:": "priority_room",
        "Scenes:": "scenes",
        "Traits:": "traits",
        "Floors:": "floors",
        "Rooms:": "rooms",
        "Devices:": "devices",
        "Cameras:": "cameras",
    }

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("###"):
            continue
        if line in section_names:
            section = section_names[line]
            current = None
            current_feature = None
            continue

        item = line[2:].strip() if line.startswith("- ") else line

        if section == "system":
            location = re.search(r"lat\s*=\s*([-+\d.]+)\s*,\s*lon\s*=\s*([-+\d.]+)", item)
            if location:
                context["system"]["location"] = {
                    "lat": float(location.group(1)),
                    "lon": float(location.group(2)),
                }
            continue

        if section == "priority_room":
            context["priority_room"] = _parse_identity_line(item)
            continue

        if section in {"scenes", "floors", "rooms", "cameras"}:
            if item.startswith("id=") or item.startswith("id ") or item.startswith("id:"):
                parsed = _parse_identity_line(item)
                if parsed:
                    context[section].append(parsed)
            continue

        if section == "traits":
            if item.startswith("id ") or item.startswith("id:") or item.startswith("id="):
                current = _parse_trait_line(item)
                context["traits"].append(current)
            elif current is not None:
                _parse_trait_property(current, item)
            continue

        if section == "devices":
            if item.startswith("id ") or item.startswith("id:") or item.startswith("id="):
                current = _parse_device_line(item)
                current_feature = None
                context["devices"].append(current)
            elif item.startswith("feature:"):
                current_feature = _parse_feature_line(item)
                if current is not None:
                    current.setdefault("features", []).append(current_feature)
            elif item.startswith("command:"):
                if current is not None:
                    current.setdefault("commands", []).append(item.split(":", 1)[1].strip())
            elif current_feature is not None:
                _parse_feature_property(current_feature, item)
            continue

    return context


def _parse_identity_line(value: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    match = re.search(r"(?:^|\s)id\s*[:=]?\s*([^\s,]+)", value)
    if match:
        result["id"] = match.group(1)
    for key in ("name", "floor_id", "room_id", "room_name"):
        match = re.search(rf"{key}\s*=\s*([^,)]+)", value)
        if match:
            result[key] = match.group(1).strip()
    return result


def _parse_trait_line(value: str) -> dict[str, Any]:
    result = _parse_identity_line(value)
    desc = re.search(r"desc:\s*(.*)$", value)
    if desc:
        result["description"] = desc.group(1).strip()
    return result


def _parse_device_line(value: str) -> dict[str, Any]:
    result = _parse_identity_line(value)
    result.setdefault("features", [])
    result.setdefault("commands", [])
    return result


def _parse_feature_line(value: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    body = value.split(":", 1)[1].strip()
    parts = [part.strip() for part in body.split(",")]
    if parts:
        result["name"] = parts[0]
    for part in parts[1:]:
        if "=" in part:
            key, item = part.split("=", 1)
            result[key.strip()] = item.strip()
    return result


def _parse_trait_property(target: dict[str, Any], value: str) -> None:
    if value.startswith("type"):
        target["type"] = value.split(":", 1)[-1].strip()
    elif value.startswith("desc:"):
        target["description"] = value.split(":", 1)[1].strip()


def _parse_feature_property(target: dict[str, Any], value: str) -> None:
    if value.startswith("desc:"):
        target["description"] = value.split(":", 1)[1].strip()
        return
    if value.startswith("options:"):
        options: dict[str, int] = {}
        for key, item in re.findall(r"([\w-]+)\s*=\s*(-?\d+(?:\.\d+)?)", value):
            number = float(item)
            options[key] = int(number) if number.is_integer() else number
        target["options"] = options
        return
    match = re.match(r"(min|max|step)\s*=\s*(-?\d+(?:\.\d+)?)", value)
    if match:
        number = float(match.group(2))
        target[match.group(1)] = int(number) if number.is_integer() else number


def load_e2e_manifest(path: str | Path, base_dir: Path) -> list[E2ETestCase]:
    with Path(path).open("r", encoding="utf-8") as f:
        data = json.load(f)

    seen_ids: set[str] = set()
    seen_audio: set[str] = set()
    cases: list[E2ETestCase] = []
    errors: list[str] = []

    for index, item in enumerate(data.get("cases", []), start=1):
        case = E2ETestCase(**item)
        if case.test_case_id in seen_ids:
            errors.append(f"Duplicate test_case_id: {case.test_case_id}")
        seen_ids.add(case.test_case_id)

        normalized_audio = case.audio_file.replace("\\", "/").lower()
        if normalized_audio in seen_audio:
            errors.append(f"Duplicate audio_file mapping: {case.audio_file}")
        seen_audio.add(normalized_audio)

        audio_path = base_dir / case.audio_file
        if not audio_path.parent.exists():
            errors.append(f"Audio parent folder missing for case {case.test_case_id}: {audio_path.parent}")

        if not case.utterance_text.strip():
            errors.append(f"Missing utterance_text at case #{index}: {case.test_case_id}")

        if case.test_type in ("device_control", "scene_activation") and not case.expected_result.strip():
            errors.append(f"Missing expected_result for control case: {case.test_case_id}")

        cases.append(case)

    if errors:
        raise ValueError("Manifest validation failed:\n" + "\n".join(f"- {e}" for e in errors))
    return cases

