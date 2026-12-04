# HNHL tuần 9: D4 lunge, ESP32 exit và range-source audit

Tuần 9 diễn ra **30/11–06/12/2026**, giờ Việt Nam. Phần triển khai ban đầu đã vào `main` ngày 04/12. [PR #150](https://github.com/DoanQuocKien/Autonomous-Collaborative-Sentry-Robot/pull/150)

## Cập nhật 04/12

- **D4.** DQK đã chạy PR #150 trên bộ D4 lưu ở máy DQK. Ngưỡng 0,30 cho recall **16,7%** với **6,2 false triggers/5 phút** trên tập calibration. Ngưỡng 0,50 đạt **8,3% recall** với **0,88 false triggers/5 phút**. Lượt chạy không chọn được ngưỡng vì kiểm tra cadence và chưa chấm held-out. Chưa có trace gửi lệnh để đo latency. Các kết quả này là phép đo của DQK trên phiên bản PR #150. [Báo cáo DQK đã ghim commit](https://github.com/DoanQuocKien/Autonomous-Collaborative-Sentry-Robot/blob/57717cd878cf52aed4f2f5dac80216ca343be754/reports/DoanQuocKien/week-08.md)
- **Bộ chấm D4.** Khoảng negative có nhãn được cắt theo biên video. Onset nằm ngoài recording hoặc cặp nhãn negative không đầy đủ vẫn báo lỗi. Cadence dùng `t_cap` khi có dữ liệu. Báo cáo thêm số giây vượt cửa sổ 100 ms và tỷ lệ false trigger theo thời gian detector thấy người để đối chiếu với cách tính trên toàn đoạn negative. Cần chạy lại trên cùng D4 trước khi cập nhật số đo.
- **ESP32 exit.** Thêm lựa chọn `top_center` cho camera cắt đáy bbox. Gate phải được đo theo điểm này. Replay cục bộ bộ D2 ngày 28/10 dùng YOLOv8n trên GPU và ghép hộp người theo ≥80% diện tích nhãn mặt. Chỉ 23/125 frame có một hộp người ghép được. Cả 23 dùng được với hai điểm neo, còn 99 frame không ghép được và 3 frame mơ hồ. Bộ D2 này ghi lượt đi vào; cần video có nhãn đi ra để đo độ chính xác. [Số liệu hình học D2](week-09/door_anchor_audit_1204.json)
- **C4.** Khôi phục `osnet_ain_x1_0` cho laptop để khớp encoder của các replay DQK đã chạy. Trên thử nghiệm khác ngày và khác quần áo của DQK, AIN đạt rank-1 0,47 còn x0.25 đạt 0,33 với ba người. Kết quả này có giá trị tham khảo. Tiêu chí D3 vẫn cần dữ liệu cùng ngày, cùng trang phục và đủ danh tính theo kế hoạch. Nano chọn rõ x0.25 trong cấu hình engine. [Kết quả door-to-robot của DQK](https://github.com/DoanQuocKien/Autonomous-Collaborative-Sentry-Robot/blob/57717cd878cf52aed4f2f5dac80216ca343be754/reports/DoanQuocKien/week-08/reid_emulation/results/door_to_robot.json)
- **C7.** DQK báo lượt chạy thật đủ 60 giây tốt nhất ngày 02/12 có **23,5%** thời gian trong dải khoảng cách, so với đích **80%**. Máy HNHL chưa có log mới ghép foot/trunk với khoảng cách chuẩn để xác minh nguồn range. [Báo cáo chạy thật của DQK](https://github.com/DoanQuocKien/Autonomous-Collaborative-Sentry-Robot/blob/be388aecba90148585b05f3a4c4ce3841e4dd423/reports/DoanQuocKien/week-09/pursuit-trials-1202.md)

Hồi quy sau bản sửa đạt **1.112 passed, 3 skipped**, với 4 test GPU tách khỏi lượt chạy CPU. Các test mới kiểm tra crop đáy và đối thủ bị crop, cadence theo timestamp camera, khoảng negative cắt biên và lỗi nhãn lệch clock.

## Phần triển khai ngày 30/11

| Phần HNHL | Đã thực hiện | Nghiệm thu |
| :-- | :-- | :-- |
| Tune lunge trên D4 | `tools.tune_d4`, calibration/held-out tách biệt, kiểm tra pose/recording/image hashes, labels reviewed, explicit negative intervals và ngăn image leakage | Chờ D4, không đổi ngưỡng 0,40/100 ms khi chưa có dữ liệu |
| T1 recall/false-trigger | Negative exposure chỉ tính khoảng có quan sát trong cùng epoch; cadence phải hỗ trợ window; trigger/onset ghép một-một, reset detector khi chấm lại | Chờ ≥20 held-out positives và ≥600 s negative quan sát được |
| T1 latency | Join capture/send trace theo epoch/seq, offset+uncertainty từ ≥20 echoes/epoch; upper bound ≤150 ms, đủ mọi positive matched | Chờ command-send và clock evidence; không dùng onset delay thay thế |
| ESP32 exit | `ExitDetector`: re-ID đúng T1 + hướng ra và crossing gate trong ảnh; gap/loss/ambiguity/resize/track switch không tạo exit | Chờ gate/ref và recorded exits reviewed |
| Tích hợp | Opt-in hook dùng tracker/reader sẵn của `DoorMonitor`; bridge chỉ dispatch target đang active cho KR | Không tự bật vào motor loop |
| C4 re-ID | Phase 2 adapter đọc cùng config với tracker. Xem cập nhật 04/12 về encoder mặc định laptop. | Chờ phép so sánh D3 đạt điều kiện |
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

- Bản sao D4 từ máy DQK gồm recording, nhãn và split đã review để chạy lại bản sửa. Cần trace gửi lệnh và đồng bộ clock để chấm latency.
- ESP32 exits có target identity thật, đúng reference OSNet/hash, gate đã đo trên ảnh camera cửa; reviewed positives và negatives (đi vào/đi ngang/sai người/occlusion). Evaluator báo precision/recall nhưng không tự đặt một ngưỡng PASS mà kế hoạch chưa quy định.
- D3 gallery/query/identity labels đủ điều kiện để chốt encoder C4.
- C7 cần paired foot/trunk + truth và các trial pursuit/hold của DQK/KR. Chưa chứng minh pursuit ≥80% hoặc hold timing.

Hai lỗi metric trong follow-up #142 (unobserved negative exposure và onset matching) được xử lý ở đây. Lỗi freshness/replay status của `FallbackSwitch` vẫn cần KR/DQK sửa trước G2; PR #149 chỉ bổ sung decoder/harness integration. Không đổi snapshot/tag midterm và không thêm dữ liệu cá nhân lên GitHub.
