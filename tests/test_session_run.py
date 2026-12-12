import json
import sys

import pytest

from tools import session_run


def test_newest_summary_picks_the_latest_run_of_a_label(tmp_path):
    for n, ok in ((1, False), (2, True)):
        d = tmp_path / ("take_a_%d" % n)
        d.mkdir()
        (d / "summary.json").write_text(json.dumps({"success": ok}))
        import os, time
        os.utime(d, (time.time() + n, time.time() + n))
    assert session_run.newest_summary(tmp_path, "take_a")["success"] is True
    assert session_run.newest_summary(tmp_path, "other") is None


@pytest.mark.parametrize('new_results', [[], [False], [True, True]])
def test_session_never_uses_old_or_ambiguous_success(monkeypatch, tmp_path, new_results):
    monkeypatch.chdir(tmp_path)
    old = tmp_path / 'data/deploy/take_a_1'
    old.mkdir(parents=True)
    (old / 'summary.json').write_text(json.dumps({'success': True}))
    calls = []

    def call(command):
        calls.append(command)
        for n, success in enumerate(new_results, 2):
            run = old.parent / ('take_a_' + str(n))
            run.mkdir()
            (run / 'summary.json').write_text(json.dumps({'success': success}))
        return 0

    monkeypatch.setattr(sys, 'argv', ['session_run', '--label', 'take', '--camera-pose', 'pose.json'])
    monkeypatch.setattr(session_run.subprocess, 'call', call)
    monkeypatch.setattr(session_run, 'wait_key', lambda prompt: 'p')
    with pytest.raises(SystemExit, match='did not reach STANDBY'):
        session_run.main()
    assert len(calls) == 1


@pytest.mark.parametrize('success', [False, True])
def test_session_uses_forwarded_output_and_label(monkeypatch, tmp_path, success):
    monkeypatch.chdir(tmp_path)
    output = tmp_path / 'custom-output'
    calls = []

    def call(command):
        calls.append(command)
        if len(calls) == 1:
            run = output / 'actual_1'
            run.mkdir(parents=True)
            (run / 'summary.json').write_text(json.dumps({'success': success}))
        return 0

    monkeypatch.setattr(sys, 'argv', ['session_run', '--label', 'take', '--camera-pose', 'pose.json',
                                    '--', '--out', str(output), '--label', 'actual'])
    monkeypatch.setattr(session_run.subprocess, 'call', call)
    monkeypatch.setattr(session_run, 'wait_key', lambda prompt: 'p')
    with pytest.raises(SystemExit) as exc:
        session_run.main()
    if success:
        assert exc.value.code == 0
        assert '--evade' not in calls[1]
    else:
        assert 'did not reach STANDBY' in str(exc.value)
    assert len(calls) == (2 if success else 1)


def test_session_forwards_evade_to_stage2_pursuit(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    calls = []

    def call(command):
        calls.append(command)
        if len(calls) == 1:
            run = tmp_path / 'data/deploy/take_a_1'
            run.mkdir(parents=True)
            (run / 'summary.json').write_text(json.dumps({'success': True}))
        return 0

    monkeypatch.setattr(sys, 'argv', ['session_run', '--label', 'take', '--camera-pose', 'pose.json', '--evade'])
    monkeypatch.setattr(session_run.subprocess, 'call', call)
    monkeypatch.setattr(session_run, 'wait_key', lambda prompt: 'p')
    with pytest.raises(SystemExit) as exc:
        session_run.main()
    assert exc.value.code == 0
    assert len(calls) == 2
    assert '--evade' in calls[1]


@pytest.mark.parametrize('tail,count', [([], 1), (['--', '--wait', '5'], 1), (['--', '--camera-pose', 'own.json'], 1)])
def test_stage1_gets_camera_pose_once(monkeypatch, tmp_path, tail, count):
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(sys, 'argv', ['session_run', '--label', 'take', '--camera-pose', 'pose.json', '--no-pursuit'] + tail)
    monkeypatch.setattr(session_run.subprocess, 'call', lambda c: calls.append(c) or 1)
    with pytest.raises(SystemExit):
        session_run.main()
    assert calls[0].count('--camera-pose') == count
    assert calls[0][calls[0].index('--camera-pose') + 1] == ('own.json' if 'own.json' in tail else 'pose.json')
