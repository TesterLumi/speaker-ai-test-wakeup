from speaker_e2e_ai_test.models import AudioCase, SdkResult
from speaker_e2e_ai_test.rule_scorer import RuleScorer


def test_rule_scorer_passes_matching_case():
    case = AudioCase(
        audio_id="A001",
        file="audio.wav",
        transcript="bat den phong khach",
        language="vi",
        accent="north",
        speaker_gender="female",
        scenario="smart_home_light",
        noise="quiet",
        distance="sdk_audio",
        expected_intent="group_control",
        expected_slots={"room": "phong khach", "power": 1},
        expected_tool={"name": "group_control", "arguments": {"features": {"power": 1}}},
        expected_response_style="short_confirmation",
    )
    result = SdkResult(
        asr_text="bat den phong khach",
        intent="group_control",
        slots={"room": "phong khach", "power": 1, "device_type": "light"},
        tool_call={"name": "group_control", "arguments": {"target": "living_room_light", "features": {"power": 1}}},
        assistant_response="Da bat.",
        latency_ms={"end_to_end": 900},
        status="success",
    )

    score = RuleScorer().score(case, result)

    assert score.passed
    assert score.error_category == "none"

