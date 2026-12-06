# HNHL W9: D4 calibration, ESP32 target exit và range audit

HNHL cần tune/chấm lunge trên D4 và phát hiện đúng T1 đi ra cửa trong tuần 9. Chưa có dữ liệu mới từ buổi 26/11, nên PR hoàn thiện code/replay/evaluation và ghi rõ các mục T1 chưa đủ bằng chứng.

- `ExitDetector` yêu cầu fresh re-ID cùng model/hash, đúng target và inside→outside crossing của gate normalized trong ảnh raw ESP32. Không lấy disappearance làm exit. Gap/reconnect/epoch/seq/resize/track change, bbox cắt biên và identity mơ hồ làm mất confirmation; một active target chỉ phát event một lần.
- Hook opt-in vào `DoorMonitor` dùng chính tracker/frame schedule hiện tại, không thêm stream reader; bridge chỉ dispatch `TARGET_EXITED` cho active T1. Không tự bật callback vào motor loop.
- `tools.exit_replay`: private ESP32 recording/reference/predictions, fresh outputs, output hashes; evaluator dùng reviewed full-interval truth đúng metadata hash và ghép event một-một, báo TP/FP/FN/precision/recall. Không tự tạo numeric exit PASS threshold.
- `tools.tune_d4`: kiểm tra pose/source/label/image provenance và chống calibration/evaluation leakage. Chọn ngưỡng bằng calibration rồi đóng băng trước held-out. Actual send trace join epoch/seq, capture clock sync/uncertainty và latency upper bound; thiếu evidence giữ T1 false. Không sửa global lunge thresholds khi chưa có D4.
- Sửa hai lỗi metric của follow-up #142: hai frame cách 600 s không thành 10 phút negative; trigger không được credit cho nhiều onset. Ghi gaps/cadence/gating disagreements và tách onset delay khỏi capture-to-command latency.
- C4: default fallback `osnet_x0_25` theo plan và Phase 2 adapter đọc cùng config; AIN vẫn explicit. C7: audit ba log 16/11 và 20/11 xác nhận chỉ có foot range, in-band theo whole run 32,23% / 9,39% / 18,06%; không claim range accuracy hoặc đổi sang trunk.

Validation: **1108 passed, 3 skipped, 4 GPU deselected**, 63,19 s. Synthetic end-to-end contract smoke và actual CUDA FP32 của hai OSNet đã chạy; không dùng làm D4/D3 accuracy, HIL hoặc combined GPU budget. Dependency #149 đã review/merge trước khi tạo nhánh, base `b8ba82b`.

D4 thật/labels và command-sync trace, recorded ESP32 exits/gate/reference và D3 còn chờ. Old references khác model/hash cần chọn đúng architecture/weights, không đổi nhãn hash để tái dùng vector. FallbackSwitch freshness follow-up vẫn còn ngoài phạm vi metric fix này. Không có motor commands, raw/embedding/dataset archive được công bố.

[Báo cáo tuần 9](week-09.md), [usage/schema](W9-USAGE.md), [CPU log](week-09/tests_cpu.txt), [validation](week-09/validation.json), [C7 audit](week-09/range_source_audit.json), [CUDA smoke](week-09/reid_runtime_smoke.json), [T0 contract smoke](week-09/contract_smoke.json).

Refs #139; không đóng issue chung. Reviewers: DQK và KR.
