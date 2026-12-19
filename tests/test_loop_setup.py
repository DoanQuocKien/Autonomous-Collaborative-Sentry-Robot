import json
import os

from tools import loop_setup as S


def mk(root, rel, text="x"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def demo_tree(root, pose_day="1219"):
    mk(root, "calib/camera_pose_tower_%s_1.json" % pose_day, json.dumps({"pitch_down_deg": -9.87}))
    mk(root, S.ENTRANCE + "/entrance.json", json.dumps({"ref_range_m": 1.96}))
    for i in range(S.MIN_SWEEP):
        mk(root, S.HANDSHAKE_DEMO + "/sweep/s%d.jpg" % i)
    mk(root, S.WHITELIST + "/P01.npz")
    mk(root, S.WHITELIST + "/P02.npz")
    mk(root, S.GALLERIES + "/KR.npz")


def test_demo_set_all_found(tmp_path):
    demo_tree(tmp_path)
    items, chosen = S.scan(tmp_path, "KR", today="1219")
    d = {i["key"]: i for i in items}
    assert chosen == dict(pose="calib/camera_pose_tower_1219_1.json", handshake=S.HANDSHAKE_DEMO)
    assert d["tilt"]["ok"] and "-9.87" in d["tilt"]["detail"] and "today" in d["tilt"]["detail"]
    assert "P01=DQK" in d["faces"]["detail"] and d["gallery"]["ok"] and d["entrance"]["ok"] and "1.96" in d["entrance"]["detail"]
    assert not d["door_view"]["ok"] and "DEMO" in d["door_view"]["detail"]     # demo, not registered today


def test_old_pose_is_flagged_and_missing_things_are_red(tmp_path):
    items, chosen = S.scan(tmp_path, "KR", today="1219")
    assert chosen["pose"] is None and not any(i["ok"] for i in items)
    demo_tree(tmp_path, pose_day="1215")
    d = {i["key"]: i for i in S.scan(tmp_path, "KR", today="1219")[0]}
    assert not d["tilt"]["ok"] and "DEMO" in d["tilt"]["detail"]


def test_newest_pose_wins_and_today_handshake_replaces_demo(tmp_path):
    demo_tree(tmp_path)
    old = mk(tmp_path, "calib/camera_pose_tower_1210_1.json", "{}")
    os.utime(old, (1, 1))
    assert S.newest_pose(tmp_path).name == "camera_pose_tower_1219_1.json"
    for i in range(S.MIN_SWEEP):
        mk(tmp_path, "data/handshake/class_door_1219/sweep/s%d.jpg" % i)
    assert S.handshake_dir(tmp_path, "1219") == "data/handshake/class_door_1219"
    assert S.handshake_dir(tmp_path, "1220") == S.HANDSHAKE_DEMO
    assert S.sweep_cmd("py", S.sweep_name("1219"))[-1] == "class_door_1219" and "--mode" in S.tilt_cmd("py", "")
