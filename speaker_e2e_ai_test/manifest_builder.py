from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any


def build_manifest(mapping_csv: str, output_path: str, manifest_id: str = "generated-manifest") -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    seen_audio: set[str] = set()
    seen_ids: set[str] = set()
    errors: list[str] = []

    with Path(mapping_csv).open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        required = {"audio_file", "utterance_text"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError("Mapping CSV must include audio_file and utterance_text columns.")

        for index, row in enumerate(reader, start=1):
            audio_file = (row.get("audio_file") or "").strip()
            utterance_text = (row.get("utterance_text") or "").strip()
            test_type = (row.get("test_type") or "content_question").strip()
            test_case_id = (row.get("test_case_id") or f"TC_{index:04d}").strip()

            if not audio_file:
                errors.append(f"Row {index}: missing audio_file")
            if not utterance_text:
                errors.append(f"Row {index}: missing utterance_text")
            if audio_file.lower() in seen_audio:
                errors.append(f"Row {index}: duplicate audio_file {audio_file}")
            if test_case_id in seen_ids:
                errors.append(f"Row {index}: duplicate test_case_id {test_case_id}")
            seen_audio.add(audio_file.lower())
            seen_ids.add(test_case_id)

            inferred_fields = [
                "test_type" if not row.get("test_type") else "",
                "expected_result",
                "expected_device_state",
                "required_answer_points",
            ]
            inferred_fields = [item for item in inferred_fields if item]

            cases.append(
                {
                    "test_case_id": test_case_id,
                    "audio_file": audio_file,
                    "utterance_text": utterance_text,
                    "test_type": test_type,
                    "expected_result": "",
                    "expected_device_state": {},
                    "expected_scene": None,
                    "required_answer_points": [],
                    "notes": "Generated from mapping CSV. Người dùng cần bổ sung expected_result/expected_device_state/required_answer_points.",
                    "inferred_fields": inferred_fields,
                }
            )

    if errors:
        raise ValueError("Mapping validation failed:\n" + "\n".join(f"- {error}" for error in errors))

    manifest = {"manifest_id": manifest_id, "cases": cases}
    Path(output_path).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--mapping", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--manifest-id", default="generated-manifest")
    args = parser.parse_args()
    manifest = build_manifest(args.mapping, args.out, args.manifest_id)
    print(f"Wrote {len(manifest['cases'])} cases to {args.out}")


if __name__ == "__main__":
    main()

