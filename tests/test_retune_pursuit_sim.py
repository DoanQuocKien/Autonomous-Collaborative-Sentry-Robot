"""T0 unit tests for `tools/retune_pursuit_sim.py` (Carry-over C7, Week 9, kouun-rokku)."""
import json
from tools.retune_pursuit_sim import main, run_c7_retune_study


def test_c7_pursuit_retune_replays_1116_and_1120_logs_legally_and_improves_tracking(tmp_path):
    report = run_c7_retune_study()
    assert report["t2_acceptance_claimed"] is False
    assert set(report["log_inputs"]) == {
        "pursuit_1116_1",
        "pursuit_1120_take3_b_1",
        "pursuit_1120_take3_b_2",
    }

    by_name = {c["name"]: c for c in report["candidates"]}
    base = by_name["baseline_config_toml"]
    retuned = by_name["retuned_kp2.4_vmax0.85_rev0.80"]

    # Every candidate across all 3 logs and the walk-hold-walk protocol must emit 0 illegal commands
    for cand in report["candidates"]:
        assert cand["walk_hold_walk_protocol"]["illegal_commands"] == 0
        assert cand["walk_hold_walk_protocol"]["hold_gates_met"] is True
        for log_res in cand["logs"].values():
            assert log_res["illegal_commands"] == 0

    # Retuned gains reduce MAE distance error and raise in-band fraction on both walk-hold-walk and 1116_1
    assert (
        retuned["walk_hold_walk_protocol"]["steady_in_band_fraction"]
        > base["walk_hold_walk_protocol"]["steady_in_band_fraction"]
    )
    assert (
        retuned["logs"]["pursuit_1116_1"]["in_band_of_tracked"]
        > base["logs"]["pursuit_1116_1"]["in_band_of_tracked"]
    )
    assert (
        retuned["logs"]["pursuit_1116_1"]["mae_distance_error_m"]
        < base["logs"]["pursuit_1116_1"]["mae_distance_error_m"]
    )

    out_path = tmp_path / "c7.json"
    assert main(["--out", str(out_path)]) == 0
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["recommended_candidate_for_hil_trial"]["name"] in by_name
