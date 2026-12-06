import json

import pytest

from tools.audit_pursuit_range import audit


def test_range_sources_are_time_weighted_and_unobserved_gaps_are_excluded(tmp_path):
    path = tmp_path/'log.csv'
    path.write_text('t,dist_m,forward_m,range_src,feet_cut,foot_forward_m\n'
        '0,1.2,1.2,,0,\n0.1,1.6,1.5,trunk,1,1.0\n0.2,,,,,\n5,,,,,\n')
    (tmp_path/'summary.json').write_text(json.dumps(dict(range_source='foot', pitch_down_deg=-8)))
    report = audit(path)
    assert report['range_time_by_source_s'] == pytest.approx({'foot':.1, 'trunk':.1})
    assert report['unobserved_s'] == pytest.approx(4.8)
    assert report['in_band_fraction_of_run'] == pytest.approx(.02)
    assert report['foot_trunk_median_abs_difference_m'] == .5
    assert report['range_accuracy_measured'] is False
