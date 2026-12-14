"""Face-at-door recipe (agent F 2026-12-14): synthetic enrolment, EntryDecider, and that the defaults stay legacy."""
import numpy as np
import pytest

from sentry.config import load
from sentry.perception import face as F
from sentry.perception.face_aug import PER_CROP, augment, synthetic_gallery
from tools.ident_f_aug import augment as tools_augment


def crop(seed=0):
    return (np.random.default_rng(seed).random((112, 112, 3)) * 255).astype(np.uint8)


def test_synthetic_gallery_count_determinism_and_matches_research_code():
    emb = lambda cs: np.stack([np.resize(np.asarray(c, np.float32).ravel()[:512], 512) for c in cs])
    a, b = synthetic_gallery([crop(1), crop(2)], emb), synthetic_gallery([crop(1), crop(2)], emb)
    assert a.shape == (2 * PER_CROP, 512) and PER_CROP == 33 and np.array_equal(a, b)
    ours = augment(crop(3), np.random.default_rng(1214)); ref = tools_augment(crop(3), np.random.default_rng(1214))
    assert [n for n, _ in ours] == [n for n, _ in ref] and all(np.array_equal(x, y) for (_, x), (_, y) in zip(ours, ref))


def test_entry_decider_first_n_top3_mean_and_late_spike():
    d = F.EntryDecider(6, 3)
    genuine = [{"A": s, "B": 0.1} for s in (0.30, 0.55, 0.60, 0.58, 0.20, 0.57)]
    assert [d.add(f) for f in genuine] == [False] * 5 + [True]
    who, score, ok = d.result(0.416)
    assert (who, ok) == ("A", True) and score == pytest.approx((0.60 + 0.58 + 0.57) / 3)
    # an impostor: low scores for the first 6 faces, a spike only later in the walk-in must not accept
    d = F.EntryDecider(6, 3)
    for s in (0.10, 0.12, 0.15, 0.20, 0.18, 0.25, 0.9, 0.9, 0.9):
        d.add({"A": s})
    assert d.full and len(d.frames) == 6 and d.result(0.416)[2] is False
    assert F.EntryDecider().result(0.4) == (None, -1.0, False)
    with pytest.raises(ValueError):
        F.EntryDecider(2, 3)


def test_person_scores_and_legacy_whitelist_limit(tmp_path):
    rng = np.random.default_rng(0)
    v = rng.normal(size=(165, 512)).astype(np.float32)
    ver = F.FaceVerifier({"A": v[:5], "B": v[5:]}, 0.38)
    s = ver.person_scores(v[7])
    assert s["B"] == pytest.approx(1.0, abs=1e-5) and s["A"] < 0.5 and ver.verify(v[7])[0] == "B"
    np.savez(tmp_path / "A.npz", embeddings=v)
    with pytest.raises(ValueError):
        F.load_whitelist(tmp_path)                       # legacy path: 3..5 vectors only
    assert len(F.load_whitelist(tmp_path, many=True)["A"]) == 165


def test_defaults_unchanged():
    cfg = load()
    assert cfg["face"]["model"] == "buffalo_s" and cfg["face"]["synthetic_enrol"] is False and cfg["face"]["decision_frames"] == 0
    assert F.face_threshold("buffalo_s", False, cfg) == cfg["thresholds"]["whitelist_cosine"] == 0.38
    assert F.face_threshold("adaface_ir50", True, cfg) == 0.416
    from tools.monitor_door import face_options
    assert face_options(cfg) == ("buffalo_s", False, 0)
    assert F.read_whitelist_meta(".") == dict(model="buffalo_s", synthetic=False)    # no _model.json = legacy folder


def test_door_monitor_decides_on_first_n_faces_and_logs_timing():
    from tests.test_phase2_live import Appearance, Faces, Tracker, face, vector
    from sentry.app.phase2_live import DoorMonitor, DoorSettings
    from sentry.app.phase2_pipeline import Phase2Pipeline

    def run(decision_frames, indices):
        rows, faces = [], Faces()
        mon = DoorMonitor(Tracker(), faces, Phase2Pipeline(F.FaceVerifier({"known": [vector(0)]}), Appearance()),
                          DoorSettings(min_sharpness=0), rows.append, decision_frames=decision_frames)
        image = np.random.default_rng(2).integers(0, 255, (180, 240, 3), np.uint8)
        for k, idx in enumerate(indices):
            faces.faces = [face(idx)]
            mon.process(image, k * .2, k)
        return rows

    # six faces of an impostor (index 1), then the known face for the rest of the walk-in: decided on the first 6
    rows = run(6, [1] * 6 + [0] * 6)
    assert len(rows) == 1 and rows[0]["decision"] == "queued" and rows[0]["end_trigger"] == "decision_frames"
    assert rows[0]["decision_faces_used"] == 6 and len(rows[0]["decision_frame_scores"]) == 6
    assert rows[0]["decision_latency_from_first_face_s"] == pytest.approx(1.0)
    assert run(6, [0] * 6)[0]["decision"] == "authorized"
