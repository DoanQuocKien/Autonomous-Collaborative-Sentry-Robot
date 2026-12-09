# C12 evasion pulse on the floor, 2026-11-28 (DQK, KR on the gamepad)
New JetBot (replacement robot), glossy classroom tile, `--max-speed` 0.3, battery 12.55 V at the start of the session and 11.67 V at the end (`jetbot_status`). `tools.pursue_live --evade`, key `e` injects a STRIKE (`v=-1.0, w=+0.8, 0.40 s`, cooldown 1.0 s, `config.toml`); the lens was capped so that nothing was detected and only the strike moved the robot. Hand measurements with tape on the floor (wheel contact points and front centre before/after, turn against the axle line); no video.

| Strike | Front centre (cm) | Turn (deg, + = right) | Left wheel (cm) | Right wheel (cm) |
|---|---|---|---|---|
| 1 | 14.5 | +90 | 19 | 2 |
| 2 | 13 | +80 | 17 | 2 |
| 3 | 11 | +75 | 16 | 1.5 |
| 4 | 12 | +72 | 17 | 1 |
| mean (sd, n=4) | 12.6 (1.5) | +79 (7.9) | 17.3 (1.3) | 1.6 (0.5) |

Findings
- Wheels off the ground (`runs/c12_off_1128_*`, 7 strike presses, 2 rejected by the cooldown/pulse guard): only the LEFT wheel turns, backward, about 0.4 s, identical every time. Cause: `mix(-1.0, +0.8)` = (-1.0, -0.11) after the rescale, times the 0.3 cap = (-0.30, -0.033); `calib/motion.json` `min_pwm` 0.12 (still the 2026-10-11 value of the old robot, NOT re-measured on this robot) sends 0 to the right wheel. Same as the 2026-11-23 wheels-off test on the old robot.
- On the floor the strike is a pivot about the right wheel: the left wheel backs 16-19 cm, the front swings 11-14.5 cm and the heading turns 72-90 degrees to the right (model prediction: 8.6 cm back, 72 degrees; the left wheel moved about twice as far as predicted, about 0.45 m/s against 0.215 m/s).
- Strikes 1 to 4 fall from 90 to 72 degrees and 19 to 17 cm; with n = 4 this cannot be separated from the battery sag (12.55 V to 11.67 V over the session), the floor or the hand measurement (about +-1 cm, +-5 degrees).
- `runs/c12_floor_1128_1` is NOT a strike: someone was in view, the pursuit yaw-centring turned the robot (+60 degrees, both wheels 7-8 cm); the log shows no strike. Discarded.

Open: `min_pwm` and the motor gains of the new robot (the old robot's calibration is still in use); whether the right wheel should be driven too (needs a smaller turn component or a lower `min_pwm`); a 240 fps clip for the delay and the stop lag.
