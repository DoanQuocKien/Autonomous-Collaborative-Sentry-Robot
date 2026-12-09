# HNHL W9: D4 tuning và ESP32 target exit

Tuần 9 là **30/11–06/12/2026**, Asia/Bangkok. Code dựa trên main sau dependency #149 (`b8ba82b`). Người dùng xác nhận **chưa có dữ liệu mới** ngày 30/11. Các ví dụ dưới đây là schema/hướng dẫn; không phải dữ liệu đo hoặc kết quả T1.

## D4: chọn trên calibration, chấm trên held-out

Khi nhận recording và nhãn thật từ DQK/KR:

```powershell
$env:YOLO_AUTOINSTALL = 'false'
$env:YOLO_CONFIG_DIR = Join-Path (Get-Location) 'data/ultralytics'
.venv/Scripts/python.exe -m tools.detect_lunges --recording data/D4/w9/cal-01 --out-dir data/D4/w9/cal-01/pose-01 --device 0
.venv/Scripts/python.exe -m tools.detect_lunges --recording data/D4/w9/test-01 --out-dir data/D4/w9/test-01/pose-01 --device 0
```

Giữ raw recording, `jetbot_meta.jsonl`, mọi frame kể cả empty, nhãn onset/negative/hard-negative và `summary.json` do detector tạo. Nhãn dùng clock `t_local`; cue dùng `t_cap` với epoch riêng. CSV có thể làm tròn 6 chữ số, loader cho phép sai số biên 1 microsecond. Nhãn raw keypress có độ trễ người bấm; refined onset chỉ đặt sau review, không tự trừ 0,2–0,3 s như một hằng số đúng cho mọi lượt.

Tạo `data/D4/w9/manifest.json` từ [template](week-09/d4-manifest.example.json). Các đường dẫn tương đối với manifest. Chỉ đặt `reviewed` và `labels_reviewed` thành true sau khi review thật. Calibration/evaluation phải độc lập; cùng JPEG dù đổi tên cũng bị chặn khi nằm ở cả hai split.

```powershell
.venv/Scripts/python.exe -m tools.tune_d4 --manifest data/D4/w9/manifest.json --out data/D4/w9/evaluation-01.json --area-growth 0.30 0.40 0.50
```

Mặc định chỉ đánh giá ngưỡng 0,40, cửa sổ 100 ms; lệnh trên là lựa chọn khảo sát rõ ràng. Tool không sửa config hoặc bật motor. Chỉ calibration tham gia chọn ngưỡng: đủ 600 s negative được quan sát, nhịp mẫu hỗ trợ cửa sổ detector, ≤1 false trigger/5 phút; ưu tiên recall, rồi false-trigger rate, rồi gần ngưỡng mặc định. Sau đó đóng băng lựa chọn và chạy evaluation một lần. Không dùng kết quả held-out để chọn lại ngưỡng.

Đánh giá held-out cần ≥20 onset, ≥600 s negative quan sát được, recall ≥90% và ≤1 false trigger/5 phút. Khoảng negative có đủ cặp nhãn được cắt tại biên recording. Onset ngoài biên vẫn báo lỗi. Khoảng trống recording và đoạn nối epoch không cộng vào thời lượng. Cadence kiểm tra chênh lệch `t_cap` khi có timestamp camera. Xem `negative_s_over_capture_window` để định lượng đoạn ảnh đến thưa hơn cửa sổ detector. `person_detected_false_triggers_per_5min` là số đo bổ sung dựa trên những đoạn có người ở cả hai frame lân cận. Phép tính nghiệm thu vẫn dùng thời gian quan sát trong các khoảng negative. Trigger kéo dài được gom thành event. Mỗi trigger ghép tối đa một onset. Override và state machine bất đồng gating sẽ chặn nghiệm thu.

Phone fallback được nhận với `source: "phone"`, giữ provenance của `tools.phone_to_session`; chỉ là khảo sát trên góc nhìn điện thoại. Không thay T1 từ camera JetBot ở độ cao/góc nhìn của robot. Nếu calibration thiếu dữ liệu hoặc thiếu evaluation, report giữ selection/metrics tương ứng ở null. Exit code 1 thể hiện chưa đạt toàn bộ T1, cần đọc report.

## Latency: capture đến lần gửi command thật

`median_onset_delay_ms`/`p95_onset_delay_ms` là độ trễ offline so với nhãn, không phải frame-to-command. Muốn chấm ≤150 ms, thêm trường `commands` vào session JetBot, trỏ đến trace đã review:

```json
{
  "kind": "CAPTURE_TO_ACTUAL_COMMAND_SEND",
  "reviewed": false,
  "clock_basis": "laptop_wall",
  "clock_sync": "clock-sync.json",
  "clock_sync_sha256": "SHA256 thực của clock-sync.json",
  "samples": [{"epoch": 0, "seq": 123, "sent_local": 0.0}]
}
```

`sent_local` phải được ghi ngay ở lần gửi command thật cho frame đó. Không lấy thời gian nhận/ghi JPEG hoặc thời gian kết thúc inference để giả làm capture/send. Clock evidence dùng schema:

```json
{"epochs": {"0": {"offset_jetson_minus_laptop_s": 0.0, "uncertainty_s": 0.005, "valid_echoes": 20}}}
```

Các số trên chỉ minh họa. DQK phải cung cấp offset/uncertainty đo được, ≥20 echo hợp lệ cho từng epoch; restart cần đồng bộ lại. Tool tính `capture_local = t_cap - offset`, cộng uncertainty vào upper bound latency và join bằng epoch/seq. Mọi positive được match cần command sample; bảo thủ yêu cầu upper bound **tối đa** ≤150 ms. Không có trace thì latency chưa đủ bằng chứng và `t1_passed=false`. Đây vẫn không phải phép đo lúc bánh xe bắt đầu quay.

## Exit: đúng target và thực sự đi qua cửa theo hướng ra

`sentry.perception.exit.ExitDetector` dùng appearance vector OSNet **cùng architecture và weights hash** với target T1. Bbox ID không đủ chứng minh danh tính. Không dùng face-whitelist vector làm body appearance vector.

Gate là đoạn thẳng trong tọa độ chuẩn hóa của **ảnh raw ESP32**, có một điểm chỉ phía trong phòng. Đo trực tiếp trên camera hiện tại theo [gate ví dụ](week-09/exit-gate.example.json). Mặc định dùng `bbox_center`. Nếu camera cắt thân dưới, đặt `"anchor": "top_center"` trong `settings` và đo gate theo quỹ đạo điểm giữa mép trên bbox. Khi đó detector chỉ chấp nhận cắt đáy, vẫn bỏ box cắt mép trên hoặc hai bên. Hộp người cạnh tranh vẫn tham gia kiểm tra độ mơ hồ danh tính. `summary.json` có số frame theo lý do để xem mất bao nhiêu quan sát vì crop, diện mạo hoặc vị trí gate.

Detector cần ≥3 quan sát re-ID xác nhận, xuất phát phía trong, chuyển qua phía ngoài với hysteresis và displacement tối thiểu trong window. Các giới hạn motion dùng **fraction ảnh** hoặc fraction ảnh/giây, không phải mét hay m/s. Similarity/margin và gate motion đều provisional cho đến khi chấm genuine/impostor và các lượt ra/vào thật. Tower chỉ thấy đầu/ngực có thể không cung cấp bbox ổn định: phải kiểm tra framing, không đổi gate chỉ để tạo event.

Replay ghi hình từ `tools.record` có `esp32/*.jpg` và `esp32_meta.jsonl`:

```powershell
.venv/Scripts/python.exe -m tools.exit_replay replay --recording data/D2/exits-01 --target data/D2/T1-body.npz --target-id T1 --gate data/D2/door-gate.json --out data/D2/exits-01/exit-predictions-01
```

NPZ chứa `vector` 512D và scalar `model_id`. CLI chọn architecture theo model_id của reference rồi kiểm tra exact hash ở kết quả tracker. Prediction/log/embedding giữ trong `data/`; không gửi motor commands. Output fresh gồm `events.jsonl`, `frames.jsonl`, `summary.json`, hashes; chỉ dùng khi `complete=true`.

Truth độc lập cần review đủ toàn bộ khoảng recording, gồm lượt đi vào, đi ngang, sai người và các negative. Schema tối thiểu:

```json
{"kind":"ESP32_EXIT", "reviewed":false, "metadata_sha256":"hash esp32_meta.jsonl", "reviewed_interval":[1000.0,1060.0], "events":[{"t":1020.0,"target_id":"T1"}]}
```

```powershell
.venv/Scripts/python.exe -m tools.exit_replay evaluate --truth-path data/D2/exits-01/truth.json --predictions data/D2/exits-01/exit-predictions-01 --out data/D2/exits-01/exit-metrics-01.json
```

Ghép events một-một theo đúng target, cửa sổ −0,15/+1,0 s quanh nhãn crossing. Report TP/FP/FN, precision/recall và label delay. Kế hoạch chưa đặt ngưỡng số cho exit riêng, nên tool không tự tạo `t1_passed=true`. Một clip pilot không chứng minh độ tin cậy toàn bộ hệ thống.

## Dùng chung reader/tracker với Phase 2

`DoorMonitor(..., exit_detector=detector, on_target_exit=callback)` là opt-in, mặc định tắt. Nó đưa chính `TrackingResult` của frame 5 Hz hiện tại cho exit detector, không mở thêm ESP32 stream hoặc chạy tracker lần hai. Chủ processing thread đặt reference bằng `detector.set_target(active.id, active.appearance_vector, active.metadata['appearance_model_id'])` khi target thay đổi; reference phải có provenance thật của Phase 2.

Callback có thể gọi `sentry.app.exit_monitor.dispatch_target_exit(event, phase3_runner)`. Bridge chỉ dispatch khi `event.target_id == runner.sm.active_target`; KR vẫn sở hữu FIFO/state machine. Camera tracker và runner phải dùng cùng clock domain. Không tự nối callback vào motor loop trong bản này, không xem outage/disappearance là `TARGET_EXITED`.

## Carry-over C4 và C7

Laptop dùng `[reid].model = "osnet_ain_x1_0"`, khớp replay của DQK. Phase 2 và tracker đọc cùng cấu hình. Đường Nano dùng x0.25 khi chọn engine rõ ràng. Với reference cũ, chọn đúng encoder và file weights đã tạo embedding. Phép chọn encoder cuối cùng còn chờ D3 đủ điều kiện.

[Audit range](week-09/range_source_audit.json) trên ba log thật 16/11 và 20/11 chỉ thấy foot range, không có paired foot/trunk truth. Thời gian trong band của toàn run: 32,23%, 9,39%, 18,06%; không đổi sang trunk tự động. Tool dùng khoảng giữa các perception rows, không ngoại suy phần đuôi sau row cuối, nên duration có thể khác summary control-loop. Không lấy in-band fraction làm range accuracy. Cần ghi cả hai nguồn cùng independent tape/marker truth, feet visibility, row offset và camera pose đúng session trước khi chọn. Robot/camera mới cần calibration riêng.

Để chốt tuần 9: cần D4 JetBot + labels reviewed/calibration/held-out + send/sync trace; D2 exit events + reference/gate reviewed; D3 gallery/query/identity labels đủ điều kiện C4. HNHL không tự tạo các dữ liệu hoặc nhãn này khi chưa có buổi ghi thật.
