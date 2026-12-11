# JetBot Notes

How the JetBot platform works, read from NVIDIA's source (`github.com/NVIDIA-AI-IOT/jetbot`, master) on 2026-10-03.
Our kit is the Waveshare JetBot AI Kit; what its SD image actually ships was checked on 2026-10-04 (see "Verified on our robot": jetbot 0.4.3 inside Docker). Where the upstream description and that section differ, that section is right.

## Software and access

| Item | Value |
| :-- | :-- |
| OS | Ubuntu 18.04, JetPack 4.5 (Jetson Nano 4GB B01) |
| Python on Jetson | **3.6**, so no `dataclasses`, no walrus, no `X \| Y` types; `jetson/` code must stay 3.6-compatible |
| Login | `jetbot` / `jetbot` |
| Remote | Jupyter at `http://<ip>:8888`, password `jetbot` |
| IP discovery | shown on the OLED screen after boot |
| Wi-Fi | `sudo nmcli device wifi connect <SSID> password <PW>`; auto-reconnects at boot |
| First boot | JetPack 4.5 images need one boot of plain JetPack 4.5 for one-time device setup |

## Motors (`jetbot/robot.py`, `motor.py`)

- `Robot.set_motors(left, right)`, values in **[-1, 1]**. Shortcuts: `forward(s)`, `backward(s)`, `left(s)` (left motor -s, right motor +s, a left turn), `right(s)`, `stop()`.
- `Robot` is a singleton; each `Motor.value` write goes straight to an I2C motor driver (Adafruit MotorHAT, I2C address 0x60 = 96).
- Per-motor calibration traits: `alpha` (gain, default 1.0) and `beta` (offset, default 0.0). Mapped speed = `int(255 * (alpha*value + beta))`, clipped to 0-255.
- **No watchdog**: if the program dies the motors keep their last value. `atexit` releases them only on a clean exit.
- The upstream `Heartbeat` class is a Jupyter-widget (browser) heartbeat, so it is **not** usable for our safety stop.
- **No encoders** (an MPU6050 was added to the old robot on 2026-11-01 and dropped on 2026-11-26; no code uses it and the replacement robot has none): speed is open-loop PWM, so it varies with battery voltage, and low values fall in a dead zone where the wheels do not turn.

## Camera (`jetbot/camera/`)

- `Camera` = `OpenCvGstCamera` by default (or `ZmqCamera` if `JETBOT_DEFAULT_CAMERA=zmq_camera`; not read yet).
- Pipeline: `nvarguscamerasrc sensor-mode=3 ... ! nvvidconv ! BGRx ! videoconvert ! appsink`; frames are BGR uint8 in `.value`, updated by a capture thread.
- Defaults: output 224x224, capture 816x616, 30 fps. **Too small for us**; we set our own resolution (target 640x480).
- Fisheye field of view depends on the sensor mode and crop, so **calibration must use exactly the mode we run in**.
- `jetbot.image.bgr8_to_jpeg(value, quality=75)` is `cv2.imencode('.jpg', ...)`; we call it with quality 60.
- **Camera slot (2026-11-23): keep the camera on the CAM1 connector.** On CAM0 (`imx219 7-0010`) the sensor probes but delivers no frames (vi fence timeouts, CSI lane errors, `No cameras available`), also after reseating and a reboot; on CAM1 (`imx219 8-0010`) it streams at about 20 FPS with no code change (Argus calls it camera 0). Cause of the CAM0 fault not established (cable end or connector); tell the supervisor. If frames stop, check `dmesg | grep imx219` first.
- **No frames after a power-up (2026-11-23):** `camera_pub.log` shows `Connecting to nvargus-daemon failed: Connection refused`. Fix: `sudo systemctl stop sentry-camera; sudo docker restart jetbot_jupyter; sudo systemctl start sentry-camera` (restarting only `nvargus-daemon` did not help). Cause not established.
- **Power mode (2026-11-23): the robot idles in 5 W mode** (nvpmodel ID 1: 2 cores, CPU 918 MHz, GPU 640 MHz). `sudo nvpmodel -m 0` gives MAXN (4 cores) for benches; see `docs/Edge Deployment.md`.

## Decisions for our code (apply in `jetson/robot_udp.py`)

1. **Command units.** The laptop sends normalized `v, w` in [-1, 1]. The Jetson converts: `left = v - K*w`, `right = v + K*w`, with `K` in `calib/motion.json` on the robot (the Jetson cannot read `config.toml`; starts at 1.0, tuned in motion calibration).
2. **Saturation: rescale, never clip.** If `max(|left|, |right|) > 1`, divide both by that max. This keeps the turn ratio. Example: the spec's evasion `v=-1.0, w=+0.8` gives (-1.8, -0.2), which becomes (-1.0, -0.11): a reverse arc rather than a reverse spin. Spec section 4.5 does not say which is intended; confirm during the Week 8-9 evasion tests.
3. **Sign convention.** Positive `w` = turn **left** (counter-clockwise from above), matching `Robot.left()`. Verify on the robot, because the MotorHAT code maps negative values to `FORWARD`, so wiring may invert it; if so, fix it with the sign of `alpha`, not in the laptop code.
4. **Dead zone.** Measure the smallest |value| that moves each wheel (Week 2 motion calibration) and store it as `min_pwm`. `robot_udp.py` multiplies by `--max-speed` and then sends 0 for any wheel value below `min_pwm` (`common.mixing.deadzone`); speed stays proportional to the command above it, which the `calibrate_motion` model assumes. A dead-zone *compensation* (mapping onto [`min_pwm`, `--max-speed`], from the 2026-10-11 audit) was reverted the same day by decision of DQK: the robot drives straight from motor 0.12 up, so the first version is kept. Known cost: under a low speed cap the evasion arc (v=-1, w=0.8) has an inner wheel below `min_pwm` and stops (-0.3, 0.0 with cap 0.3), a reverse pivot rather than an arc; confirm in the Week 8-9 evasion tests.
5. **Watchdog.** `robot_udp.py` stops both motors if no valid packet arrives for 300 ms, and also on any exception (`try/finally`).
6. **Battery.** Log battery voltage with the course's battery script (see `reference_links.md`) with every calibration run, since speed depends on it.

## Verify on the robot (Week 1, before writing code; done 2026-10-04, results in the next section)

```
pip list | grep -i jetbot          # which jetbot version the image ships
i2cdetect -y -r 1                  # expect 0x60 (Waveshare/Adafruit); 0x5d (93) means a SparkFun board
python3 --version                  # expect 3.6.x
nvgstcapture-1.0                   # or a short nvarguscamerasrc test: does the camera work, which sensor modes exist
```
Record the outputs in `reports/DoanQuocKien/week-01/`.

## Verified on our robot (2026-10-04; raw output in `reports/DoanQuocKien/week-01/robot_remote_checks.txt`)

| Item | Result |
| :-- | :-- |
| Board / OS | Jetson Nano Developer Kit, L4T R32.5.0 (JetPack 4.5), Ubuntu 18.04, hostname `nano-4gb-jp45`, Python 3.6.9 |
| Where `jetbot` lives | **Inside Docker, not the host.** Containers `jetbot_jupyter` (`jetbot/jetbot:jupyter-0.4.3-32.5.0`) and `jetbot_display` (OLED) run with `--restart always`. Host Python has no `jetbot` and no `zmq`. |
| Jupyter container | `net=host`, privileged, mounts `/dev/bus/usb`, `/tmp/argus_socket` (camera) and host `/home/jetbot` as `/workspace`. Inside: Python 3.6.9, jetbot 0.4.3, pyzmq 21.0.1, OpenCV 4.1.1, numpy 1.19.4. |
| **So: how to run our scripts** | Copy `common/`, `jetson/` (and later `calib/`) to `/home/jetbot/sentry/` on the host; run inside the container, e.g. `docker exec -w /workspace/sentry jetbot_jupyter python3 jetson/robot_udp.py --dry-run`. Host networking means UDP 5556 / ZMQ 5555 are on the Jetson's own IP. Anything that opens the Robot in a Jupyter notebook at the same time will conflict. |
| I2C devices | `0x3c` OLED, `0x41` INA219 (battery monitor), `0x60` motor driver (Waveshare/Adafruit, as expected), `0x70` all-call. |
| Battery | INA219 register read gave about **12.0 V** (3S pack, roughly 80 % charged). Assumes the 0x41 INA219 measures the pack. |
| Camera | IMX219-160, `/dev/video0`, `nvargus-daemon` active, kernel driver `imx219 7-0010` bound and answering on I2C bus 7. Host and container OpenCV 4.1.1 have GStreamer. **Sensor modes (Argus, 2026-10-06):** 3264x2464@21, 3264x1848@28, 1920x1080@30, **1640x1232@30 (mode 3, 4:3, our choice)**, 1280x720@60, 1280x720@120. **Resolved 2026-10-06: the lens cap was on** (frames were black; auto-exposure then amplified noise into colour stripes, 78 kB per frame, which saturated the Wi-Fi). With the cap off, `camera_pub.py --source camera` (mode 3 captured, 640x480 out, JPEG q60) gave **20.0 fps, 0 % frames missing, 16 kB per frame (2.6 Mbit/s), latency p50 12 ms, p95 62 ms, max 137 ms** over the laptop hotspot (robot -36 dBm; clock echo RTT p95 59 ms in that run, so some jitter). p95 is slightly above the 50 ms target in this run (synthetic runs gave 21-22 ms); the timestamp is taken after the frame is read, so true glass-to-laptop latency is higher and still unmeasured. Picture notes: strong fisheye curvature (needs the Week 2 calibration) and a pink colour cast under the room's fluorescent light (white balance; check later). Evidence: `reports/DoanQuocKien/week-01/link_test_2026-10-04.txt` section M. |
| Wi-Fi | **Realtek RTL8822CE** (PCI 10ec:c822, vendor driver `rtl8822ce`; the kit's parts list says Intel AC8265, so the installed card differs from the BOM) on `wlan0`. Driver default is `rtw_power_mgnt=2` (maximum power saving). **Power save is ON by default and ruins the link** (measured 2026-10-04: with it ON the video lost 48 % of frames with 4 s typical latency; with `sudo iw dev wlan0 set power_save off` it lost 0 % at 22 ms typical, p95 65 ms; full-size pings went from 15 % loss to 0 %). **Now permanent (2026-10-06):** `/etc/modprobe.d/8822ce-sentry.conf` sets `rtw_power_mgnt=0 rtw_ips_mode=0`; verified after a clean reboot (module parameters 0/0, driver reports `NO IPS` / `NO LPS`, video p95 21 ms with no manual override). **`iw dev wlan0 get power_save` keeps saying `on` and `iwconfig` says `off` regardless; neither is reliable. Check `/proc/net/rtl88x2ce/wlan0/ps_info` instead** (or run `python -m tools.jetbot_status <ip>`). 2.4 GHz and 5 GHz behaved the same; the band was not the problem. Signal was -53 to -71 dBm at short range. **Antennas:** per-chain readings from `/proc/net/rtl88x2ce/wlan0/rx_signal` (2026-10-04, one antenna fitted outside the metal chassis): chain 0 -68 dBm / SNR 20 dB, chain 1 -55 dBm / SNR 29-32 dB, a steady 13 dB imbalance. **Confirmed 2026-10-04 by DoanQuocKien: antenna 0 is missing** (chain 0 is the weak one). A bare port still read -68 dBm / SNR 20 dB, so a 13 dB gap is what an empty port looks like here. Replacement: one 2.4G/5G dual-band SMA antenna + IPEX-to-SMA pigtail, see `docs/Hardware.md`; professor to be asked first. |
| Gamepad / audio | No gamepad receiver was plugged in at this check (input devices: only `gpio-keys`; audio: HDMI and the on-board codec). The pad was identified on 2026-10-06 as `/dev/input/js0` (see the e-stop section below). No speaker: audio plays on the laptop since 2026-10-26. |
| **Disk** | Root was 24 GB, 94 % full (1.6 GB free) with 36 GB unallocated after it. **Grown to the whole 58 GB card on 2026-10-16 (34 GB free)**: partition and filesystem repaired and resized, see the SD-card section at the end. |

**Best network setup so far (2026-10-06, `reports/DoanQuocKien/week-01/link_test_2026-10-04.txt` section J):** the *laptop's own* Windows hotspot, robot about 1 m away at -45 dBm, both antenna chains strong (-42/-47 dBm), Wi-Fi power save OFF. The hotspot ran on 5 GHz channel 149, the same channel as the laptop's own school Wi-Fi connection (non-DFS), so one radio could serve both. Result: synthetic video 0 % loss, **p95 22 ms, max 63 ms**; UDP 6 Mbit/s 0 % loss; TCP 16.8 Mbit/s with silences under 190 ms; no hotspot restarts in 3 minutes. The earlier laptop-hotspot failures happened with the hotspot on 2.4 GHz while the laptop client sat on a 5 GHz DFS channel (60 / 112), with power save on and an antenna missing. Conditions to reproduce: hotspot band Auto or 5 GHz, laptop client on a non-DFS channel, power save off, robot close, both antennas fitted.

**Default routine for the laptop hotspot (no phone, no extra hardware; 2026-10-06 night):**
1. Set the hotspot band to **2.4 GHz** (Settings > Network & internet > Mobile hotspot > Edit). The robot's Wi-Fi is in the generic 'world' regulatory mode and refused to join while the hotspot was on 'Auto' with the laptop on a radar-sensitive 5 GHz channel (60). The 5 GHz hotspot only worked when the laptop's own Wi-Fi was on a normal channel (36, 149, 161).
2. Switch the robot on and wait 1-2 minutes; then `ping` it and run `python -m tools.jetbot_status <ip>` (the address was 192.168.137.62 each time on the laptop hotspot).
3. Measured on this setup (laptop client on 5 GHz channel 60, hotspot on 2.4 GHz, robot about 1 m away): 0 % loss everywhere, TCP 91 Mbit/s, real camera 20.0 fps with 0 of 1200 frames missing, **p95 latency 53 ms** (target 50 ms), worst 127 ms. The tail comes from the laptop's radio time-slicing between its own Wi-Fi and the hotspot; with both on one channel p95 was about 21 ms. Distance and far corners are untested.
4. Ways to remove the tail without the phone: disconnect the laptop's own Wi-Fi during robot sessions (Windows may then refuse to keep the hotspot on), or give the laptop internet over an Ethernet cable ($2-3) so the Wi-Fi radio serves only the robot.
5. Keep a fallback for demo day: phone hotspot (same name and password) or Ethernet.

## Open questions

- ~~Which `jetbot` version and motor driver does the kit's SD image actually use?~~ Answered above: jetbot 0.4.3 in Docker, motor driver at 0x60.
- ~~What does upstream `zmq_camera.py` do?~~ Not needed: `jetson/camera_pub.py` is our own publisher and upstream's camera classes are not used.
- ~~Does `nvarguscamerasrc` give us 640x480 at 20+ fps on this image, or must we capture larger and downscale?~~ Answered 2026-10-06: sensor mode 3 (1640x1232) is captured and scaled to 640x480, 20.0 fps (Camera row above).

## Gamepad dead-man switch and emergency stop (`jetson/estop.py`)

- **Pad:** "TGZ Controller" (DragonRise, USB receiver) at `/dev/input/js0`, readable by any user. The receiver re-enumerates when the pad pairs (USB id 0079:0126 then 0079:181c), so the daemon rescans every second. Buttons (recording 2026-10-06): Select = 10, Start = 11, **R1 = 7 (dead-man)**, face buttons 4/0/3/1, L1 = 6, L2/R2 = 8/9 (also analog axes 5/4), D-pad = axes 7 (up/down) and 6 (left/right), left stick = axes 2 and 3, button 14 unknown.
- **Behaviour (fail-safe):** the robot may move **only while R1 is held AND the e-stop is armed**. It starts hard-stopped; **hold Start for 1.5 s to arm** (proves the pad is awake). Releasing R1 stops the robot (soft stop; holding R1 again resumes). **Any other button, losing the pad, or startup is a hard stop** that needs the Start key again. Every stop also cuts the PCA9685 motor driver over I2C (3-15 ms); resuming first zeroes every output so nothing restarts at an old speed.
- **Why a dead-man:** the pad sleeps when idle and the receiver keeps streaming 'nothing pressed' (about 121 reports/s) either way, so silence cannot reveal a dead pad. Measured: switching the pad off while R1 is held makes the receiver report a release, so a dying pad stops the robot. Not measured: flat batteries or out of range (the receiver might freeze on the last state). If the robot does not respond, wake the pad with a button press (the first press may only wake it).
- **Interlock:** `estop.py` writes `ESTOP` (latch, present whenever motion is NOT allowed) and `ESTOP_ALIVE` (heartbeat, twice a second: a `time.monotonic()` stamp written atomically, because the Jetson has no RTC and a wall-clock step could make a dead e-stop look alive; deploy `estop.py` and `robot_udp.py` together, an old e-stop with a new `robot_udp.py` reads as engaged) into `/home/jetbot/sentry`. `robot_udp.py` treats the latch **or a missing/stale heartbeat** as stopped, so it never drives without the e-stop program running. `--no-estop` exists only for dry-run development.
- **Run (host, needs root for the motor cut):** `sudo nohup python3 /home/jetbot/sentry/jetson/estop.py > /home/jetbot/sentry/estop.log 2>&1 &`, then start `robot_udp.py` in the container. First tests: add `--no-motor-cut` to `estop.py`.
- **Tested 2026-10-06 on the real robot, wheels off the ground, speed capped at 0.3** (`reports/DoanQuocKien/week-01/estop_deadman_2026-10-06.txt`): nothing moves until armed; R1 alone does nothing before arming; hold R1 moves, release stops (cut 3-15 ms, main program's own stop 25-95 ms later); another button hard-stops and R1 then does nothing until re-armed; **with `robot_udp.py` frozen (SIGSTOP on the real python process) releasing R1 still stops the wheels at once**, so a hung main program cannot keep the motors running; the main program refuses to drive without the e-stop heartbeat. Unit tests in `tests/test_estop.py`, `tests/test_controller.py` and `tests/test_systemd_units.py` cover the logic and the boot unit's arming rule. A first freeze test was invalid (it froze the `sh -c` wrapper); the evidence file explains how it was caught.
- **NOT yet tested:** exact pad-off delay (the pad/receiver link timeout before it reports the release; needs a high-speed video); a dead battery or out-of-range pad. **Tested at boot (2026-10-16):** after cold boots `sentry-estop`, `sentry-camera` and `sentry-control` come up active and the e-stop latch is present (motion not allowed until armed with Start 1.5 s); observed, no recording kept. First floor drive: 2026-10-11, see the low-speed section below.
- **Other safety layers (not pad-dependent):** the laptop stopping its command stream stops the robot within 0.3 s (watchdog), and the robot's power switch. Keep the switch within reach during tests.

## Network exposure (2026-10-11 audit)

- `robot_udp.py` obeys one sender at a time (the first laptop; another host is ignored until it has been quiet for 1 s), refuses seq jumps of more than 3000 while a stream is live, and logs `packets received=.. accepted=.. stale=.. foreign=.. malformed=..` every 10 s while packets arrive (use these counters for the control-link packet-loss test). `--allow-ip` and the signed packets (`--key-file`, 2026-11-15, `docs/Setup.md`) are the stronger restrictions.
- The laptop SSH tools (`jetbot_status`, `calibrate_motion`) pin the robot's host key on first use (`data/jetbot_host_key`), take the password from `--password`, `JETBOT_PASSWORD` or a prompt, and pass it to `sudo` on stdin.
- Not changed: Jupyter on port 8888 with the image's default password, the camera PUB on port 5555 and the ESP32 streams are open to anyone on the hotspot. Keep the hotspot password strong and the hotspot private to the team.

## Battery (check it constantly)

- Read it with `python -m tools.jetbot_status <robot-ip>` at the start and end of every session and between long tests (it also shows Wi-Fi, both antenna paths, the driver's power-save state and the containers). Underlying read: `sudo i2cget -y 1 0x41 0x02 w`, byte-swapped, bits 15..3 at 4 mV per step (INA219).
- Assumes that INA219 measures the 3S Li-ion pack (12.6 V full). (The live tools refuse to start below 11.4 V: `--min-battery`, 2026-11-20; charge to >= 11.9 V before a filming session.) Our rule of thumb: **>= 11.1 V OK, 10.5-11.1 V LOW (charge soon), < 10.5 V CRITICAL (stop and charge)**. The percentage in the tool is only a rough linear guess between 9.9 and 12.6 V.
- Readings so far: 12.0 V on 2026-10-04 (about 80 %), 11.9-11.95 V on 2026-10-06 after about two hours of tests.
- Never run motor tests below the LOW threshold: under load the voltage sags and the Jetson can brown out and corrupt the SD card.
- **When the robot is not in use (waiting, being set up, a break, on the charger), put it in power-saver mode:** `sudo nvpmodel -m 1` (5 W mode, 2 CPU cores) on the robot, and `sudo nvpmodel -m 0` (MAXN, the default and what all our measurements use) before a run. `sudo nvpmodel -q` shows the current mode. Reason: a session spent hours powered on between runs and the pack drains while the robot only waits (idle board about 2.5 W; with the on-robot models it was 4.6-5.8 W, `docs/Edge Deployment.md`). The saving of 5 W mode is **not measured on our kit yet** (note it with the voltage next time). Also shut down with `sudo shutdown now` if the break is long, and never pull the SD card without it. Noted 2026-10-18 (DQK); on 2026-10-18 the robot was found in MAXN.

## Return checklist (the robot is school property; undo what we changed before handing it back)

| Change we made | How to undo |
| :-- | :-- |
| **Camera module (IMX219-160 on the JetBot)**: the flat-cable (FPC, 15-pin) socket tore off the camera board, found on 2026-11-05 (cause not established; the MPU6050 installation of 2026-11-01 and the handling around it are a guess). Boot log: `imx219 7-0010 / 8-0010 probe failed (-121)`, no `/dev/video0`, `sentry-camera` shows `No cameras available` | Tell the supervisor. Repair (resolder the socket after a pad continuity test) or replace the module BEFORE the robot goes back; keep the original board and the detached socket. If a replacement is fitted, write down date, model and where it came from, return the original with it, and redo `calib/camera.json` (fisheye calibration) and `tools.self_pose`. Fill in the repair date and who did it here. **Repaired 2026-11-05: the original socket was resoldered and remounted by a repair shop (free, same day); no replacement module, `calib/camera.json` still valid. Verified: `imx219 7-0010` bound, `/dev/video0`, about 18.6 fps. `tools.self_pose` has been rerun in the sessions since (`calib/camera_pose_self_1106_1.json` onward) and the supervisor was told of the damage and repair (DQK, by 2026-11-14). Still: keep the robot from knocks and cable flex.** |
| Wi-Fi profile `DoanQuocKien` added on the SD card (`/etc/NetworkManager/system-connections/DoanQuocKien`, contains the hotspot password) | `sudo rm` that file. The original `Deco_One` profiles were left untouched. A backup of the original folder is in `C:\Users\admin\jetbot_card_backup` on the laptop |
| **MPU6050 IMU** attached to the robot by DQK on 2026-11-01, postponed as faulty the same day, dropped 2026-11-26; it is on the OLD robot, which goes back to the school, so remove it before then (I2C address 0x68; record here how it is wired and mounted: Jetson header pins, where it is fixed) | Unwire and remove it, and remove its mounting (tape, screws, standoffs) so the robot is as received. Fill in the wiring/mounting line when it is checked out. |
| Our code in `/home/jetbot/sentry/` (some `__pycache__` folders are owned by root) | `sudo rm -rf /home/jetbot/sentry` |
| 2026-12-10 session: new robot code deployed (backup of the old code in `/home/jetbot/sentry/backup_1210_pre`, inside the folder above), temporary files `/tmp/ina.sh`, `/tmp/ina.log` and the bench logs under `/tmp`, power mode left at 5 W (`nvpmodel -m 1`; MAXN `-m 0` was used only for benches). The `min_pwm` probe writes `calib/motion.json` and restores it afterwards | nothing extra: `sudo rm -rf /home/jetbot/sentry` covers the code and backup; `/tmp` clears on reboot; `sudo nvpmodel -m 1` if the mode was left at MAXN |
| `/home/jetbot/sentry/` also holds `ESTOP`, `ESTOP_ALIVE`, `estop.log` while the e-stop runs. **systemd units** (`jetson/systemd/`, installed 2026-10-11 or later): `/etc/systemd/system/sentry-estop.service`, `sentry-camera.service`, optionally `sentry-control.service` and `/etc/default/sentry-control`; since 2026-11-15 `install.sh` also writes `/etc/logrotate.d/sentry`, and a control key may be in `/home/jetbot/sentry/control.key` | **Return checklist:** `sudo systemctl disable --now sentry-estop sentry-camera sentry-control; sudo rm -f /etc/systemd/system/sentry-*.service /etc/default/sentry-control /etc/logrotate.d/sentry; sudo systemctl daemon-reload`, then `sudo rm -rf /home/jetbot/sentry` (removes everything) |
| Wi-Fi power save: permanent fix file `/etc/modprobe.d/8822ce-sentry.conf` (2026-10-06) | `sudo rm /etc/modprobe.d/8822ce-sentry.conf` and reboot restores the driver default |
| Boot logger (2026-11-23, diagnostic): `sentry-bootlog.service` in `/etc/systemd/system/` and `/home/jetbot/sentry/bootlog.log` | `sudo systemctl disable --now sentry-bootlog && sudo rm /etc/systemd/system/sentry-bootlog.service /home/jetbot/sentry/bootlog.log` |
| Docker containers `jetbot_jupyter` / `jetbot_display` | Not modified; our scripts only ran inside the jupyter container and are stopped |
| 2026-11-20 classroom session (find-door, handshake, pursuit) | No file on the robot was changed; the ESP32 tower is a separate device in front of the robot. The robot was switched off after the last run (battery 11.56 V) and charged; nothing to undo |
| Antenna 0 missing (not caused by us as far as we know) | Tell the professor; replacement is cheap |
| On the laptop: usbipd-win installed and the card reader shared (busid 1-3) | Optional: `usbipd unbind --busid 1-3`, uninstall usbipd-win |
| SD card filesystem had minor inconsistencies from power-offs by the switch | Prefer a clean shutdown (`sudo shutdown -h now` over SSH) before cutting power |
| 2026-10-30 classroom session (checked at the end): nothing new was installed on the robot's SD card; the robot only wrote run logs under `/home/jetbot/sentry/` (removed by the `rm -rf` row above). The hotspot subnet was 192.168.221.x (robot .160, ESP32 .9): the `DoanQuocKien` profile above is the one in use. Battery ended near 11.2 V (partly charged, no charger in the room): charge it before handing it back | Charge to full; clean shutdown with `sudo shutdown -h now` over SSH. Laptop-side files of this session (provisional `calib/motion_session_1030_provisional.json`, run data, backups in `D:\CS532\classroom_1030_backup`) are not on the robot |

## Low-speed motor behaviour (measured 2026-10-11, cafe floor, level, battery about 12.1 V)

- At a motor value of **0.09** (`send_cmd --v 0.3` with `--max-speed 0.3`) the robot veered left: static friction makes the two motors start at slightly different values. At **0.12, 0.15, 0.18, 0.21 and 0.30** it drove straight (4 runs of 4 s at 0.15-0.21, 1 s at 0.12, several at 0.30; operator's observation, not measured with a tape).
- So the drift is a low-speed effect, not a constant left/right bias: no trim knob was added. `/home/jetbot/sentry/calib/motion.json` on the robot now holds `{"min_pwm": 0.12}` (anything below 0.12 becomes a clean stop; `robot_udp.py` was restarted to read it). The proper measurement of `min_pwm`, `k` and drift stays in Week 2 (`tools/calibrate_motion.py`), also on the classroom floor. **Update 2026-10-12:** the motion runs on the cafe floor (v = 1.0, cap 0.3) measured a right drift of 0.19 rad/m (0.3-0.5 m sideways over 2 m), so an optional `trim` now exists: key `trim` (default 0, within +-0.2) in `motion.json`, applied by `robot_udp.py` as `left *= 1 - trim, right *= 1 + trim` (`common.mixing.apply_trim`, the speed cap still holds). `python -m tools.calibrate_motion fit --apply-trim` adds the suggested increment; use it only after the drift repeats on the classroom floor and at other speeds (the 2026-10-11 observation suggests it may depend on speed and floor), and repeat the straight runs afterwards to see the drift fall.
- Consequence for planning: with `--max-speed 0.3` and `min_pwm` 0.12 every command below `v` = 0.4 is a clean stop (0.4 x 0.3 = 0.12), so the usable range is `v` 0.4 to 1.0. The pursuit HOLD logic (target slower than 0.1 m/s) must send exactly 0 translation, which fits this.
- Test procedure used: arm by holding Start 1.5 s (the default of `estop.py`; `--arm-buttons` / `--arm-hold` change it), run a command script on the laptop, hold R1 for the whole run. Commands are only applied while R1 is held.

## SD card incident and root grow (2026-10-16)

- **What happened:** the card was taken out twice without `sudo shutdown now`, so the journal was left unreplayed (`needs_recovery`). A repair attempted from the laptop through a USB card reader and `usbipd` ran at only 3.5 MB/s and silently **dropped some writes** (the same 81 fixes were "applied" in three rounds and never stuck; write tests beyond the filesystem read back the old data). On the robot's own SD interface the same card writes at 68 MB/s with correct read-back: the card is fine, **that USB reader / `usbipd` path is not safe for writes**.
- **Result:** the filesystem was repaired (`e2fsck -fy`, mostly regenerable caches: the GPU JIT cache and a pip cache in the container layer), the partition was grown to the whole 58 GB card from the laptop, and `resize2fs` finished online on the robot: **58 GB, 34 GB free** (was 24 GB, 1.5 GB free).
- **Rules:** shut down with `sudo shutdown now` and wait for the lights to go out before removing the card or the power; do not repair or write the card through the laptop reader; read-only inspection (`debugfs`, `dumpe2fs`, `e2fsck -n`) is fine. A second card flashed from the same JetBot image showed far more filesystem errors (check before use, re-flash with verification).
- **Edge deployment results** (TensorRT engines, bench, parity): `docs/Edge Deployment.md`.

## Camera pose at the start of every session (decided 2026-11-27, confirmed 2026-12-02)

- Run `python -m tools.sentry_ui` (key T), register the four tower faces (ids 10-13, tower level with the robot, on a desk or the floor); it writes `calib/camera_pose_tower_<date>_<n>.json` (pitch with H fixed at 0.100 m; roll not measured, stored 0.0). Pass that file to `--camera-pose` of `tools.pursue_live`, `tools.deploy_live` and the other tools. `tools.self_pose` with a board is no longer the default.
- The board-based `tools.motion_check` fit stays stopped (2026-11-23); see carry-over C5 in `docs/Implementation Plan.md`.

## Notice for the supervisor (draft of 2026-11-23, NOT sent yet; the robot is school property)

> Hello, a few things about the JetBot we borrowed. (1) On 2026-11-23 the camera gave no images when plugged into the Jetson's CAM0 connector (also after reseating it and rebooting). The same camera works on the CAM1 connector, so we use that one; we do not know whether the CAM0 connector or the cable end is damaged. (2) The camera board's flat-cable socket tore off on 2026-11-05 (details in the return checklist above). (3) The robot rebooted by itself several times on 2026-11-23, with no motor running; the 6-pin cable and the battery voltage tested fine, and we are logging it to find the cause. We list all of this in our return checklist and will hand the robot back in working order, or tell you what is broken. Please tell us if you want to inspect it.
