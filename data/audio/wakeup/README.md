# Bộ wakeup gốc và wakeup trộn tiếng ồn

- 11 file gốc do người dùng cung cấp, giữ nguyên nội dung và byte nguồn.
- 33 file `wake_mixed_*`: mỗi file gốc có 3 biến thể với quạt/gió, mưa và nhiễu radio.
- `wakeup_audio_manifest.json` ghi danh sách thực tế, nguồn mix, SHA-256, thời lượng, codec, mức âm và nhãn dự kiến wakeup.

Các bản mix là WAV PCM 16-bit, mono, 48 kHz. Toàn bộ audio gốc được phát một lần, không cắt từ đầu/cuối; thêm 0.7 giây nền trước lời và 1 giây nền cuối. Nền được lặp nếu cần để phủ đủ file. Mức lời mục tiêu -20 LUFS, nền -30 LUFS, limiter khoảng -6 dBFS; chênh lệch 10 dB chỉ là danh định, không phải SNR tại mic.

Tạo lại:

```bash
python3 scripts/mix_wakeup_audio.py
```

Script bỏ qua các file `wake_mixed_*` khi chọn nguồn, nên không trộn chồng lên mix cũ. Thư mục noise chứa các file nền tham chiếu. Khi chạy phiên mới với `--folder data/audio/wakeup`, runner tự lấy cả file gốc và mix; phiên `--resume` giữ danh sách audio đã lưu và không tự thêm các file mới. Cần tạo phiên mới để chạy đủ bộ mở rộng này.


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
