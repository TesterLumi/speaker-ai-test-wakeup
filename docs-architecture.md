# Kien Truc Test Loa Tro Ly Ao End To End

## Muc tieu

Muc tieu cua project la thay the manual QA bang pipeline tu dong:

```text
Audio corpus -> SDK loa -> log ket qua -> rule scorer -> AI judge -> report
```

AI khong phat lenh text truc tiep vao loa trong duong mac dinh. AI chi nen lam:

- tao/chon kich ban test tu kho audio co san
- sinh tieu chi cham cho tung scenario
- cham phan hoi ve UX, do tu nhien va dung ngu canh

Audio dau vao van den tu kho audio that de giu tinh tu nhien cua giong noi, vung mien, toc do noi, nhieu nen va khoang cach.

## Vi sao khong de AI tu hoi bang text

Neu AI gui text truc tiep vao SDK, he thong chi test duoc:

- NLU
- tool call
- business logic
- response generation

Nhung se bo qua:

- microphone
- wake word
- ASR
- far-field
- noise
- accent
- barge-in

Vi vay phase dau co the text-in de smoke test nhanh, nhung luong chinh nen la audio-in hoac speaker-in-room.

## Thanh phan

### Audio manifest

`data/audio_manifest.jsonl` la source of truth cho moi audio:

- audio_id
- duong dan file
- transcript
- accent/gender/noise/distance
- expected intent
- expected slots
- expected tool call
- expected response style

### Test plan

`data/test_plan_smoke.json` chon danh sach audio can chay. Sau nay AI planner co the tao file nay tu manifest.

### SDK adapter

`speaker_e2e_ai_test/sdk_adapter.py` co 2 mode:

- `mock`: demo offline
- `http`: ket noi SDK loa that

Neu SDK cua loa la local Python/Java/Kotlin bridge, co the them adapter moi ma khong doi scorer/judge.

### Rule scorer

`speaker_e2e_ai_test/rule_scorer.py` cham deterministic:

- SDK status
- intent match
- slot match
- tool name match
- tool args match
- response non-empty
- latency threshold

Day la lop chinh de quyet dinh pass/fail ky thuat.

### AI judge

`speaker_e2e_ai_test/ai_judge.py` cham UX:

- naturalness
- conciseness
- response correctness
- context quality

Provider hien co:

- mock
- OpenAI
- Gemini

AI judge khong duoc override ket qua rule-based ve tool/latency.

## Phase trien khai de xuat

### Phase 1: SDK mock va text/audio-in

- Tao 100-300 case tu manual QA hien tai.
- Moi case co expected intent/tool/result.
- Chay hang ngay cho regression.

### Phase 2: Noi SDK loa that

- DEV expose endpoint test.
- Endpoint tra ve ASR, intent, tool_call, response, latency, device state.
- Report tu dong thay file ghi tay.

### Phase 3: Kho audio that

- Thu am gioi tinh/vung mien/toc do noi.
- Gan metadata cho audio.
- Test ASR + NLU + tool.

### Phase 4: Speaker in the room

- Test runner phat audio qua loa test.
- DUT nghe bang microphone that.
- Them noise, distance, barge-in.
- Dung cho release gate.

## Yeu cau voi DEV SDK

SDK nen co endpoint test nhan:

```json
{
  "trial_id": "smoke-001-0001",
  "audio_path": "data/audio/A001.wav",
  "metadata": {}
}
```

Va tra:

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

