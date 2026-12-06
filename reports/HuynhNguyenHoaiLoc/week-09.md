# HNHL tuần 9: D4 lunge, ESP32 exit và range-source audit

Ngày **30/11/2026, Asia/Bangkok**; tuần 9 **30/11–06/12** theo Implementation Plan. Nhánh `HuynhNguyenHoaiLoc/w09-lunge-exit`, base `b8ba82b` (đã review/merge dependency #149, 65 tests). Người dùng xác nhận **chưa có dữ liệu mới**. Phần triển khai laptop đã hoàn thành và kiểm thử; nghiệm thu D4/exit/re-ID còn chờ dữ liệu thật.

| Phần HNHL | Đã thực hiện | Nghiệm thu |
| :-- | :-- | :-- |
| Tune lunge trên D4 | `tools.tune_d4`, calibration/held-out tách biệt, kiểm tra pose/recording/image hashes, labels reviewed, explicit negative intervals và ngăn image leakage | Chờ D4, không đổi ngưỡng 0,40/100 ms khi chưa có dữ liệu |
| T1 recall/false-trigger | Negative exposure chỉ tính khoảng có quan sát trong cùng epoch; cadence phải hỗ trợ window; trigger/onset ghép một-một, reset detector khi chấm lại | Chờ ≥20 held-out positives và ≥600 s negative quan sát được |
| T1 latency | Join capture/send trace theo epoch/seq, offset+uncertainty từ ≥20 echoes/epoch; upper bound ≤150 ms, đủ mọi positive matched | Chờ command-send và clock evidence; không dùng onset delay thay thế |
| ESP32 exit | `ExitDetector`: re-ID đúng T1 + hướng ra và crossing gate trong ảnh; gap/loss/ambiguity/resize/track switch không tạo exit | Chờ gate/ref và recorded exits reviewed |
| Tích hợp | Opt-in hook dùng tracker/reader sẵn của `DoorMonitor`; bridge chỉ dispatch target đang active cho KR | Không tự bật vào motor loop |
| C4 re-ID | Đồng bộ default fallback `osnet_x0_25` theo kế hoạch, Phase 2 adapter đọc cùng config; AIN vẫn explicit | Chưa chọn theo D3 accuracy, không tái dùng vector khác model/hash |
| C7 range source | Audit ba log thật 16/11 và 20/11, time-weighted và ghi input hashes | Chỉ thấy foot, chưa có paired trunk/foot truth để chọn nguồn |

Hướng dẫn/schema/lệnh: [W9-USAGE.md](W9-USAGE.md). Nội dung PR: [PR-W9-HNHL.md](PR-W9-HNHL.md). Evidence ở `week-09/`; raw recordings, embeddings và predictions ở `data/`.

## Kiểm chứng

```powershell
$env:YOLO_AUTOINSTALL = 'false'
$env:YOLO_CONFIG_DIR = Join-Path (Get-Location) 'data/ultralytics'
.venv/Scripts/python.exe -m pytest -m 'not gpu and not hil' --basetemp=data/pytest-w9-release-final -p no:cacheprovider -q -rs
.venv/Scripts/python.exe -m tools.check_reid --iterations 10 --out reports/HuynhNguyenHoaiLoc/week-09/reid_runtime_smoke.json
```

CPU/transport regression **1108 passed, 3 skipped, 4 GPU deselected**, **63,19 s**. Skip: checkerboard, D1 classroom, ReportLab. [CPU log](week-09/tests_cpu.txt), [validation receipt](week-09/validation.json).

T0 phủ identity/model mismatch, nhầm người, ambiguity, chiều crossing, hysteresis, clipped box, mất người, reconnect/epoch/seq/time/size/track reset, dedupe event, bridge active-target và shared scheduled tracker. Exit replay/evaluator có kiểm tra privacy/fresh output, provenance, full reviewed interval và prediction hashes. D4 tests phủ fake ten-minute gaps, sparse cadence, event matching một-một, detector reset, held-out selection independence, command-frame/sync hash và CSV rounding 1 µs.

[Contract smoke](week-09/contract_smoke.json): hai video synthetic → 60 frames/session → pose test double → metadata/hash validation → từ chối chọn ngưỡng từ negative quá ngắn; tái dùng image calibration cho held-out bị chặn. Đây là T0, không phải D4 thật hoặc model accuracy.

[CUDA smoke](week-09/reid_runtime_smoke.json): OSNet x0.25 và AIN thực chạy `cuda:0`, FP32, vector 512D unit norm, repeat max abs diff 0. GPU RTX 5060 Laptop, 3 warmup/10 mẫu trên ảnh synthetic. Chạy cùng lúc regression CPU, nên chỉ là runtime diagnostic, không phải benchmark ổn định, combined FPS/VRAM, RTX4050 hoặc rank-1 D3.

## C7: kết quả từ log đã có

| Log | Range source | In-band / whole run | Paired foot/trunk |
| :-- | :-- | --: | --: |
| 16/11 pursuit_1116_1 | foot | 32,23% | 0 |
| 20/11 take3_b_1 | foot | 9,39% | 0 |
| 20/11 take3_b_2 | foot | 18,06% | 0 |

[JSON/hash đầy đủ](week-09/range_source_audit.json). Audit dùng các khoảng giữa perception rows, bỏ gaps >250 ms và không ngoại suy đuôi run. In-band không phải sai số range: chưa có độc lập tape/marker truth theo từng frame. Không có chứng cứ để đổi mặc định sang trunk; cần paired observations cùng pose, feet visibility, row offset và range truth. Camera/robot mới cần đo lại, không lấy pitch của log cũ để chạy session mới.

## Phần còn chờ để đóng tuần

- D4 từ JetBot, labels reviewed, calibration/evaluation riêng và đủ positive/negative; actual command-send trace + sync uncertainty để chấm latency. Phone fallback không thay nghiệm thu robot.
- ESP32 exits có target identity thật, đúng reference OSNet/hash, gate đã đo trên ảnh camera cửa; reviewed positives và negatives (đi vào/đi ngang/sai người/occlusion). Evaluator báo precision/recall nhưng không tự đặt một ngưỡng PASS mà kế hoạch chưa quy định.
- D3 gallery/query/identity labels để chốt C4. Fallback model là quyết định theo kế hoạch, không phải model được chọn bởi kết quả accuracy mới.
- C7 cần paired foot/trunk + truth và các trial pursuit/hold của DQK/KR. Chưa chứng minh pursuit ≥80% hoặc hold timing.

Hai lỗi metric trong follow-up #142 (unobserved negative exposure và onset matching) được xử lý ở đây. Lỗi freshness/replay status của `FallbackSwitch` vẫn cần KR/DQK sửa trước G2; PR #149 chỉ bổ sung decoder/harness integration. Không đổi snapshot/tag midterm và không thêm dữ liệu cá nhân lên GitHub.
