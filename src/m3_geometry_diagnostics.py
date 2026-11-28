#!/usr/bin/env python3
"""Print reproducible M3 geometric diagnostics from source ULogs and phase sidecars."""
import hashlib
import json
from pathlib import Path

import numpy as np
from pyulog import ULog

from evaluate_logs import clock, interpolate, position, square_vertices

EVIDENCE = Path(__file__).resolve().parents[1] / 'sim/evidence'
HEADLESS = ('20261128_113046', '20261128_113607', '20261128_114140')
GUI = '20261128_120959'


def diagnose(run_id):
    paths = {ext: EVIDENCE / 'flight_logs' / f'proto_{run_id}.{ext}' for ext in ('ulg', 'json')}
    meta = json.loads(paths['json'].read_text())
    schedule = meta['square_schedule']
    if ([row['waypoint'] for row in schedule] != list(range(5)) or not meta['mission_completed']
            or meta['run_id'] != run_id):
        raise ValueError(f'{run_id}: invalid square schedule')
    topics = ['vehicle_local_position_groundtruth', 'distance_sensor', 'vehicle_land_detected']
    log = ULog(str(paths['ulg']), topics)
    gt = log.get_dataset(topics[0]).data
    t = clock(gt, 'timestamp_sample')
    times = np.array([row['dwell_end_sim'] for row in schedule])
    if not (t[0] <= meta['t_square_start_sim'] <= times[0] < times[-1] == meta['t_square_end_sim'] <= t[-1]
            and np.all(np.diff(times) > 0)):
        raise ValueError(f'{run_id}: square outside valid GT window')
    xy = position(gt)[:, :2]
    i, j = np.searchsorted(t, [times[0], times[-1]])
    window_t = t[max(0, i - 1):j + 1]
    if not (np.isfinite(xy[max(0, i - 1):j + 1]).all()
            and np.all((np.diff(window_t) > 0) & (np.diff(window_t) <= .25))):
        raise ValueError(f'{run_id}: invalid GT samples around square')
    points = interpolate(t, xy, times)
    side = float(meta['config']['square_size_m'])
    sides = np.linalg.norm(np.diff(points, axis=0), axis=1)
    # Columns are North, East; positive rotation turns North toward East.
    ref = square_vertices([0, 0], side)[:4]
    a = ref - ref.mean(axis=0)
    b = points[:4] - points[:4].mean(axis=0)
    u, _, vt = np.linalg.svd(a.T @ b)
    proper = np.diag([1., np.sign(np.linalg.det(u @ vt))])
    rotation = u @ proper @ vt
    scale = float(np.sum((a @ rotation) * b) / np.sum(a * a))
    row = {'run_id': run_id,
           'sha256': {str(p.relative_to(EVIDENCE)): hashlib.file_digest(p.open('rb'), 'sha256').hexdigest()
                      for p in paths.values()},
           'commanded_side_m': side, 'dwell_end_px4_s': times.tolist(), 'gt_corners_ne_m': points.tolist(),
           'gt_side_lengths_m': sides.tolist(), 'mean_gt_side_m': float(sides.mean()),
           'mean_side_scale': float(sides.mean() / side), 'similarity_scale': scale,
           'rigid_rotation_deg_north_toward_east': float(np.degrees(np.arctan2(rotation[0, 1], rotation[0, 0])))}
    if run_id == HEADLESS[0]:
        rng = log.get_dataset(topics[1]).data
        tr = clock(rng)
        down = (rng['orientation'] == 25) & np.isfinite(rng['current_distance'])
        ground_t = meta['t_ground_sim']
        landed = log.get_dataset(topics[2]).data
        ground_i = np.searchsorted(clock(landed), ground_t, side='right') - 1
        before = np.flatnonzero(down & (tr <= ground_t))
        hover = down & (tr >= meta['t_hover_start_sim']) & (tr <= meta['t_hover_end_sim'])
        if ground_i < 0 or not landed['landed'][ground_i] or not before.size or not hover.any():
            raise ValueError('Missing landed reference or valid range samples')
        idx = before[-1]
        if ground_t - tr[idx] > .25:
            raise ValueError('Ground range sample is stale')
        ground = float(rng['current_distance'][idx])
        median = float(np.median(rng['current_distance'][hover].astype(float)))
        row['rangefinder'] = {'ground_reference_px4_s': ground_t, 'ground_sample_px4_s': float(tr[idx]),
                              'ground_distance_m': ground, 'hover_valid_sample_count': int(hover.sum()),
                              'hover_median_distance_m': median, 'hover_minus_ground_m': median - ground}
    return row


def main():
    runs = [diagnose(r) for r in (*HEADLESS, GUI)]
    print(json.dumps({
        'schema_version': 1,
        'method': 'Interpolate raw Gazebo NED GT at logged end of WP0 to WP4 dwells; sides are consecutive '
                  'distances including WP3 to return WP4. Mean side scale = mean distance / command. '
                  'Kabsch proper rotation and least-squares similarity scale use centered WP0 to WP3; '
                  'positive angle from North toward East. No rotation/scale correction in KPI. '
                  'Downward range (orientation 25): last finite sample at or before the landed reference '
                  'and median of finite samples in the inclusive hover window.',
        'headless_run_ids': list(HEADLESS), 'gui_run_id': GUI, 'runs': runs,
    }, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
