# Robot -> laptop uplink diagnosis, 2026-12-09

Setup: phone hotspot `DoanQuocKien`, 2.4 GHz channel 6 (2437 MHz), HT20. Robot 10.241.206.232 (rtl8822ce, rssi -20 to -40 dBm during the session, so something moved), laptop 10.241.206.215 (Realtek RTL8852BE, 802.11n, rssi -33 to -47 dBm, 144.4 Mbit/s rates), phone gateway 10.241.206.144. No motor command was sent. Robot time 08:20-08:55 PST (laptop 23:20-23:55).

## Result in one line
The robot is not the bottleneck. The slow leg is **phone -> laptop** (laptop receive). It caps at about 1-1.6 Mbit/s whatever the source (robot or internet), while laptop -> phone -> robot carries 8 Mbit/s with 0.3 % loss. The 12 Mbit/s target was not reached: nothing I am allowed to change on the robot or the laptop fixed it. The next steps below need the user.

## Evidence (proven)
| Test (3 x 1 MB TCP unless stated; ping = laptop -> robot ICMP during the test) | Result |
|---|---|
| robot -> laptop TCP, baseline | 30 / 63 / 160 KB/s, median 63; ping median 1234 ms, p90 1916 ms |
| robot -> laptop TCP, baseline repeat | 56 / 38 / 56, median 56; ping p90 1765 ms |
| laptop -> robot TCP, same session | 1568 / 1868 / 1728 KB/s, median 1728 |
| same internet file (ports.ubuntu.com Packages.gz, 1.28 MB): robot download | 392 and 460 KB/s |
| same file, laptop download (run before and after the robot run) | 58 and 49 KB/s |
| laptop internet download (speed.cloudflare.com, 4 MB, 40 s cap) | 15 and 36 KB/s |
| UDP robot -> laptop, offered 0.5 / 2 / 8 Mbit/s (4 s each) | loss 0 % / 14.3 % / 53.1 %; delivered at most ~1.6 Mbit/s |
| UDP laptop -> robot, offered 0.5 / 2 / 8 Mbit/s | loss 0 % / 0 % / 0.3 % |
| robot MAC counters during the 8 Mbit/s UDP blast | `/proc/net/rtl88x2ce/wlan0/tx_stat`: 3244 frames, 3244 success, 0 failure (phone acknowledged every frame); qdisc dropped 0; wlan0 tx_dropped 0 |

So the robot hands every frame to the phone; frames are then lost or queued between the phone and the laptop. The internet comparison rules out the robot: the same phone delivers ~8x faster to the robot than to the laptop. The ping p90 of 1.7-1.9 s comes from queueing on that phone -> laptop leg (the ICMP replies wait behind the video/TCP data).

## Ruled out (measured)
- Robot application code: raw sockets show the same ceiling. The robot sends 0 B/s when nobody subscribes.
- Robot Wi-Fi power saving: driver `ps_info` = NO IPS / NO LPS (`/etc/modprobe.d/8822ce-sentry.conf`: `rtw_power_mgnt=0 rtw_ips_mode=0`, `/sys/module/rtl8822ce/parameters/rtw_power_mgnt` = 0). `iw get power_save: on` is cosmetic for this vendor driver.
- Robot shaping/firewall: qdisc = mq + pfifo_fast, 0 drops; iptables only has Docker's default chains (mangle empty); sysctl normal (cubic, tcp_wmem 4096/16384/4194304, tcp_limit_output_bytes 262144, ecn 2, window scaling 1). MTU 1500. Container uses host networking.
- Robot Bluetooth coexistence: BT on (hci0 UP), but no BT device connected (`hcitool con` empty, coex `BT status = non-connected-idle`). The e-stop gamepad "TGZ Controller" is **USB** (usb-70090000.xusb-2.2), not Bluetooth. During traffic the coex engine reports `TDMA-Off`, table 1 (0x55555555), so Wi-Fi owns the antenna. BT on the robot was therefore not switched off.
- Robot CPU: 5 W mode, 2 cores, camera_pub 28 % CPU. Not the cause, because the robot answers at full rate in the other direction and its radio reports no failures.
- Laptop Bluetooth: radio toggled with the user-level Windows radio API (A/B/A/B): BT On 39 and 39 KB/s, BT Off 47 and 43 KB/s; ping p90 about 1.7-1.9 s in all four. No effect. (Paired "M8" audio device: not connected.)
- Laptop Wi-Fi power saving: on AC (BatteryStatus 2), Balanced plan, wireless setting AC = Maximum Performance. A 300 packet/s laptop transmit keep-alive during the test did not change the result (53 KB/s, ping p90 1361 ms), so the laptop dozing between packets is unlikely.
- Laptop background traffic: 571 B/s RX when idle. TCP auto-tuning normal, no third-party NDIS filter on the Wi-Fi adapter. Adapter counters: 0 receive errors / 0 discards. ARP shows only the phone and the robot on the hotspot.

## Not proven (suspects for the phone -> laptop leg)
1. **The Philips 2.4 GHz wireless keyboard/mouse receiver** plugged into the laptop (USB VID_3151 PID_3020, present since boot, first installed 2026-09-14). It shares the 2.4 GHz band right next to the laptop's antennas, and this kind of interference hurts receive, not transmit, which fits the data. Not tested: unplugging it needs the user.
2. **The laptop's receive chain or position**: the RSSI is good, but loss rises with rate, which fits a decode problem (one antenna path, orientation, lid angle) rather than weak signal. One unexplained burst at the start of the first laptop-BT-off run gave 626 and 762 KB/s robot -> laptop, at the same time as the robot rssi moved from -31 to -20 dBm. So the leg can do ~6 Mbit/s at times: placement or interference, not a fixed setting.
3. **A Windows change since 12-05**: cumulative update KB5135566 (26300.10248) installed today, and the laptop booted at 20:04 local. The Wi-Fi driver is unchanged (6001.15.123.354, dated 2025-10-13, installed 2026-09-16). Link to the slowdown not shown.
4. **The phone's rate control for this one client**: cannot be measured without a third client.

## Changes made and reverted
- Laptop Bluetooth radio: On -> Off -> On -> Off -> On (final state **On**, checked).
- Robot: temporary test servers `/tmp/uplink_srv.py` (TCP 5571/5572) and `/tmp/udp_srv.py` (UDP 5573) in `jetbot_jupyter`. Killed and deleted on the host and in the container. `sentry-camera`, `sentry-control`, `sentry-estop` were never stopped and are `active`.
- Nothing was made persistent. No robot or laptop setting was changed.

## Next steps (only the user can do these). Re-test each with the same script and compare to the baseline: robot -> laptop median 56-63 KB/s, ping p90 1.8-1.9 s
1. Unplug the Philips USB receiver (use the built-in touchpad and keyboard), then re-run. If it helps, keep it unplugged in robot sessions or move it to a USB extension cable away from the laptop.
2. Put the phone 1-2 m from the laptop with nothing in between, laptop lid upright, and re-run.
3. Structural fix with prior evidence: let the **laptop host the hotspot** (Windows Mobile hotspot, 2.4 GHz, same SSID/password), so robot -> laptop is one hop and the phone is not in the path. `docs/JetBot Notes.md` lines 74-78 measured 91 Mbit/s TCP and 20.0 fps with 0 lost frames on 2026-10-06. Optional: phone internet to the laptop over USB tethering.
4. Admin, Device Manager > RTL8852BE > Advanced, one at a time, recording each old value: "Leisure Power Save" Auto -> Disabled, "Multi-Channel Concurrent" Enabled -> Disabled. Revert any change that does not help.
5. Proposed persistent change: **none on the robot.** Its existing `/etc/modprobe.d/8822ce-sentry.conf` is correct and the radio works.

Test scripts (scratchpad, may be cleared): `tput.py` (3 x 1 MB TCP + concurrent ping), `uplink_srv.py`, `udp_srv.py` / `udp_cli.py` (UDP rate sweep), `radio.ps1` (laptop BT radio toggle without admin) in `C:\Users\admin\AppData\Local\Temp\claude\s\626197433697\scratchpad\`.
