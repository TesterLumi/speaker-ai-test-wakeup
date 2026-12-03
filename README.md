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

Chế độ wakeup dùng cấu hình `configs/config.wakeup.json` cho loa phát, microphone và
Gemini Audio. API key được đọc từ `.env` tại thư mục dự án; biến môi trường
`GEMINI_API_KEY` có ưu tiên cao hơn. File `.env` không được đưa vào Git hoặc báo cáo.
Trên macOS dùng `afplay` và SwitchAudioSource như flow cũ.

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner \
  --folder data/audio/wakeup \
  --goodbye-audio data/audio/byebye/byebye.mp3 \
  --repeat 3 \
  --distance 0.5
```

Mỗi vòng chạy toàn bộ file trong folder theo thứ tự tên, không quét folder con.
Với 10 file và 3 vòng, tổng cộng có 30 lượt test. Khoảng cách được nhập bằng mét
và lưu vào từng dòng kết quả.

Luồng mỗi lượt mới (dùng `voice_test.mp3`):

1. Phát toàn bộ audio wakeup và bắt đầu chờ âm xác nhận.
2. Đối chiếu âm thu từ mic với `data/audio/voice_test.mp3`, tối đa `--chime-timeout` (mặc định 8 giây).
3. Khớp mẫu thì PASS và mới phát weather; không khớp thì FAIL, bỏ qua weather.
4. Phát byebye kết thúc lượt. Không dùng câu trả lời thời tiết/byebye để đổi kết quả wakeup.
5. Lưu PASS/FAIL, nghỉ 15 giây rồi chạy file tiếp theo; lượt cuối không nghỉ.

PASS chỉ cần có âm thanh phản hồi của loa trợ lý sau câu hỏi, gồm giọng nói, âm báo
hoặc âm thanh phản hồi khác; không chấm nội dung hoặc yêu cầu trả lời đúng thời tiết.
Không xác nhận được phản hồi thì FAIL; lỗi thu/phát/API thì ERROR.
Giọng audio lệnh, tiếng người xung quanh và tiếng ồn không tính là phản hồi.
Chỉ phần thu sau khi câu hỏi phát xong được gửi chấm; âm báo trước câu hỏi và audio
byebye không tham gia kết luận. `assistant_response_seconds` tính từ đầu phần phản hồi
đã cắt câu hỏi. `weather_status=NOT_EVALUATED` vì không kiểm tra nội dung.
Báo cáo cũ giữ nguyên cho đến khi dùng `--rejudge` để chấm lại bản thu theo tiêu chí mới.

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --folder data/audio/wakeup --weather-audio data/audio/weather.mp3 --goodbye-audio data/audio/byebye/byebye.mp3 --repeat 3 --distance 0.5
```

Để tránh mất đầu những file wakeup rất ngắn khi loa mở đường âm thanh, phiên mới
chuẩn bị bản PCM 48 kHz có 0,7 giây im lặng đầu file. File gốc và âm lượng tín hiệu
giữ nguyên. Cần `ffmpeg`; bản phát thực tế nằm trong `prepared_audio/` của phiên.
Metadata từng lần thu ghi file gốc, file được phát và thời điểm kết thúc playback.

Dừng bằng **Ctrl+C**, chạy tiếp với đường dẫn `Kết quả:` đã in trên terminal:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner \
  --resume data/runs/wakeup-YYYYMMDD-HHMMSS-xxxxxx
```

Chạy tiếp giữ nguyên cấu hình, danh sách file, số vòng, khoảng cách, audio thời tiết và audio tạm biệt.
Giữ các file nguồn ở vị trí cũ. Các lượt đã ghi không bị lặp lại; lượt đang thu/chấm
khi dừng sẽ chạy lại từ wakeup. Khi resume, các lượt lỗi hạ tầng (API/hết hạn mức/timeout)
sẽ được thử lại; các lượt FAIL do phản hồi loa vẫn được giữ nguyên. Mỗi lần thử lại
dùng file thu riêng và giữ bản ghi cũ trong `attempt_history` của `state.json`.
`total_attempts` trong summary bao gồm những lần thử lại này. Với phiên cũ trước khi có audio kết thúc turn,
resume vẫn dùng luồng cũ đã lưu; hãy tạo phiên mới để dùng luồng hỏi thời tiết.
Nếu tiến trình bị kill cưỡng bức, chỉ xóa `.lock` khi chắc chắn tiến trình cũ đã dừng.

Kết quả nằm trong thư mục riêng dưới `data/runs` (đổi bằng `--output`):

- `state.json`: tiến độ lưu nguyên tử sau từng lượt.
- `report.csv`: STT, tên file, vòng lặp, khoảng cách, PASS/FAIL, thời điểm phản hồi và lý do.
- `summary.json`: số lượt thực tế/kế hoạch, số lượng và tỷ lệ PASS/FAIL, trạng thái hoàn tất.
- `report.html`: biểu đồ tỷ lệ PASS/FAIL và bảng chi tiết, mở bằng trình duyệt.
- `response_audio/`: bản thu wakeup, thời tiết, tạm biệt riêng biệt; bản ghép đánh giá và JSON của Gemini.

Có thể chấm lại các bản thu cũ theo cách cắt bỏ câu lệnh, không phát lại audio:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --resume data/runs/TEN_PHIEN --rejudge
```

Lịch sử đánh giá được giữ trong `evaluation_history`. Các lượt đã dùng cùng phiên bản
đánh giá không bị gửi lại khi tiếp tục lần chấm bị gián đoạn. `--rejudge` sử dụng
tiêu chí mới: âm thanh phản hồi của trợ lý sau câu hỏi quyết định PASS, đồng thời giữ lịch sử kết quả cũ.

Báo cáo cập nhật sau mỗi lượt và khi Ctrl+C. Tỷ lệ tính trên các lượt đã hoàn tất,
tách riêng ERROR cho lỗi thu/phát/API; ERROR không được coi là loa nhận wakeup FAIL.
Biểu đồ thể hiện PASS/FAIL/ERROR trên tổng lượt đã chạy; summary cũng ghi tỷ lệ
PASS trên các lượt đã chấm thành công. Khi còn ERROR, phiên chưa hoàn tất đánh giá.

Phát audio đầy đủ: wakeup runner hiện dùng `sounddevice.RawOutputStream` chọn trực tiếp
loa theo `speaker.output_device_name`, giữ cùng luồng mở với 1,5 giây im lặng chuẩn bị,
rồi gửi toàn bộ WAV PCM và chờ hàng đợi phát hết trước khi chuyển sang bước nghe phản hồi.
Log `[PLAY DONE]` ghi số mẫu đã gửi; underflow được ghi ERROR, không phải FAIL wakeup.
Đây là kiểm tra số mẫu gửi ra thiết bị, không thay thế việc nghe/đo âm thanh thực tế.

Chuyển sang câu hỏi thời tiết nhanh: không chờ âm báo sau wakeup;
file weather được chuyển PCM sẵn trước khi phát wakeup. Riêng weather dùng
0,05 giây đệm đầu và 0,05 giây chuẩn bị output, tái sử dụng ngưỡng microphone
đã đo ở wakeup. Không chờ hiệu chỉnh mic hoặc gọi AI trước câu hỏi.
Wakeup vẫn giữ thời gian chuẩn bị đầy đủ để tránh mất đầu câu OK Lumi.
Các con số này là thời gian chờ cấu hình; thời gian thực tế còn phụ thuộc thiết bị.

Khắc phục output underflow: player nạp toàn bộ PCM và đoạn đệm vào RAM trước
khi mở output, dùng một lần blocking write với `latency='high'`, `blocksize=0`.
Không đọc file hoặc xử lý Python giữa các đoạn 50 ms trong khi phát.
Thời gian đệm riêng của weather vẫn giữ 0,05 giây; độ trễ phần cứng do thiết bị
quyết định. Nếu PortAudio vẫn báo underflow, lượt được ghi ERROR và giữ tiến độ,
không tự phát lại weather giữa phiên vì có thể làm sai thứ tự hội thoại.

Giữa hai lượt test, chương trình nghỉ 15 giây sau khi lưu kết quả
lượt hiện tại rồi mới phát wakeup tiếp theo. Áp dụng cả khi chuyển vòng và thử lại ERROR.
Không nghỉ sau lượt cuối hoặc khi dừng do lỗi audio. Mốc nghỉ được lưu trong tiến độ;
nếu Ctrl+C khi đang nghỉ, resume chỉ đợi phần thời gian còn lại. Chỉ chấm lại bản thu
bằng `--rejudge` không cần khoảng nghỉ này.

Chấm bản thu offline (không Gemini, không cần API key cho luồng wakeup hiện tại):

```bash
python3 -m speaker_e2e_ai_test.local_audio_check duong/dan/ban_thu.wav --threshold 500 --min-active-seconds 0.2
```

Runner cắt bỏ audio câu hỏi, tự phân tích phần phản hồi, ghi PASS nếu có ít nhất
0,2 giây liên tục vượt RMS 500 (PCM 16-bit), còn lại FAIL. Có thể chỉnh
`local_audio_check.threshold` và `local_audio_check.min_active_seconds` trong config.
Đây là phát hiện tín hiệu âm thanh, không nhận dạng lời nói hoặc phân biệt nguồn âm;
tiếng ồn lớn cũng có thể được tính. Không chép lại nội dung lời loa. Kết quả đo được
lưu kèm bản thu để đối chiếu. Khi resume phiên cũ không có ngưỡng cấu hình, dùng
ngưỡng tối thiểu 500 hoặc ngưỡng mic đã đo nếu cao hơn.

Báo cáo có bảng **Số lần FAIL theo file wakeup**, gồm tổng lượt, PASS, FAIL và ERROR
của từng audio, sắp xếp file nhiều FAIL trước. Xuất riêng `audio_summary.csv` và
`summary.json.by_audio`. ERROR không cộng vào FAIL; lần thử lại đã được thay thế
chỉ tính theo kết quả hiện tại, không đếm trùng lịch sử.

Chuyển wakeup → weather nhanh hơn: chế độ PCM ghép đủ hai file thành một chuỗi
phát liên tục trên cùng output stream. Giữa hai câu không đóng/mở mic, không khởi
động lại tiến trình phát, không ghi báo cáo hoặc chuyển định dạng; chỉ có 0,05 giây
đệm ở đầu weather. Đệm chuẩn bị loa vẫn đặt trước wakeup để giữ đầy đủ câu gọi.
Log `[SEQUENCE]` cho biết tên hai audio. Phần bản thu dùng chấm vẫn chỉ bắt đầu
sau khi weather phát xong, không tính âm thanh câu lệnh.

Tiêu chí hiện tại: **CHỈ kiểm tra bản thu sau câu hỏi thời tiết**. Có âm thanh
vượt ngưỡng/thời lượng → PASS, không có → FAIL. Không kiểm tra nội dung: nếu
trợ lý nói “tạm biệt” ngay trong phần phản hồi câu hỏi thì đó cũng là âm thanh và
được tính PASS. Script offline không cần nhận dạng riêng từ này.

Audio byebye và mọi bản thu sau khi phát byebye chỉ dùng dọn phiên/lưu đối chiếu;
không mở, phân tích hay đưa vào PASS/FAIL. Log chỉ in `[LOCAL] PASS/FAIL: chỉ bản thu
sau câu hỏi...`, không còn mục `sau byebye=...`. Không dùng Gemini hoặc ASR.
Bản thu câu hỏi được cắt bỏ phần lệnh máy phát trước khi kiểm tra. Phiên bản chấm
là `local_question_only_v4`; dùng `--rejudge` để chấm lại dữ liệu cũ, giữ lịch sử.
Khoảng nghỉ giữa hai lượt vẫn 15 giây.


### Chạy hai bộ: wakeup rồi tiếng ồn

Tạo thư mục chứa các file **không có wakeup word**, rồi truyền đường dẫn bằng
`--noise-folder`. Ví dụ trên terminal VS Code macOS:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --folder data/audio/wakeup --noise-folder data/audio/noise --repeat 3 --distance 0.5 --environment "Phòng yên tĩnh" --noise-timeout 8
```

`data/audio/noise` là đường dẫn ví dụ; thay bằng thư mục tiếng ồn thực tế.
Không truyền `--noise-folder` thì chỉ chạy bài wakeup như trước.
`--repeat 3` áp dụng cho cả hai bộ: chạy đủ ba vòng wakeup rồi mới chạy ba vòng
noise. Sau mỗi lượt đã lưu kết quả, nghỉ **15 giây** trước lượt tiếp theo;
không nghỉ sau lượt cuối. Dừng bằng Ctrl+C, tiếp tục bằng:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --resume data/runs/TEN_RUN
```

Resume sử dụng danh sách hai bộ đã lưu. Phiên cũ chỉ có wakeup vẫn giữ kế hoạch
cũ; muốn chạy hai bộ hãy tạo phiên mới với `--noise-folder`.

- **wakeup:** phát wakeup → hỏi thời tiết ngay → thu phản hồi; có âm thanh sau
  câu hỏi là PASS, không có là FAIL → phát byebye.
- **noise:** chỉ phát file tiếng ồn → nghe thêm `--noise-timeout` giây (mặc định 8);
  không có âm thanh là PASS, có âm thanh là FAIL nghi kích hoạt nhầm → phát byebye.
- Bản thu sau byebye không tham gia chấm kết quả của cả hai bộ.

Report HTML và summary JSON có thống kê riêng cho `wakeup`/`noise`. CSV có
`test_type`, `wakeup_response_latency_ms`, `latency_method`, `monitored_seconds`.
Độ trễ wakeup được **ước lượng** từ cuối audio wakeup tới đầu đoạn âm thanh
liên tục đạt ngưỡng sau câu hỏi, có bao gồm thời lượng câu hỏi thời tiết; để
trống nếu không có phản hồi hoặc thiếu thông tin thời gian. Đây không phải
độ trễ model. Nếu loa phản hồi sớm khi đang phát câu hỏi thì cách đo này không
bắt được mốc phản hồi đầu tiên đó. Các bản ghi cũ thiếu mốc thời gian sẽ không
được tự gán độ trễ.

Giới hạn: detector hiện tại chỉ xét năng lượng âm thanh, không phân biệt loa
trợ lý và tiếng nói/tiếng động khác. Bài noise **chỉ đánh giá sau khi file kết
thúc** để tránh đếm chính tiếng ồn máy tính phát là phản hồi. Vì vậy kết quả
không phải tỷ lệ false activations/hour trong lúc đang phát noise. Để đo chỉ
số đó hoặc đo đúng độ trễ model cần log sự kiện wakeword/timestamp từ thiết bị
hoặc cloud. Nên chia file noise dài thành các đoạn ngắn phù hợp bộ nhớ máy;
player hiện nạp toàn bộ PCM trước khi phát.


### Tiêu chí mới nhất: chờ âm xác nhận voice_test trước câu hỏi

Phần này áp dụng cho phiên mới và thay thế cách chấm sau câu hỏi đã mô tả ở các
phiên bản trước. `voice_test.mp3` là file mẫu âm **loa trợ lý phát ra**, chỉ dùng
để đối chiếu; máy tính không phát file này. Máy chờ đến khi đã thu đủ mẫu khớp
rồi mới phát weather, không dùng thời gian ngủ cố định để đoán loa đã sẵn sàng.
Không khớp trong thời hạn thì FAIL và chỉ phát byebye để dọn lượt.

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --folder data/audio/wakeup --noise-folder data/audio/noise --repeat 3 --distance 0.5 --environment "Phòng yên tĩnh" --voice-reference data/audio/voice_test.mp3 --chime-timeout 8 --voice-match-threshold 0.65
```

Report HTML/CSV/JSON thêm:

- `voice_test_detected`: có nhận âm mẫu xác nhận hay không.
- `voice_match_score`: điểm khớp; mặc định cần từ 0.65.
- `voice_reference`: đường dẫn mẫu đã sử dụng.
- `wakeup_response_latency_ms`: từ **cuối** audio wakeup đến đầu âm xác nhận.
- `wakeup_start_to_voice_ms`: từ **đầu** audio wakeup đến đầu âm xác nhận.
- `latency_method`: phương pháp đo, giúp phân biệt với các dòng của phiên cũ.

Phép đo dùng mẫu âm, không dùng Gemini và không đòi câu trả lời thời tiết đúng.
Ngưỡng 0.65 là giá trị ban đầu, chưa được hiệu chỉnh trên bản thu từ thiết bị thật.
Các mốc thời gian là ước lượng: việc quan sát tiến trình phát có sai số polling,
buffering và Bluetooth. Chỉ tìm mẫu trong đoạn sau khi phát wakeup kết thúc;
âm xác nhận chồng lên lúc đang phát wakeup có thể bị bỏ sót. Mốc đầu âm mẫu
được tính trên mẫu tham chiếu đã cắt phần im lặng ở đầu/cuối. Cần log timestamp
thiết bị để đo độ trễ model chính xác.

Các phiên cũ khi `--resume` giữ nguyên tiêu chí đã lưu, không bị trộn với tiêu chí
voice_test; tạo phiên mới để dùng luồng này. `--rejudge` cũ không áp dụng cho phiên
voice_test. Thời gian nghỉ vẫn 15 giây; bài tiếng ồn giữ cách chấm sau playback.


### Bổ sung: lời xác nhận linh hoạt (voice_confirmation_v2)

Nhận âm mẫu là một cách xác nhận. Nếu dạng âm khác mẫu, chương trình dùng
faster-whisper `small` chạy cục bộ để nhận các lời đáp như “dạ em nghe rồi”,
“có em”, “em đây”, “cần em hỗ trợ…”. Chỉ cần có lời xác nhận/hỏi hỗ trợ hợp lệ
trong cửa sổ sau wakeup là PASS. Lời “tạm biệt” xuất hiện sau đó không làm đổi
kết quả; chỉ nghe riêng “tạm biệt” chưa được coi là lời xác nhận wakeup.

Chương trình tiếp tục thu mic trong lúc nhận dạng nền. Sau khi xác nhận, mới phát
weather. Mặc định cửa sổ thu là 8 giây; phần nhận dạng đang xử lý có thể hoàn tất
sau mốc đó. Không gọi Gemini hay gửi bản thu lên cloud. Lần đầu cần tải model
Whisper nếu chưa có cache; cài dependencies bằng `python3 -m pip install -r requirements.txt`.

Các phiên có `voice_reference` dùng thêm nhận dạng lời xác nhận khi chạy tiếp.
Để chấm lại bản thu sẵn có, không phát audio và giữ lịch sử đánh giá:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --resume data/runs/TEN_RUN --rejudge
```

`confirmation_detector` cho biết kết quả dùng đối chiếu phổ âm hay nhận dạng lời
nói; `transcript` lưu lời nhận dạng cục bộ. ASR vẫn có thể nghe sai; trường hợp
khó cần nghe lại bản thu. Độ trễ onset là ước lượng từ âm thu, không phải log
thời gian của thiết bị. Dữ liệu cũ không có voice_reference vẫn dùng luồng cũ.


### Luồng hiện tại: chỉ wakeup, không hỏi thời tiết

Phiên dùng `voice_reference`: phát wakeup → chờ âm mẫu hoặc lời xác nhận của loa
→ chấm PASS/FAIL và độ trễ → phát byebye → nghỉ ngẫu nhiên **4–5 giây** rồi
chạy lượt kế tiếp. Không chuẩn bị, kiểm tra hay phát weather.mp3. Không nghỉ sau
lượt cuối. Logic này áp dụng cả khi chạy tiếp phiên voice_test bằng `--resume`;
các kết quả đã lưu được giữ nguyên. Bộ noise tiếp tục chạy sau bộ wakeup.

Lệnh chạy và chạy tiếp giữ nguyên. `--weather-audio`/`--weather-timeout` chỉ còn
phục vụ các phiên cũ không dùng voice_reference. Trường weather trong báo cáo
cũ được giữ để tra cứu; các lượt wakeup mới không có bản thu weather.

### Tự kết nối lại loa Bluetooth Lumi (macOS)

Runner kiểm tra trước mỗi lần phát wakeup/byebye/noise. Nếu mất kết nối tới
`Lumi Assistant Speaker - CC:EA`, thử kết nối lại tối đa 3 lần, chờ thiết bị xuất
hiện trong CoreAudio, chọn lại đúng output rồi mới phát. PortAudio được khởi tạo
lại sau recovery để tránh dùng device index cũ. Loa phải được pair với máy từ trước.
Nếu vẫn thất bại, runner lưu ERROR và dừng; sau khi xử lý thiết bị dùng `--resume`.
Chưa có cơ chế phát tiếp từ giữa một file bị ngắt khi đang phát.

Đã cài blueutil trên máy hiện tại. Máy khác cần:

```bash
brew install blueutil switchaudio-osx
```

Kiểm tra/kết nối lại một lần, không phát audio:

```bash
python3 -m speaker_e2e_ai_test.bluetooth_reconnect
```

Theo dõi liên tục khi không chạy runner (Ctrl+C để dừng):

```bash
python3 -m speaker_e2e_ai_test.bluetooth_reconnect --watch --interval 5
```

Khi chạy test dùng lệnh runner như cũ, không cần chạy watcher song song. Script
không unpair hoặc chủ động disconnect loa, không tắt/bật lại toàn bộ Bluetooth;
nếu Bluetooth đang tắt thì bật lên. Nếu macOS hỏi quyền Bluetooth, cho phép ứng
dụng terminal tương ứng trong System Settings → Privacy & Security → Bluetooth.
Công cụ: https://github.com/toy/blueutil


### Cập nhật thời gian nghỉ: 0 giây

Không còn khoảng nghỉ chủ động giữa các lượt test. Sau khi hoàn tất wakeup,
chấm kết quả, phát/thu byebye và lưu báo cáo, chương trình chuyển ngay sang
lượt tiếp theo. Áp dụng cả khi `--resume`; mốc nghỉ cũ được xóa khi chạy tiếp.
Thời gian cần thiết để thu phản hồi, xử lý nhận dạng và reconnect vẫn giữ nguyên.
Các lượt mới ghi `next_test_delay_seconds=0`; lịch sử lượt cũ giữ nguyên.


### Khắc phục timeout khi phát byebye

Với luồng voice confirmation, byebye chỉ phát audio, không mở mic. Kết quả wakeup
và độ trễ được lưu vào sidecar `.voice.json` trước bước kết thúc lượt. Player PCM
có giới hạn thời gian theo độ dài file; nếu timeout/lỗi, tiến trình con được dừng
và thử `afplay` sau khi xác minh lại đúng loa phát. Không phát lại wakeup chỉ vì
byebye lỗi. Nếu cả hai cách đều thất bại, giữ PASS/FAIL wakeup, lưu
`cleanup_status=ERROR`, `cleanup_pending=true` và dừng phiên. Khi `--resume`, xử
lý lại byebye của lượt đó trước khi chuyển sang lượt mới. `summary.json` có
`pending_cleanup_tests`; phiên chỉ hoàn tất khi đã xử lý hết cleanup.

Không có khoảng nghỉ chủ động giữa các lượt. Thời gian chờ phát/thu/xử lý lỗi
vẫn cần thiết. Afplay dự phòng dùng output hệ thống đã được chọn và xác minh;
không tự chuyển sang loa máy tính khi không kết nối được Lumi.

### Logic tiếng ồn hiện tại (noise_confirmation_v2)

Bài tiếng ồn đảo kết quả so với bài wakeup:

- Nhận âm mẫu voice_test **hoặc** lời xác nhận/hỏi hỗ trợ (“dạ em nghe rồi”,
  “có em”, “em đây”, “cần em hỗ trợ…”) trong bản thu → **FAIL**, kích hoạt nhầm.
  Nếu loa nói tạm biệt sau lời xác nhận, kết quả vẫn FAIL.
- Không nhận âm/lời xác nhận → **PASS** trong cửa sổ quan sát. Tiếng ồn lớn đơn
  thuần không tự động làm FAIL. Chỉ nghe “tạm biệt” riêng lẻ không chứng minh wakeup.
- Lỗi thiết bị/nhận dạng/dữ liệu → **ERROR**, không phải loa FAIL.

Thu toàn bộ lúc đang phát file noise và nghe thêm `--noise-timeout` giây (mặc
định 8). Chấm trước bước byebye, dùng cả âm mẫu và ASR cục bộ. File noise được
kiểm tra trước: nếu chính file đã chứa âm/lời xác nhận thì từ chối với ERROR vì
không thể phân biệt âm nguồn và âm loa trợ lý qua một mic. Kiểm tra nguồn được
cache theo đường dẫn và mtime trong phiên. ASR vẫn có thể nghe sai khi âm chồng
lấp; bộ noise phải là dữ liệu âm tính đã nghe/kiểm tra. Không suy ra độ chính xác
model hay số lần false activation/hour từ báo cáo proxy này.

Báo cáo riêng được cập nhật sau mỗi lượt và khi resume, ngay trong thư mục run:

- `noise_report.html`: biểu đồ, tỷ lệ PASS/FAIL, bảng chi tiết chỉ bài tiếng ồn.
- `noise_report.csv`: từng lượt, transcript, detector, khoảng cách, môi trường.
- `noise_summary.json`: tổng hợp riêng noise, ERROR tách biệt.
- `noise_audio_summary.csv`: số lần FAIL/PASS/ERROR theo từng file noise.

Báo cáo chung vẫn giữ cả hai bộ; báo cáo riêng không chứa lượt wakeup. Dòng lịch
sử `local_noise_after_playback_v1` vẫn giữ kết quả cũ, không được tự coi là đã
chấm bằng logic mới. Các lượt mới dùng `noise_confirmation_v2`. Không có thời
gian nghỉ chủ động giữa các lượt; byebye dùng đường phát output-only có fallback
như bài wakeup, và giữ kết quả nếu bước dọn lượt gặp lỗi.

### ASR wakeup giữ ngữ cảnh (voice_confirmation_v3)

ASR hiện đọc toàn bộ bản thu (gồm audio đầu vào) thay vì chỉ đoạn cắt sau playback.
Chỉ các câu xác nhận bắt đầu tại/sau mốc playback kết thúc mới được tính; lời trước
mốc không tạo PASS. Thời gian phản hồi được quy về mốc kết thúc playback như cũ.
Điều này xử lý các trường hợp đoạn cắt khiến ASR nghe sai lời xác nhận dù toàn bản
thu nghe đúng. Transcript có thể gồm cả câu wakeup đầu vào để giữ ngữ cảnh; chỉ
lời xác nhận sau mốc được dùng chấm. Các sai số ASR và mốc playback vẫn còn;
không tự nới ngưỡng khớp mẫu để ép PASS. `--rejudge` các phiên voice_reference
cũng dùng cách nhận dạng có ngữ cảnh này và giữ lịch sử đánh giá.

### Tiêu chí hiện tại: có âm thanh phản hồi, không chấm câu chữ (sound_response_v4)

Các phiên dùng luồng voice_reference hiện chuyển sang detector âm thanh tổng quát:

- Wakeup: âm thanh phản hồi sau playback → PASS; không có → FAIL.
- Noise: âm thanh phản hồi sau playback → FAIL; không có → PASS.

Không cần đúng câu, không đối chiếu voice_test và không gọi ASR/Gemini để chấm.
Tham số `--voice-reference` vẫn được nhận để tương thích lệnh cũ, nhưng file mẫu
không cần tồn tại. Mặc định ngưỡng RMS 500, tín hiệu liên tục ít nhất 0.2 giây,
tùy `config.local_audio_check`. Âm báo, lời nói bất kỳ, kể cả tạm biệt, đều tính
nếu xuất hiện trong cửa sổ trước lúc máy phát byebye. Byebye không tham gia chấm.
Wakeup có thể kết thúc thu sớm sau khi có tín hiệu và im lặng 0.4 giây; noise
vẫn theo dõi đủ cửa sổ. Không thêm khoảng nghỉ giữa lượt.

Để không tính chính audio đầu vào, chỉ chấm phần sau mốc kết thúc playback. Có
thể bỏ sót phản hồi chỉ xuất hiện trong khi file đầu vào đang phát. Tiếng động
bên ngoài cũng có thể vượt ngưỡng: detector năng lượng không xác định chắc chắn
âm thanh đến từ loa trợ lý. Cần log thiết bị hoặc kênh thu riêng để xác nhận nguồn
và kích hoạt nhầm trong lúc noise còn phát. Báo cáo ghi phương pháp, ngưỡng và
thời lượng; các phiên bản đánh giá trước vẫn giữ lịch sử, không tự đổi kết quả.
`--rejudge` luồng này chấm lại cả wakeup và noise bằng bản thu đã lưu, giữ lịch sử.
Báo cáo riêng tiếng ồn vẫn là `noise_report.html/csv` và `noise_summary.json`.


### Thời gian nghỉ hiện tại: 4 giây

Giữa hai lượt test nghỉ cố định 4 giây sau khi hoàn tất lượt trước. Áp dụng cho
cả wakeup/noise và `--resume`, không nghỉ sau lượt cuối hoặc khi dừng vì lỗi.
Mốc nghỉ được lưu để khi dừng/chạy tiếp chỉ chờ phần còn lại (tối đa 4 giây).
Các lệnh chạy không thay đổi.

### Loại tiếng đầu vào còn trễ trên Bluetooth (sound_response_v5)

Trước khi chấm phản hồi, đối chiếu dạng sóng file nguồn với bản thu mic để ước
lượng lúc audio nguồn thực sự kết thúc. Mốc chấm là mốc lớn hơn giữa kết thúc
software và kết thúc âm nguồn trong mic, cộng 80 ms để tránh đuôi âm ngắn.
Report thêm `acoustic_end_seconds`, `alignment_score`, `alignment_method`,
`grading_start_seconds`. Độ trễ phản hồi tính từ mốc kết thúc này, có tính lại
phần guard; vẫn là ước lượng qua âm thanh, không phải timestamp từ thiết bị.

Không dừng thu sớm khi vừa thấy tín hiệu sau khi tiến trình phát kết thúc: vẫn
thu đủ cửa sổ phản hồi để tránh coi đuôi wakeup là câu trả lời. Không xác định
chắc âm nguồn hoặc bản thu quá ngắn sau âm nguồn → ERROR, không ép PASS/FAIL.
Không đổi tiêu chí nội dung: mọi âm phản hồi đủ ngưỡng sau khi đã loại âm nguồn
vẫn được chấp nhận; không yêu cầu đúng câu. Tiếng động ngoài vẫn có thể gây nhầm.
Khoảng nghỉ giữa lượt vẫn 4 giây.

### Detector âm nhỏ và ngắt âm (sound_response_v6)

Giữ bước đối chiếu audio nguồn của v5. Ngưỡng detector phản hồi được điều chỉnh
theo percentile 20 của RMS 20 ms trong cửa sổ chấm: min(ngưỡng cấu hình,
max(150, nền*3+50)). Cho phép khoảng ngắt tối đa 100 ms giữa âm tiết; chỉ cộng
thời gian có tín hiệu đạt ngưỡng để đủ tối thiểu 0.2 giây. Report ghi ngưỡng thực
tế đã dùng. Tiếng nền đều và click ngắn không được tính là phản hồi.

Giới hạn vẫn tồn tại: file nguồn có nền kéo dài hoặc phản hồi chồng playback có
thể làm mốc loại nguồn lấn vào lời đáp. Độ trễ lúc đó chỉ phản ánh phần được phát
hiện trong cửa sổ chấm; không phải thời điểm đầu tiên loa thực sự trả lời. Không
thể bảo đảm phân biệt mọi nguồn âm bằng một mic; cần kiểm chứng bản thu và log
thiết bị nếu cần kết luận chính xác về model.

### Đối chiếu nguồn mix nhiễu qua Bluetooth

Nếu tương quan toàn file dưới 0.25, thử các đoạn nguồn 0.5 giây. Chỉ khôi phục
mốc phát khi ít nhất hai đoạn độc lập có điểm >=0.30 và offset chênh không quá
120 ms. Lấy offset muộn nhất trong nhóm để tránh đuôi nguồn lọt vào phần chấm.
Nếu không đủ bằng chứng, vẫn ERROR, không tự hạ ngưỡng hay ép PASS/FAIL.
Report ghi `microphone_source_segment_consensus_v2` khi dùng đường dự phòng.

### Chạy hết kế hoạch dù từng lượt gặp ERROR; chạy lại riêng lượt lỗi

Runner không dừng toàn phiên khi một lượt lỗi đối chiếu nguồn, thu/phát hoặc
chấm. Lỗi đối chiếu được ghi `error_kind=alignment`, tách khỏi lỗi thiết bị.
Luồng sound_response lưu ERROR và bản thu (nếu đã thu), vẫn thử byebye dọn lượt,
sau đó nghỉ 4 giây và chuyển lượt kế tiếp. Nếu byebye lỗi, giữ cleanup_pending
để xử lý lại khi resume; không đổi kết quả wakeup đã chấm. Các bước reconnect
vẫn chạy trước lần phát tiếp theo. Mỗi lần chạy chỉ thử mỗi lượt tối đa một lần,
không lặp vô hạn vì một file khó chấm.

Chạy tiếp phần còn lại (cũng thử lại các ERROR đã lưu):

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --resume data/runs/TEN_RUN
```

Chỉ chạy lại các ERROR, không phát lại PASS/FAIL và không bắt đầu lượt chưa chạy:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --resume data/runs/TEN_RUN --retry-errors
```

Nếu còn byebye_pending, resume thử xử lý từng mục trước khi chạy danh sách lượt.
Không thành công vẫn giữ trạng thái pending và tiếp tục mục khác. Lịch sử lần
thử trước được giữ trong attempt_history; báo cáo chỉ đếm kết quả hiện tại của
mỗi sequence để không trùng số lượt. ERROR không phải loa FAIL. Khi chạy hết
nhưng còn ERROR/cleanup_pending, báo cáo vẫn ghi chưa hoàn tất đánh giá.

Ctrl+C vẫn dừng theo yêu cầu. Lỗi thiết lập ban đầu hoặc không thể lưu tiến độ
(ví dụ đầy ổ đĩa) vẫn có thể dừng phiên vì không thể tiếp tục an toàn. Ngưỡng
đối chiếu âm nguồn không tự hạ để ép chấm khi thiếu bằng chứng.

### Nền phòng cao và giọng phản hồi nhỏ (sound_response_v7)

Công thức trước có thể đẩy ngưỡng lên 500 khi nền phòng đã ở RMS 170–200,
làm bỏ sót phản hồi RMS 300–450. Ngưỡng mới là
`max(nền*1.35, min(ngưỡng cấu hình, max(150, nền*1.6+30)))`, với nền là
percentile 20 của các frame RMS 20 ms trong cửa sổ chấm. Giữ thời lượng hoạt
động tối thiểu và dung sai ngắt âm 100 ms của v6. Ràng buộc nền*1.35 ngăn nền
đều, lớn hơn ngưỡng cấu hình bị tự coi là phản hồi. Report ghi ngưỡng thực tế.
Bước đối chiếu nguồn/guard vẫn giữ nguyên để tránh chấm đuôi input là phản hồi.

Đây vẫn là detector âm thanh, không nhận diện chắc nguồn phát. Tiếng nói hoặc
âm thanh bên ngoài có thể gây false positive. Khi phản hồi chồng nguồn, độ trễ
chỉ là mốc phát hiện trong cửa sổ sau nguồn; không đại diện đầu phản hồi thật.

### Dự phòng đối chiếu file có quạt/ù trầm

Nếu cả đối chiếu toàn file và đồng thuận từng đoạn trên dạng sóng gốc không đủ
bằng chứng, lọc cả nguồn và mic bằng dải phân tích chuyển tiếp 150–4500 Hz
(passband 300–3500 Hz), rồi kiểm tra đồng thuận từng đoạn lần nữa. Vẫn yêu cầu
ít nhất hai đoạn độc lập đạt >=0.30 và thống nhất offset trong 120 ms; không hạ
ngưỡng để ép chấm. Phương pháp ghi trong report là
`microphone_source_band_segment_consensus_v3`, kèm số đoạn, độ lệch offset và
dải lọc. Chỉ tín hiệu dùng xác định thời gian được lọc; audio phát, ngưỡng và
bản thu dùng chấm phản hồi không đổi. Nếu tất cả cách đều thất bại thì giữ ERROR
và tiếp tục lượt khác; có thể dùng --resume --retry-errors để phát lại lượt lỗi.

### Đoạn giọng ngắn xen nhiễu: đối chiếu 0.25 giây

Nếu các phương pháp 0.5 giây chưa đủ bằng chứng, thử đoạn không chồng nhau 0.25
giây trên dạng sóng gốc rồi dải giọng nói. Giữ ngưỡng tương quan >=0.30 nhưng
tăng số phiếu tối thiểu lên 3 đoạn độc lập, siết chênh offset tối đa 60 ms.
Report ghi `microphone_source_short_segment_consensus_v4` và
`alignment_window_seconds`. Nhóm offset mọi phương pháp được kiểm tra theo độ
rộng thực tế, không vượt quá tolerance. Không đổi âm thanh phát hoặc ngưỡng chấm
phản hồi. Nếu vẫn không xác định chắc, tiếp tục giữ ERROR và không suy ra loa FAIL.


### Thời gian nghỉ mới nhất: ngẫu nhiên 1–2 giây

Giữa các lượt wakeup/noise nghỉ ngẫu nhiên 1–2 giây. Áp dụng cả resume và retry
ERROR, không nghỉ sau lượt cuối. Giá trị thực tế được ghi trong
next_test_delay_seconds. Mốc nghỉ cũ dài hơn được giới hạn khi resume. Lệnh chạy
không thay đổi; thời gian cần để thu/chấm/phát byebye vẫn giữ nguyên.

### Đổi số vòng của phiên đã có

Dừng bằng Ctrl+C rồi dùng `--resume data/runs/TEN_RUN --repeat 10` (hoặc 15).
Không tạo run mới; số lượt kế hoạch và báo cáo được cập nhật, kết quả đã chạy giữ
nguyên. Chỉ chấp nhận khi kế hoạch mới giữ nguyên thứ tự toàn bộ lượt đã lưu.
Nếu đã chuyển sang noise hoặc vượt phạm vi vòng mới, tool từ chối thay đổi để
không gán nhầm kết quả. repeat_history lưu lịch sử thay đổi số vòng.

### Jabra USB vừa phát vừa thu (sound_response_v8)

Mic speakerphone có thể triệt audio do chính nó phát, khiến không thể đối chiếu
âm nguồn dù bản thu vẫn có phản hồi của loa trợ lý. Capture ghi tên output,
input và transport thực tế (system_profiler trên macOS).

Chỉ khi đồng thời thỏa cả bốn điều kiện: output Jabra, input cùng tên Jabra,
transport USB đã xác minh, backend complete_pcm đã kết thúc thành công, thì lỗi
AlignmentError được thay bằng mốc kết thúc PCM đã drain cộng guard 150 ms.
Không áp dụng cho Bluetooth, transport chưa rõ hoặc mic khác thiết bị. Nếu
đối chiếu nguồn thành công thì vẫn ưu tiên cách đó. Report ghi
`jabra_usb_pcm_drain_fallback_v1`, `alignment_warning`, `output_transport` và
`usb_pcm_drain_sound_onset_estimate`. Không ép PASS: vẫn phải có tín hiệu phản hồi
đạt ngưỡng/thời lượng; nếu không có thì FAIL với wakeup, PASS với noise.

Với bản thu lịch sử thiếu transport, không tự suy ra chỉ từ tên Jabra để chấm;
cần kiểm chứng cấu hình và ghi annotation khi đánh giá lại. Mốc PCM USB vẫn là
ước lượng thu/phát, chưa thay thế timestamp/log của trợ lý.

### macOS: tiếp tục test khi màn hình tắt

CLI wakeup_runner tự chạy `caffeinate -i -s -w <PID Python>` trong toàn phiên,
bao gồm resume/retry/rejudge. Chặn idle system sleep, thêm assertion chống ngủ
hệ thống khi cắm nguồn; không dùng -d/-u nên màn hình vẫn có thể tắt. Assertion
được giải phóng khi hoàn tất/lỗi/Ctrl+C; PID watcher tự giải phóng nếu Python bị
kill. Không sửa cấu hình pmset toàn máy. Log đầu phiên có `[POWER]` để xác nhận.

Python không thể tiếp tục xử lý khi máy đã thực sự vào sleep/hibernate: mục tiêu
là giữ hệ thống thức, chỉ để màn hình ngủ. Khi chạy dài nên cắm sạc, giữ nắp máy
mở, không chủ động chọn Sleep. Cơ chế này không chống hết pin, tắt máy hay đảm
bảo chạy khi gập nắp. Nếu phiên đang chạy bằng bản code cũ, Ctrl+C rồi resume để
kích hoạt chống ngủ. Lệnh test giữ nguyên.
