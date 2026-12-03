from __future__ import annotations

import json
import os
import base64
import mimetypes
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Protocol

from .e2e_models import E2EPlaybackResult, E2ETestCase, EvaluationResult


class E2EEvaluator(Protocol):
    def evaluate(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> EvaluationResult:
        ...


def _normalize_text(value: str) -> str:
    return " ".join(value.lower().strip().split())


def _contains_all_expected(actual: dict[str, Any], expected: dict[str, Any]) -> tuple[bool, list[str]]:
    missing: list[str] = []
    for key, expected_value in expected.items():
        if key not in actual:
            missing.append(f"missing key {key}")
            continue
        actual_value = actual[key]
        if isinstance(expected_value, dict):
            if not isinstance(actual_value, dict):
                missing.append(f"{key}: expected object, got {type(actual_value).__name__}")
                continue
            ok, nested_missing = _contains_all_expected(actual_value, expected_value)
            missing.extend(f"{key}.{item}" for item in nested_missing)
        elif actual_value != expected_value:
            missing.append(f"{key}: expected {expected_value!r}, got {actual_value!r}")
    return not missing, missing


class MockE2EEvaluator:
    def __init__(self, content_pass_threshold: int = 80) -> None:
        self.content_pass_threshold = content_pass_threshold

    def evaluate(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> EvaluationResult:
        if playback.error:
            if playback.error == "TIMEOUT":
                return EvaluationResult(
                    status="TIMEOUT",
                    actual_result=playback.actual_result,
                    reason="Không nhận được phản hồi trong thời gian chờ.",
                )
            return EvaluationResult(status="ERROR", actual_result=playback.actual_result, reason=playback.error)

        if case.test_type in ("device_control", "scene_activation"):
            return self._evaluate_control(case, playback)
        if case.test_type in ("home_info_question", "content_question"):
            return self._evaluate_content(case, playback, home_context)
        return EvaluationResult(
            status="ERROR",
            actual_result=playback.actual_result,
            reason=f"Unsupported test_type: {case.test_type}",
        )

    def _evaluate_control(self, case: E2ETestCase, playback: E2EPlaybackResult) -> EvaluationResult:
        if not case.expected_device_state and not case.expected_scene:
            return EvaluationResult(
                status="INCONCLUSIVE",
                actual_result=playback.actual_result,
                reason="Case điều khiển chưa có expected_device_state hoặc expected_scene để xác nhận.",
            )

        if not playback.actual_device_state:
            return EvaluationResult(
                status="INCONCLUSIVE",
                actual_result=playback.actual_result,
                reason="Không có telemetry/trạng thái thực tế; không kết luận PASS chỉ dựa vào câu trả lời bằng lời.",
            )

        ok, mismatches = _contains_all_expected(playback.actual_device_state, case.expected_device_state)
        return EvaluationResult(
            status="PASS" if ok else "FAIL",
            actual_result=playback.actual_result,
            reason="Trạng thái thực tế khớp kỳ vọng." if ok else "Trạng thái thực tế không khớp: " + "; ".join(mismatches),
            missing_or_wrong_info=mismatches,
        )

    def _evaluate_content(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> EvaluationResult:
        response = _normalize_text(playback.response_text)
        if not response:
            return EvaluationResult(status="FAIL", actual_result="", reason="Không có câu trả lời dạng text để chấm.")

        required_points = [_normalize_text(point) for point in case.required_answer_points]
        covered = [point for point in required_points if point in response]
        missing = [point for point in required_points if point not in response]

        # Mock scoring is deterministic and conservative. A real LLM evaluator can replace this module.
        truthfulness_score = 40 if not missing else max(10, round(40 * len(covered) / max(1, len(required_points))))
        key_points_score = 25 if not missing else round(25 * len(covered) / max(1, len(required_points)))
        relevance_score = 15 if any(token in response for token in _normalize_text(case.utterance_text).split()[:3]) or covered else 10
        context_score = 10 if self._has_context_support(response, home_context) or covered else 5
        clarity_score = 10 if 2 <= len(response.split()) <= 30 else 6
        total = truthfulness_score + key_points_score + relevance_score + context_score + clarity_score

        status = "PASS" if total >= self.content_pass_threshold else "FAIL"
        reason = "Câu trả lời đạt ngưỡng nội dung." if status == "PASS" else "Câu trả lời chưa đạt ngưỡng nội dung."
        if missing:
            reason += " Thiếu ý chính: " + ", ".join(missing)

        return EvaluationResult(
            status=status,
            actual_result=playback.response_text,
            reason=reason,
            truthfulness_score=truthfulness_score,
            key_points_score=key_points_score,
            relevance_score=relevance_score,
            context_score=context_score,
            clarity_score=clarity_score,
            total_score=total,
            missing_or_wrong_info=missing,
            evaluator_raw={"provider": "mock", "covered_points": covered},
        )

    @staticmethod
    def _has_context_support(response: str, home_context: dict[str, Any]) -> bool:
        context_text = _normalize_text(str(home_context))
        return any(token and token in context_text for token in response.split())


class NeedsReviewEvaluator:
    def evaluate(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> EvaluationResult:
        return EvaluationResult(
            status="NEEDS_REVIEW",
            actual_result=playback.actual_result or playback.response_text,
            reason="Chưa cấu hình evaluator AI/rule phù hợp; đã lưu phản hồi để review thủ công.",
        )


class GeminiContentEvaluator(MockE2EEvaluator):
    """Gemini-backed evaluator for content answers; control cases stay rule-based."""

    def __init__(self, model: str, content_pass_threshold: int = 80) -> None:
        super().__init__(content_pass_threshold=content_pass_threshold)
        try:
            from google import genai
        except ImportError as exc:
            raise RuntimeError("Install google-genai package to use evaluator.provider=gemini") from exc
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is required when evaluator.provider=gemini")
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def _evaluate_content(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> EvaluationResult:
        prompt = {
            "role": "Bạn là evaluator cho loa trợ lý ảo tiếng Việt.",
            "task": "Chấm câu trả lời theo rubric và chỉ trả JSON.",
            "rubric": {
                "truthfulness_score": "0-40, đúng sự thật theo home_context và expected_result",
                "key_points_score": "0-25, đủ required_answer_points",
                "relevance_score": "0-15, liên quan trực tiếp câu hỏi",
                "context_score": "0-10, phù hợp ngữ cảnh và dữ liệu nhà",
                "clarity_score": "0-10, rõ ràng dễ hiểu",
            },
            "pass_threshold": self.content_pass_threshold,
            "case": {
                "test_case_id": case.test_case_id,
                "utterance_text": case.utterance_text,
                "expected_result": case.expected_result,
                "required_answer_points": case.required_answer_points,
            },
            "home_context": home_context,
            "speaker_response_text": playback.response_text,
            "required_json": {
                "truthfulness_score": 0,
                "key_points_score": 0,
                "relevance_score": 0,
                "context_score": 0,
                "clarity_score": 0,
                "total_score": 0,
                "status": "PASS|FAIL",
                "reason": "ngắn gọn",
                "missing_or_wrong_info": [],
            },
        }
        response = self.client.models.generate_content(
            model=self.model,
            contents=json.dumps(prompt, ensure_ascii=False),
            config={"response_mime_type": "application/json"},
        )
        data = json.loads(response.text or "{}")
        total = int(data.get("total_score", 0))
        status = "PASS" if total >= self.content_pass_threshold else "FAIL"
        return EvaluationResult(
            status=status,
            actual_result=playback.response_text,
            reason=str(data.get("reason", "")),
            truthfulness_score=int(data.get("truthfulness_score", 0)),
            key_points_score=int(data.get("key_points_score", 0)),
            relevance_score=int(data.get("relevance_score", 0)),
            context_score=int(data.get("context_score", 0)),
            clarity_score=int(data.get("clarity_score", 0)),
            total_score=total,
            missing_or_wrong_info=list(data.get("missing_or_wrong_info", [])),
            evaluator_raw=data,
        )


GEMINI_AUDIO_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "transcript": {"type": "string"},
        "test_type": {"type": "string"},
        "is_correct": {"type": ["boolean", "null"]},
        "score_percent": {"type": ["integer", "null"]},
        "criteria_scores": {
            "type": "object",
            "properties": {
                "truthfulness": {"type": ["integer", "null"]},
                "key_points": {"type": ["integer", "null"]},
                "relevance": {"type": ["integer", "null"]},
                "context": {"type": ["integer", "null"]},
                "clarity": {"type": ["integer", "null"]},
            },
        },
        "reason": {"type": "string"},
        "missing_points": {"type": "array", "items": {"type": "string"}},
        "incorrect_or_unsupported_claims": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
    },
    "required": [
        "transcript",
        "test_type",
        "is_correct",
        "score_percent",
        "criteria_scores",
        "reason",
        "missing_points",
        "incorrect_or_unsupported_claims",
        "confidence",
    ],
}


class GeminiAudioEvaluator(MockE2EEvaluator):
    """Gemini Audio Understanding evaluator for real speaker response audio."""

    def __init__(
        self,
        model: str,
        content_pass_threshold: int = 80,
        request_timeout_seconds: float = 15.0,
        request_attempts: int = 3,
        fallback_models: list[str] | None = None,
    ) -> None:
        super().__init__(content_pass_threshold=content_pass_threshold)
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is required when evaluator.provider=gemini_audio")
        self.api_key = api_key
        self.model = model
        self.request_timeout_seconds = request_timeout_seconds
        self.request_attempts = max(1, request_attempts)
        self.fallback_models = (fallback_models if fallback_models is not None
                                else ["gemini-2.5-flash", "gemini-flash-latest"])

    def evaluate(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> EvaluationResult:
        if playback.error:
            return super().evaluate(case, playback, home_context)
        if not playback.response_audio_path:
            return EvaluationResult(
                status="ERROR",
                actual_result=playback.actual_result,
                reason="Không có response_audio_path để gửi Gemini Audio Understanding.",
            )

        data = self._call_gemini_audio(case, playback, home_context)
        transcript = str(data.get("transcript", ""))
        print(f"  [AI Evaluator] Nội dung loa nói: \"{transcript}\"")
        criteria = data.get("criteria_scores") or {}
        is_correct = data.get("is_correct")
        score_percent = data.get("score_percent")
        missing = list(data.get("missing_points") or [])
        unsupported = list(data.get("incorrect_or_unsupported_claims") or [])

        if case.test_type in ("device_control", "scene_activation"):
            if playback.actual_device_state:
                ok, mismatches = _contains_all_expected(playback.actual_device_state, case.expected_device_state)
                status = "PASS" if ok and is_correct is not False else "FAIL"
                reason = str(data.get("reason", ""))
                if not ok:
                    reason = "Telemetry/trạng thái thực tế không khớp: " + "; ".join(mismatches)
                    missing.extend(mismatches)
            elif is_correct is False:
                status = "FAIL"
                reason = str(data.get("reason", "Gemini nghe thấy phản hồi sai."))
            else:
                status = "INCONCLUSIVE"
                reason = (
                    str(data.get("reason", ""))
                    + " Không có telemetry/trạng thái thực tế để xác minh việc thực thi; "
                    + "không kết luận PASS chỉ dựa trên lời xác nhận."
                ).strip()

            return EvaluationResult(
                status=status,
                actual_result=transcript,
                reason=reason,
                missing_or_wrong_info=missing + unsupported,
                evaluator_raw=data,
            )

        total = int(score_percent or 0)
        status = "PASS" if total >= self.content_pass_threshold else "FAIL"
        return EvaluationResult(
            status=status,
            actual_result=transcript,
            reason=str(data.get("reason", "")),
            truthfulness_score=_as_optional_int(criteria.get("truthfulness")),
            key_points_score=_as_optional_int(criteria.get("key_points")),
            relevance_score=_as_optional_int(criteria.get("relevance")),
            context_score=_as_optional_int(criteria.get("context")),
            clarity_score=_as_optional_int(criteria.get("clarity")),
            total_score=total,
            missing_or_wrong_info=missing + unsupported,
            evaluator_raw=data,
        )

    def _call_gemini_audio(
        self,
        case: E2ETestCase,
        playback: E2EPlaybackResult,
        home_context: dict[str, Any],
    ) -> dict[str, Any]:
        audio_path = Path(playback.response_audio_path or "")
        if not audio_path.exists():
            raise RuntimeError(f"Response audio file not found: {audio_path}")
        audio_bytes = audio_path.read_bytes()
        if len(audio_bytes) > 20 * 1024 * 1024:
            raise RuntimeError("Response audio is larger than 20MB; implement Files API upload for this case.")

        mime_type = _guess_audio_mime(audio_path)
        prompt = {
            "instruction": (
                "Bạn là chuyên gia thẩm định và đánh giá (evaluator) cho loa trợ lý ảo tiếng Việt. "
                "Audio có thể chứa câu lệnh người dùng được phát trước, sau đó mới đến phản hồi của loa trợ lý. "
                "Hãy bỏ qua câu lệnh người dùng ở đầu audio; chỉ chép lại chính xác phần loa trợ lý trả lời (transcript), "
                "và chấm điểm theo đúng rubric. Trả kết quả JSON thuần tuý."
            ),
            "user_request_text": case.utterance_text,
            "test_type": case.test_type,
            "home_context": home_context,
            "expected": {
                "expected_result": case.expected_result,
                "expected_device_state": case.expected_device_state,
                "expected_scene": case.expected_scene,
                "required_answer_points": case.required_answer_points,
                "notes": case.notes,
            },
            "rubric": {
                "device_or_scene": (
                    "Đánh giá phản hồi loa có cho thấy hiểu đúng câu lệnh không. "
                    "Nếu không có telemetry/trạng thái thiết bị thì is_correct có thể null."
                ),
                "content_question": {
                    "truthfulness": 40,
                    "key_points": 25,
                    "relevance": 15,
                    "context": 10,
                    "clarity": 10,
                    "pass_threshold": self.content_pass_threshold,
                },
            },
            "required_json_format": {
                "transcript": "nội dung chính xác từng từ loa đã nói trong audio, để trống nếu không có tiếng nói",
                "test_type": case.test_type,
                "is_correct": True,
                "score_percent": 100,
                "criteria_scores": {
                    "truthfulness": 40,
                    "key_points": 25,
                    "relevance": 15,
                    "context": 10,
                    "clarity": 10,
                },
                "reason": "giải thích ngắn gọn",
                "missing_points": [],
                "incorrect_or_unsupported_claims": [],
                "confidence": 0.95,
            },
        }

        if case.test_type == "wakeup_cycle":
            prompt["instruction"] = (
                "Nghe bản thu test wakeup word. Bỏ qua audio wakeup được máy tính phát ở đầu. "
                "Xác định tiếng tinh/chime xác nhận đánh thức từ loa trợ lý, rồi lời chào tạm biệt "
                "của chính loa đó. Không suy đoán từ tiếng ồn hoặc giọng wakeup. "
                "Trả chime_seconds và goodbye_seconds là thời điểm BẮT ĐẦU từng âm thanh tính "
                "bằng giây từ đầu bản thu; null nếu không nghe thấy hoặc không chắc chắn. "
                "is_correct=true chỉ khi nghe rõ cả hai và đúng thứ tự; transcript chỉ chép lời loa. "
                "Giữ nguyên các khoảng im lặng khi xác định thời điểm. Trả JSON thuần túy."
            )
            prompt["required_json_format"].update(chime_seconds=None, goodbye_seconds=None)

        if case.test_type in ("wakeup_chime", "wakeup_goodbye"):
            is_chime = case.test_type == "wakeup_chime"
            event = "tiếng tinh/chime xác nhận đánh thức" if is_chime else "lời tạm biệt kết thúc phiên"
            key = "chime_seconds" if is_chime else "goodbye_seconds"
            prompt["instruction"] = (
                f"Nghe bản thu test loa trợ lý và xác định {event} từ chính loa trợ lý. "
                "Bỏ qua audio lệnh được máy tính phát ở đầu bản thu. ĐẶC BIỆT không được tính "
                "từ byebye/tạm biệt trong audio lệnh là phản hồi của loa trợ lý. "
                f"Trả {key} là thời điểm BẮT ĐẦU phản hồi, bằng giây từ đầu bản thu; "
                "null nếu không nghe rõ hoặc không chắc chắn. is_correct=true chỉ khi xác nhận "
                f"đúng {event}. Không suy đoán từ giọng wakeup, tiếng ồn hoặc tiếng khác. "
                "transcript chỉ chép lời loa trợ lý. Trả JSON thuần túy."
            )
            prompt["required_json_format"].update({key: None})

        if case.test_type == "wakeup_response":
            prompt["instruction"] = (
                "Nghe bản thu phản hồi sau wakeup, audio lệnh đã được cắt bỏ. "
                "is_correct=true CHỈ khi chính loa trợ lý nói đầy đủ câu: "
                "Dạ em nghe rồi, anh chị cần em hỗ trợ điều gì ạ. "
                "Bỏ qua khác biệt dấu câu, viết hoa và cách chép rồi/rôi, e/em. "
                "Nếu không nghe được loa nói đầy đủ câu trên thì is_correct=false (FAIL), bao gồm im lặng, không nghe rõ, chỉ tiếng tinh, câu dạ em đây, lời khác hoặc câu thiếu nội dung. "
                "Không tính giọng người xung quanh, tiếng ồn hoặc âm thanh từ file lệnh. "
                "assistant_response_detected=true khi nghe rõ lời chính loa trợ lý; "
                "assistant_response_seconds là giây bắt đầu câu phản hồi từ đầu bản thu, "
                "null nếu không chắc. transcript chép đúng lời loa; reason giải thích kết luận. "
                "Chỉ trả một JSON object."
            )
            prompt["required_json_format"].update(
                assistant_response_detected=False, assistant_response_seconds=None)

        if case.test_type == "wakeup_weather":
            prompt["instruction"] = (
                "Bản thu gồm phản hồi sau wakeup và phản hồi sau câu hỏi, ranh giới trong notes. "
                "Giọng lệnh máy tính đã cắt bỏ. Nghe ngay từ đầu mỗi pha; các câu dạ em đây, "
                "có em, em đây, tôi đây, lời chào hoặc lời trả lời bất kỳ của loa đều tính. "
                "PASS khi có tiếng tinh/chime HOẶC có lời trả lời của chính loa trợ lý ở BẤT KỲ pha nào. "
                "KHÔNG chấm nội dung đúng/sai, KHÔNG bắt buộc thời tiết. Yêu cầu nói lại, "
                "thông báo lỗi, không lấy được thời tiết hoặc trả lời không liên quan vẫn PASS "
                "nếu thực sự là lời trợ lý. Không tính giọng file lệnh, tiếng ồn, nhạc hoặc người "
                "xung quanh là phản hồi. Nếu không chắc nguồn âm, không suy đoán là trợ lý. "
                "Trả chime_detected/chime_seconds cho âm báo; assistant_response_detected/"
                "assistant_response_seconds cho lời trợ lý đầu tiên trong một trong hai pha. "
                "Thời điểm tính bằng giây từ đầu bản thu ghép; null nếu không có hoặc không chắc. "
                "is_correct=true khi có ít nhất một bằng chứng đánh thức trên. "
                "weather_response_detected/weather_seconds chỉ là thông tin bổ sung, KHÔNG là "
                "điều kiện PASS. transcript chép lời trợ lý bất kể nội dung. "
                "Byebye dọn phiên không nằm trong bản thu chấm. Chỉ trả một JSON object."
            )
            prompt["required_json_format"].update(chime_seconds=None, weather_seconds=None,
                weather_response_detected=False, chime_detected=False,
                assistant_response_detected=False, assistant_response_seconds=None)

        payload = {
            "contents": [
                {
                    "parts": [
                        {"text": json.dumps(prompt, ensure_ascii=False)},
                        {
                            "inline_data": {
                                "mime_type": mime_type,
                                "data": base64.b64encode(audio_bytes).decode("utf-8"),
                            }
                        },
                    ]
                }
            ],
            "generationConfig": {
                "response_mime_type": "application/json"
            },
        }
        encoded_data = json.dumps(payload).encode("utf-8")

        models_to_try = [self.model]
        for fallback in self.fallback_models:
            if fallback not in models_to_try:
                models_to_try.append(fallback)

        last_error = None
        for current_model in models_to_try:
            print(f"  [AI Evaluator] Đang gửi audio ({len(audio_bytes) // 1024} KB) tới {current_model}...")
            endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{current_model}:generateContent"
            request = urllib.request.Request(
                endpoint,
                data=encoded_data,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key,
                },
                method="POST",
            )
            for attempt in range(self.request_attempts):
                try:
                    t_start = time.perf_counter()
                    with urllib.request.urlopen(request, timeout=self.request_timeout_seconds) as response:
                        response_data = json.loads(response.read().decode("utf-8"))
                        output_text = _extract_gemini_output_text(response_data)
                        parsed = json.loads(output_text)
                        if isinstance(parsed, list) and len(parsed) == 1:
                            parsed = parsed[0]
                        if not isinstance(parsed, dict):
                            raise ValueError("Gemini phải trả một JSON object đánh giá duy nhất.")
                        self.model = current_model
                        duration = time.perf_counter() - t_start
                        print(f"  [AI Evaluator] Gemini phản hồi sau {duration:.1f}s.")
                        return parsed
                except urllib.error.HTTPError as exc:
                    body = exc.read().decode("utf-8", errors="replace")
                    last_error = RuntimeError(f"Gemini API HTTP {exc.code} ({current_model}): {body}")
                    if exc.code == 404:
                        print(f"  [AI Evaluator] Model {current_model} không hỗ trợ (HTTP 404), thử model tiếp theo...")
                        break
                    if exc.code in (503, 429):
                        backoff = 2 * (attempt + 1)
                        if attempt + 1 < self.request_attempts:
                            print(
                                f"  [AI Evaluator] Model {current_model} bận/quá tải tạm thời (HTTP {exc.code}), "
                                f"đợi {backoff}s rồi thử lại (lần {attempt + 2}/{self.request_attempts})..."
                            )
                            time.sleep(backoff)
                            continue
                        else:
                            print(
                                f"  [AI Evaluator] Model {current_model} vẫn trả về HTTP {exc.code} "
                                f"sau {self.request_attempts} lần thử, chuyển model tiếp theo..."
                            )
                            break
                    if attempt + 1 < self.request_attempts:
                        time.sleep(1)
                except Exception as exc:
                    last_error = exc
                    if attempt + 1 < self.request_attempts:
                        time.sleep(1)

        raise last_error or RuntimeError("Không thể gọi Gemini Audio API.")


def _guess_audio_mime(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(str(path))
    if guessed:
        return guessed
    suffix = path.suffix.lower()
    if suffix == ".wav":
        return "audio/wav"
    if suffix == ".mp3":
        return "audio/mp3"
    return "audio/wav"


def _extract_gemini_output_text(response_data: dict[str, Any]) -> str:
    candidates = response_data.get("candidates") or []
    if candidates:
        content = candidates[0].get("content") or {}
        parts = content.get("parts") or []
        if parts and isinstance(parts[0].get("text"), str):
            return parts[0]["text"]
    if isinstance(response_data.get("output_text"), str):
        return response_data["output_text"]
    interaction = response_data.get("interaction")
    if isinstance(interaction, dict) and isinstance(interaction.get("output_text"), str):
        return interaction["output_text"]
    if isinstance(response_data.get("text"), str):
        return response_data["text"]
    raise RuntimeError(f"Could not find Gemini output_text in response: {json.dumps(response_data)[:500]}")


def _as_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    return int(value)


def build_e2e_evaluator(config: dict[str, Any]) -> E2EEvaluator:
    provider = config.get("provider", "mock")
    if provider == "mock":
        return MockE2EEvaluator(content_pass_threshold=int(config.get("content_pass_threshold", 80)))
    if provider == "none":
        return NeedsReviewEvaluator()
    if provider == "gemini":
        return GeminiContentEvaluator(
            model=config.get("model", "gemini-2.5-flash"),
            content_pass_threshold=int(config.get("content_pass_threshold", 80)),
        )
    if provider == "gemini_audio":
        return GeminiAudioEvaluator(
            model=config.get("model", "gemini-3.8-flash"),
            content_pass_threshold=int(config.get("content_pass_threshold", 80)),
            request_timeout_seconds=float(config.get("request_timeout_seconds", 7.0)),
            request_attempts=int(config.get("request_attempts", 1)),
            fallback_models=list(config.get("fallback_models", ["gemini-flash-latest"])),
        )
    raise ValueError(
        f"Unsupported evaluator.provider: {provider}. "
        "Hãy thêm adapter AI/LLM tại e2e_evaluator.py và yêu cầu trả JSON có cấu trúc."
    )

