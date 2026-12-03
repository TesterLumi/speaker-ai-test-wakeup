# Speaker E2E AI Test

Project mau de auto test loa tro ly ao theo huong:

1. Dung kho audio co metadata thay vi de AI tu phat lenh text.
2. Test runner phat/gui audio vao SDK cua loa.
3. Rule-based scorer cham cac diem deterministic: intent, tool call, task completion, latency.
4. AI judge cham cac diem mem: do tu nhien, ngan gon, dung ngu canh, UX.
5. Xuat report JSON/CSV de thay the manual QA.

Mac dinh project chay bang mock SDK va mock AI judge, nen co the demo ngay.

## Cau truc

```text
speaker-e2e-ai-test/
  configs/
    config.example.yaml
  data/
    audio/
    audio_manifest.jsonl
    test_plan_smoke.json
    reports/
    logs/
  speaker_e2e_ai_test/
    ai_judge.py
    config.py
    models.py
    report.py
    rule_scorer.py
    runner.py
    sdk_adapter.py
  tests/
    test_rule_scorer.py
```

## Chay demo offline

```bash
cd speaker-e2e-ai-test
python -m speaker_e2e_ai_test.runner --config configs/config.example.json --plan data/test_plan_smoke.json
```

Ket qua se nam trong:

```text
data/reports/
data/logs/
```

## Chay demo phuong an 1 audio-in/audio-out

Demo nay mo phong luong:

```text
input audio
  -> gui/phat den loa tro ly ao
  -> loa tra ve response audio
  -> AI audio judge lang nghe response audio
  -> report diem so
```

Mac dinh chay bang mock, runner se tu tao WAV mau neu file audio chua ton tai.

```bash
cd speaker-e2e-ai-test
python -m speaker_e2e_ai_test.demo_audio_runner --config configs/config.phase1-audio-demo.json --plan data/test_plan_smoke.json
```

Ket qua:

```text
data/audio/
data/response_audio/
data/logs/
data/reports/
```

Khi noi voi SDK/loa that, doi:

```json
{
  "audio_io": {
    "provider": "http",
    "endpoint": "http://<speaker-test-tool>/run-audio-case",
    "timeout_seconds": 60
  }
}
```

Endpoint that nen nhan:

```json
{
  "trial_id": "smoke-001-audio-0001",
  "audio_id": "A001",
  "audio_path": "data/audio/A001_turn_on_living_room_light.wav",
  "metadata": {
    "transcript": "bat den phong khach",
    "scenario": "smart_home_light",
    "expected_intent": "group_control",
    "expected_tool": {}
  }
}
```

Endpoint that nen tra:

```json
{
  "response_audio_path": "data/response_audio/smoke-001-audio-0001.wav",
  "response_transcript_hint": "Da thuc hien.",
  "sdk_metadata": {
    "status": "success",
    "tool_call": {}
  },
  "latency_ms": {
    "playback": 600,
    "speaker_processing": 900,
    "response_recording": 700,
    "end_to_end": 2200
  }
}
```

Neu SDK tra audio base64, co the dung field `response_audio_base64` thay cho `response_audio_path`.

## Chay tool E2E day du theo manifest

Runner nay phu hop voi yeu cau kiem thu tu kho audio co san:

- chay tuan tu tung test case
- phat/gui audio den loa
- ghi nhan response audio/text
- cham device control/scene bang trang thai thuc te
- cham cau hoi noi dung bang rubric 100 diem
- ghi log tung case ngay sau khi chay
- tao report CSV/JSON va summary theo tung run

Chay mock:

```bash
cd speaker-e2e-ai-test
python -m speaker_e2e_ai_test.e2e_runner --config configs/config.e2e-tool-demo.json
```

Chay mot nhom case:

```bash
python -m speaker_e2e_ai_test.e2e_runner --config configs/config.e2e-tool-demo.json --only-type content_question
```

Chay mot case:

```bash
python -m speaker_e2e_ai_test.e2e_runner --config configs/config.e2e-tool-demo.json --only-case TC_CONTENT_WEATHER_001
```

Ket qua moi lan chay nam trong:

```text
data/runs/<run-id>/
  case_logs/
  response_audio/
  report.csv
  report.json
  summary.json
  run_config.json
```

### Manifest

File manifest mau:

```text
data/e2e_manifest.sample.json
```

Moi case gom:

```json
{
  "test_case_id": "TC_CONTROL_LIGHT_001",
  "audio_file": "data/audio/A001_turn_on_living_room_light.wav",
  "utterance_text": "bat den phong khach",
  "test_type": "device_control",
  "expected_result": "Den phong khach duoc bat.",
  "expected_device_state": {
    "living_room_light": {
      "power": 1
    }
  },
  "required_answer_points": [],
  "notes": "",
  "inferred_fields": []
}
```

`test_type` ho tro:

- `device_control`
- `scene_activation`
- `home_info_question`
- `content_question`

Tool validate duplicate `test_case_id`, duplicate `audio_file`, missing utterance, va khong tu doan mapping neu manifest sai.

### Ket noi loa that

Mac dinh voi huong local playback, tool khong gui audio den loa qua IP nua. Tool se phat audio ra loa mac dinh cua may tinh dang chay:

```json
{
  "speaker": {
    "protocol": "local_playback",
    "timeout_seconds": 30,
    "playback_command": "",
    "response_audio": {
      "mode": "existing_file",
      "template": "data/manual_response_audio/{test_case_id}_response.wav"
    }
  }
}
```

Y nghia:

- `protocol=local_playback`: phat audio bang loa cua may tinh.
- `playback_command=""`: de trong thi Windows se dung `winsound` de phat file `.wav`.
- `response_audio.mode=existing_file`: tool se lay file audio phan hoi da duoc thu san theo template.
- `response_audio.template`: duong dan file phan hoi cho tung case, co bien `{test_case_id}`.

Neu audio input la `.mp3` hoac muon dung player khac, cau hinh `playback_command`, vi du:

```json
{
  "playback_command": "ffplay -nodisp -autoexit \"{audio_path}\""
}
```

De tool tu thu phan hoi cua loa tro ly ao qua microphone, dung:

```json
{
  "response_audio": {
    "mode": "microphone",
    "microphone": {
      "device": null,
      "sample_rate": 16000,
      "channels": 1,
      "speech_threshold": 500,
      "start_timeout_seconds": 8,
      "max_record_seconds": 20,
      "silence_stop_seconds": 2
    }
  }
}
```

`device=null` dung microphone mac dinh cua Windows. De xem danh sach va chon dung microphone:

```bash
python -c "import sounddevice as sd; print(sd.query_devices())"
```

Gan `device` bang index hoac ten thiet bi tu danh sach. Tool bat dau thu sau khi phat xong cau lenh, doi toi da `start_timeout_seconds` de nghe thay tieng noi, va dung khi im lang du `silence_stop_seconds`. File thu duoc luu tai `data/runs/<run-id>/response_audio/`.

Ket qua mong muon khong can la file audio. Nhap text trong manifest bang `expected_result`; voi cau hoi noi dung, them cac y bat buoc vao `required_answer_points`. Gemini se nghe audio tra loi thuc te va so sanh voi cac gia tri text nay.

Config mau:

```text
configs/config.e2e-local-playback-gemini-audio.example.json
```

Trong config nay, phan gui audio qua IP duoc de trong block `disabled_http_speaker_example` chi de tham khao, khong duoc dung khi `protocol=local_playback`.

### Ket noi qua IP neu sau nay can

Sua `configs/config.e2e-tool-demo.json`:

```json
{
  "speaker": {
    "ip": "192.168.1.50",
    "protocol": "http",
    "endpoint": "http://192.168.1.50:8080/run-audio-case",
    "timeout_seconds": 15
  }
}
```

Endpoint that nen nhan payload:

```json
{
  "test_case_id": "TC_CONTROL_LIGHT_001",
  "audio_path": "C:/.../data/audio/A001.wav",
  "utterance_text": "bat den phong khach",
  "test_type": "device_control",
  "expected_result": "Den phong khach duoc bat.",
  "expected_device_state": {},
  "required_answer_points": []
}
```

Endpoint that nen tra ve:

```json
{
  "response_started_at": "2026-10-12T10:30:00.123",
  "latency_ms": 1450,
  "response_audio_path": "C:/.../response.wav",
  "response_text": "Da bat.",
  "actual_result": "Backend confirmed device state.",
  "actual_device_state": {
    "living_room_light": {
      "power": 1
    }
  }
}
```

Neu chi co audio tra ve, endpoint co the tra `response_audio_base64`; phan STT/Gemini Audio Understanding nen duoc them vao adapter hoac pipeline truoc khi cham noi dung.

### Cau hinh evaluator

Mac dinh:

```json
{
  "evaluator": {
    "provider": "mock",
    "content_pass_threshold": 80
  }
}
```

Neu chua co AI evaluator:

```json
{
  "evaluator": {
    "provider": "none"
  }
}
```

Khi do tool van luu response va danh dau `NEEDS_REVIEW`.

Co the dung Gemini cho cau hoi noi dung dang text:

```json
{
  "evaluator": {
    "provider": "gemini",
    "model": "gemini-2.5-flash",
    "content_pass_threshold": 80
  }
}
```

Can cai `google-genai` va set:

```bash
GEMINI_API_KEY=...
```

### Gemini Audio Understanding

Neu muon Gemini nghe truc tiep audio phan hoi cua loa, dung config mau:

```text
configs/config.e2e-gemini-audio.example.json
```

Trong config:

```json
{
  "evaluator": {
    "provider": "gemini_audio",
    "model": "gemini-3.8-flash",
    "content_pass_threshold": 80
  }
}
```

Can set bien moi truong, khong ghi API key vao code:

```bash
GEMINI_API_KEY=...
```

`gemini_audio` se gui cho Gemini:

- audio phan hoi thuc te cua loa
- cau lenh text goc
- loai test
- home context
- expected result / expected device state / required answer points
- rubric cham diem

Gemini bat buoc tra JSON gom:

- `transcript`
- `test_type`
- `is_correct`
- `score_percent`
- `criteria_scores`
- `reason`
- `missing_points`
- `incorrect_or_unsupported_claims`
- `confidence`

Luu y: voi lenh dieu khien thiet bi/canh, neu khong co telemetry/trang thai thuc te thi tool se tra `INCONCLUSIVE`, khong PASS chi dua tren cau xac nhan cua loa.

### Tao manifest tu file mapping

Neu da co thu muc audio va file mapping CSV, co the tao manifest khoi tao:

```bash
python -m speaker_e2e_ai_test.manifest_builder \
  --mapping data/audio_text_mapping.sample.csv \
  --out data/e2e_manifest.generated.sample.json
```

Mapping CSV toi thieu can co:

```csv
audio_file,utterance_text,test_type
data/audio/A001.wav,bật đèn phòng khách,device_control
```

Manifest sinh ra se danh dau cac field suy luan trong `inferred_fields` de nguoi dung kiem tra va bo sung. Tool khong tu tao du lieu nha hoac expected state neu input khong co.

### Thong tin con can DEV cung cap de chay that

- Giao thuc phat audio den loa qua IP.
- Cach thu/lay audio phan hoi cua loa.
- Cach xac dinh thoi diem loa bat dau tra loi.
- API/SDK/telemetry de lay trang thai thiet bi/canh sau lenh.
- Neu response chi co audio: STT provider hoac Gemini Audio Understanding adapter.

## Noi voi SDK loa that

Sua `configs/config.example.json`:

```json
{
  "sdk": {
    "provider": "http",
    "endpoint": "http://<speaker-sdk-host>/test/audio",
    "timeout_seconds": 60
  }
}
```

SDK nen nhan payload:

```json
{
  "trial_id": "20261009-SMOKE-001",
  "audio_path": "data/audio/A001.wav",
  "metadata": {}
}
```

SDK nen tra ve:

```json
{
  "asr_text": "bat den phong khach",
  "intent": "group_control",
  "slots": {"room": "phong khach", "device_type": "light", "power": 1},
  "tool_call": {
    "name": "group_control",
    "arguments": {"target": "living_room_light", "features": {"power": 1}}
  },
  "assistant_response": "Da bat.",
  "device_state_before": {"power": 0},
  "device_state_after": {"power": 1},
  "latency_ms": {
    "asr": 350,
    "nlu": 120,
    "model": 680,
    "device_execution": 300,
    "end_to_end": 1450
  },
  "status": "success"
}
```

## Dung AI judge that

Mac dinh:

```json
{
  "ai_judge": {
    "provider": "mock"
  }
}
```

Co the doi thanh:

```json
{
  "ai_judge": {
    "provider": "openai",
    "model": "gpt-4.1-mini"
  }
}
```

hoac:

```json
{
  "ai_judge": {
    "provider": "gemini",
    "model": "gemini-2.5-flash"
  }
}
```

Can set bien moi truong:

```bash
OPENAI_API_KEY=...
GEMINI_API_KEY=...
```

Neu chua cai SDK thu vien AI, runner se bao loi ro rang.

## Cach mo rong

- Them audio vao `data/audio/`.
- Them metadata vao `data/audio_manifest.jsonl`.
- Them case vao `data/test_plan_smoke.json`.
- Doi SDK adapter trong `sdk_adapter.py` neu SDK loa khong phai HTTP.
- Doi rubric AI judge trong `ai_judge.py`.


## Test wakeup word theo folder, lặp lại và chạy tiếp

Chế độ wakeup dùng `configs/config.wakeup.json` cho loa phát, microphone và Gemini Audio.
API key được đọc từ `.env`; biến môi trường `GEMINI_API_KEY` được ưu tiên.

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner \
  --folder data/audio/wakeup \
  --repeat 3 --distance 0.5
```

Mỗi vòng chạy toàn bộ file audio trong folder theo thứ tự tên, không quét folder con.
Mỗi lượt chỉ phát wakeup, thu phản hồi rồi dùng Gemini kiểm tra câu:
**“Dạ em nghe rồi, anh chị cần em hỗ trợ điều gì ạ”**.
Nghe rõ đầy đủ câu này từ loa trợ lý là PASS; thiếu câu hoặc chỉ có tiếng tinh/lời khác là FAIL.
Khác biệt dấu câu, viết hoa, cách chép “rồi/rôi”, “e/em” không ảnh hưởng kết quả.
Lỗi thu/phát/API được ghi ERROR để có thể thử lại, không tính là loa FAIL.

Không phát câu hỏi thời tiết hoặc tạm biệt. Sau khi chấm và lưu kết quả,
chờ 3 giây trước lượt wakeup tiếp theo, kể cả khi chuyển vòng.
Thời gian thực tế giữa hai lần phát còn bao gồm thu âm, gọi API và chuẩn bị thiết bị.
Không chờ sau lượt cuối. `--chime-timeout` (mặc định 8 giây) là cửa sổ thu phản hồi
sau khi phát xong wakeup; bản thu có thể dừng sớm sau 1,2 giây im lặng,
nhưng không trước 4 giây. Các tham số weather/goodbye cũ không dùng cho lượt mới.

Thêm `--environment "Phòng kín, yên tĩnh"` để lưu môi trường vào báo cáo.
File gốc được giữ nguyên; runner chuẩn bị PCM 48 kHz với 0,7 giây đệm đầu
bằng `ffmpeg` và phát qua thiết bị `speaker.output_device_name`.

Dừng bằng Ctrl+C và tiếp tục bằng:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --resume data/runs/TEN_PHIEN
```

Resume giữ danh sách file, số vòng, khoảng cách và kết quả đã lưu.
Các lượt còn lại và lượt ERROR chạy theo luồng chỉ wakeup mới; kết quả cũ giữ nguyên tiêu chí
và `evaluation_version` đã ghi. Mỗi lần thử lại lưu `attempt_history`.
Nếu tiến trình bị kill, chỉ xóa `.lock` khi chắc chắn tiến trình cũ đã dừng.

Kết quả gồm `state.json`, `report.csv`, `summary.json`, `report.html` và
`response_audio/` chứa bản thu cùng JSON đánh giá. Báo cáo tách PASS/FAIL/ERROR.

Dùng `--resume data/runs/TEN_PHIEN --rejudge` để chấm lại bản thu, không phát audio.
Phiên chỉ wakeup dùng tiêu chí câu phản hồi mới; phiên thời tiết cũ vẫn dùng tiêu chí
đánh giá cũ đã lưu. Lịch sử chấm lại được lưu trong `evaluation_history`.
