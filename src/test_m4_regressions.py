"""Run in the pinned SITL image: python src/test_m4_regressions.py."""
import unittest

from m4_analysis import ROOT, command_frame_metrics, kpi_split, load_sidecar, run
import m4_analysis
import numpy as np
from prototype_mission import range_shift, require_down_range, yaw_span


class M4Regression(unittest.TestCase):
    def test_transient_agl_underrun_is_not_full(self):
        self.assertEqual(kpi_split(30., .15, True, 'mission_px4_odometry',
                                   {'min': .995, 'median': 1.04, 'max': 1.06}), (True, False))

    def test_command_center_retains_takeoff_offset(self):
        base = ROOT / 'sim/evidence/m4_flight_logs/proto_20261209_181236'
        result = command_frame_metrics(base.with_suffix('.ulg'), load_sidecar(base.with_suffix('.json')))
        self.assertAlmostEqual(result['command_centre_gt_takeoff_offset_m'], .128604, places=5)
        self.assertGreaterEqual(result['hover_gt_max_vs_command_m'], .12860)

    def test_nonfinite_yaw_cannot_appear_stable(self):
        self.assertIsNone(yaw_span([(0., 0.), (1., float('nan')), (2., 0.)]))

    def test_gappy_or_stale_yaw_window_is_not_ready(self):
        self.assertIsNone(yaw_span([(0., 90.), (4., 90.), (8., 90.)], now=8.))
        samples = [(i / 10., 90.) for i in range(81)]
        self.assertEqual(yaw_span(samples, now=8.), 0.)
        self.assertIsNone(yaw_span(samples, now=9.))

    def test_range_guard_rejects_missing_stale_and_invalid(self):
        for readings in ([], [(1., .17)], [(2., None)]):
            with self.assertRaisesRegex(RuntimeError, 'downward range'):
                require_down_range(readings, 2.)
        self.assertEqual(require_down_range([(1.9, 1.02), (2., 1.03)], 2.), (2., 1.03))

    def test_range_anchor_rejects_implausible_offset(self):
        with self.assertRaisesRegex(RuntimeError, 'range anchor'):
            range_shift(.5, 1.2, 1.2)
        self.assertAlmostEqual(range_shift(1.13, 1.2, 1.2), -.07)

    def test_backdated_hover_marker_does_not_certify_30s(self):
        result = run('20261209_181236', 'gui', 10, 'formal-gui')
        self.assertGreaterEqual(result['hover_sim_s'], 30.)
        self.assertAlmostEqual(result['hover_timing']['first_phase_setpoint_to_end_sim_s'], 9.96)
        self.assertFalse(result['hover_30s_horizontal_demonstrated'])
        self.assertFalse(result['hover_30s_full_kpi_demonstrated'])

    def test_fresh_marker_positive_replay(self):
        result = run('20261209_185649', 'gui', 14, 'audit-pilot')
        self.assertTrue(result['hover_timing']['marker_valid'])
        self.assertGreaterEqual(result['hover_timing']['first_phase_setpoint_to_end_sim_s'], 30.)
        self.assertTrue(result['hover_30s_full_kpi_demonstrated'])
        self.assertTrue(result['square_command_4of4_verified'])
        self.assertTrue(result['landing']['land_detector_at_disarm'])

    def test_fusion_coverage_rejects_sparse_or_gappy_streams(self):
        for times in ([15.], [0., .1, 29.9, 30.], [.1, .2, .2, 30.]):
            with self.assertRaises(ValueError):
                m4_analysis.covered(np.array(times), 0., 30., .25)
        np.testing.assert_equal(m4_analysis.covered(np.arange(301) / 10., 0., 30., .25), slice(0, 301))

    def test_distinct_fused_observations_may_share_publication_stamp(self):
        base = ROOT / 'sim/evidence/m4_flight_logs/proto_20261209_181236'
        side = load_sidecar(base.with_suffix('.json'))
        ds = m4_analysis.topics(m4_analysis.open_ulog(base.with_suffix('.ulg')))
        gaps = m4_analysis.verified_phase(ds, side['t_hover_start_sim'], side['t_hover_end_sim'],
                                          side['hover_anchor_ned_m'])
        self.assertLessEqual(gaps['optical_flow'], .25)

    def test_gps_height_fusion_disqualifies_hover(self):
        base = ROOT / 'sim/evidence/m4_flight_logs/proto_20261209_185649'
        side = load_sidecar(base.with_suffix('.json'))
        ds = m4_analysis.topics(m4_analysis.open_ulog(base.with_suffix('.ulg')))
        # Modify only the in-memory test copy, not the original flight log.
        ds['estimator_status_flags']['cs_gps_hgt'] = np.ones_like(ds['estimator_status_flags']['timestamp'])
        with self.assertRaisesRegex(ValueError, 'cs_gps_hgt'):
            m4_analysis.verified_phase(ds, side['t_hover_start_sim'], side['t_hover_end_sim'])

    def test_alternate_manifest_requires_separate_summary(self):
        from unittest.mock import patch
        with patch('sys.argv', ['m4_analysis.py', '--manifest', str(ROOT / 'sim/evidence/m5_manifest.json')]), \
                patch('sys.stderr'):
            with self.assertRaises(SystemExit) as exc:
                m4_analysis.main()
        self.assertEqual(exc.exception.code, 2)

    def test_estimator_reset_between_ground_and_hover_rejects_frame(self):
        state = {key: np.array([0, 0, 0]) for key in
                 ('xy_reset_counter', 'z_reset_counter', 'heading_reset_counter')}
        state.update(xy_valid=np.ones(3), z_valid=np.ones(3))
        m4_analysis.validate_frame(state, slice(0, 3))
        state['xy_reset_counter'][-1] = 1
        with self.assertRaisesRegex(ValueError, 'reset'):
            m4_analysis.validate_frame(state, slice(0, 3))

    def test_evidence_exception_is_fail_closed(self):
        result = m4_analysis.audit_attempt({'attempt': 99, 'mode': 'headless', 'status': 'completed',
                                            'label': 'missing', 'run_id': '20990101_000000'})
        self.assertFalse(result['hover_30s_full_kpi_demonstrated'])
        self.assertIn('FileNotFoundError', result['audit_error'])


if __name__ == '__main__':
    unittest.main()
