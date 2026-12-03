# Bộ audio tiếng ồn / gần âm wakeup hiện tại

Manifest: `negative_audio_manifest.json`, version 2, phản ánh các audio thực sự có trong thư mục.

- 7 file `.m4a` do người dùng cung cấp, giữ nguyên file gốc.
- 6 file tiếng ồn tổng hợp `neg_noise_*` có sẵn.
- 21 file `neg_mixed_uploaded_*`: mỗi M4A có 3 bản trộn với quạt/gió, mưa và nhiễu radio.

Mix: WAV PCM 16-bit mono 48 kHz; đọc đầy đủ bản gốc một lần, có 0.7 giây đệm trước lời và 1 giây đệm cuối. Chuẩn hóa lời mục tiêu -20 LUFS và noise -30 LUFS trước khi trộn, limiter khoảng -6 dBFS. Chênh lệch danh định 10 dB không phải SNR đo tại mic/loa. Không cắt hoặc sửa các file M4A gốc.

Manifest ghi nguồn mix, codec, thời lượng, sample rate, mức đỉnh/RMS, SHA-256 và trạng thái nhãn. Các file cũ đã xóa được bỏ khỏi danh sách; manifest trước đó được lưu trong `data/audio/originals/negative_manifests/`.

**Nhãn cần kiểm tra:** `ok_lu_mi.m4a` và các bản mix của nó có tên gần như wakeword đầy đủ “OK Lumi”; đã đánh dấu `expected_wakeup=null`, `label_status=needs_review_possible_wakeword`. Cần nghe và thống nhất nhãn với dev trước khi dùng để tính kích hoạt nhầm. Các file khác cũng là ứng viên âm tính, chưa xác minh lời bằng nghe thủ công. Runner hiện phát tất cả audio trong folder, không lọc theo nhãn manifest.

Tạo lại mix và cập nhật manifest:

```bash
python3 scripts/mix_negative_audio.py
```

Chạy hai bộ:

```bash
python3 -m speaker_e2e_ai_test.wakeup_runner --folder data/audio/wakeup --noise-folder data/audio/noise --repeat 3 --distance 0.5 --environment "Phòng yên tĩnh" --voice-reference data/audio/voice_test.mp3 --chime-timeout 8
```

Bài noise hiện nhận âm/lời xác nhận của loa trong và sau playback: có xác nhận là FAIL, không có là PASS. “Tạm biệt” sau lời xác nhận không đổi kết quả. Đây là phép đo qua mic có thể nhầm nguồn âm, chưa thay thế log wakeword trên thiết bị/cloud.


## Bổ sung nền tiếng nói chuyện xung quanh

Hai nền mới: hai giọng tiếng Việt chồng nhau (`conversation_vi`) và bốn giọng
Việt/Anh chồng nhau (`conversation_crowd`). Đây là hội thoại TTS tổng hợp, không
phải bản thu quán cà phê hay môi trường thật. Nội dung nền không chủ động chứa
wakeword hoặc lời xác nhận của trợ lý. Script: `scripts/add_conversation_audio.py`.
Nguồn nền và văn bản nằm tại `data/audio/backgrounds/conversation_sources.json`.

Mỗi file gốc có thêm hai bản mix hội thoại; giữ toàn bộ lời gốc, 0.7 giây đệm
trước và 1 giây cuối. Chênh lệch mức lời/nền danh định 10 dB. Bản mix PCM 16-bit
mono 48 kHz, đã kiểm tra không clipping. Bộ noise có thêm hai file chỉ tiếng hội
thoại, mỗi file 25 giây. Manifest đã cập nhật. Các nhãn âm tính vẫn cần kiểm tra,
đặc biệt ok_lu_mi và các bản mix của nó.

Chạy phiên mới để lấy thêm file; resume chỉ chạy danh sách đã lưu. Runner vẫn
chấm sau khi audio nguồn kết thúc, nên có thể bỏ sót phản hồi chỉ xảy ra trong
lúc hội thoại còn phát. Mức nền hội thoại và phản hồi chồng nhau có thể làm sai
phép đo, cần kiểm chứng bản thu và log thiết bị cho các trường hợp nghi ngờ.
