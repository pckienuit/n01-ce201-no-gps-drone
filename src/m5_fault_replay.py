"""Replay N01 M5 SITL interruptions offline. No vehicle API or network."""
import csv
import json
import re
from pathlib import Path

import numpy as np

from evaluate_logs import clock, interpolate, open_ulog, position, time_window, topics
from m4_analysis import covered, sha256, verified_phase, verify_ground_csv

EV = Path(__file__).resolve().parents[1] / 'sim/evidence/m5_faults'
MODES = {12: 'DESCEND', 18: 'AUTO_LAND'}
SOURCES = {'flow': 'estimator_aid_src_optical_flow', 'range': 'distance_sensor', 'link': 'offboard_control_mode'}


def first(t, mask, name):
    hits = t[mask]
    if not len(hits):
        raise ValueError(f'no {name} in log')
    return float(hits[0])


def replay(entry):
    run_id = entry['run_id']
    if not re.fullmatch(r'[0-9]{8}_[0-9]{6}', run_id or ''):
        raise ValueError('missing or invalid run ID')
    base = EV / 'm4_flight_logs' / f'proto_{run_id}'
    side = json.loads(base.with_suffix('.json').read_text())
    kind, t = side['fault_kind'], float(side['fault_t_sim'])
    if side['run_id'] != run_id or entry['label'] != 'm5-fault-' + kind or side['mission_completed']:
        raise ValueError('fault identity or mission outcome inconsistent')
    with base.with_suffix('.csv').open(newline='') as stream:
        injections = [(x['phase'], x['event'], float(x['t_sim_s'])) for x in csv.DictReader(stream)
                      if x['event'].startswith('inject_')]
    if injections != [('HOVER_HOLD', 'inject_' + kind, t)] or t - side['t_hover_start_sim'] < 5 - 1e-6:
        raise ValueError('fault timestamp not verified')
    original = base.with_suffix('.ulg')
    closed = base.with_suffix('.closed.ulg')
    log = open_ulog(closed if closed.is_file() else original)
    if closed.is_file():
        with closed.open('rb') as f:
            if original.read_bytes() != f.read(original.stat().st_size):
                raise ValueError('mission copy is not a prefix of closed log')
    ds = topics(log)
    # Aid must already be active. Exclude the actual cut from the precondition.
    verified_phase(ds, side['t_hover_start_sim'], t - .25, side['hover_anchor_ned_m'])
    status, land = ds['vehicle_status'], ds['vehicle_land_detected']
    ts, tl = clock(status), clock(land)
    mode, arm = status['nav_state'], status['arming_state']
    ground = side['t_ground_sim']
    verify_ground_csv(base.with_suffix('.csv'), ground)
    for times, data, at, value in [(ts, arm, ground, 1), (tl, land['landed'], ground, 1),
                                   (ts, arm, t, 2), (ts, mode, t, 14), (tl, land['landed'], t, 0)]:
        if data[covered(times, at, at, 1.25).start] != value:
            raise ValueError('not grounded at origin or not airborne in Offboard at interruption')
    response = first(ts, (ts >= t) & (arm == 2) & (mode != 14), 'Offboard exit')
    action = int(mode[np.searchsorted(ts, response)])
    touchdown = first(tl, (tl >= t) & (land['landed'] == 1), 'touchdown')
    disarm = first(ts, (ts > t) & (arm == 1), 'disarm')
    if not response <= touchdown <= disarm or not land['landed'][np.searchsorted(tl, disarm, side='right') - 1]:
        raise ValueError('ground contact not established before disarm')
    covered(ts, t, disarm, 1.25)
    covered(tl, t, touchdown, 1.25)
    logged = clock(ds[SOURCES[kind]])
    if not np.any((logged > t - 1.) & (logged <= t)) or logged[-1] > t + .5:
        raise ValueError('did not observe the specified loss')
    gt = ds['vehicle_local_position_groundtruth']
    tg, p = clock(gt, 'timestamp_sample'), position(gt)
    covered(tg, ground, disarm, .25)
    _, segment, _ = time_window(tg, p, t, disarm)
    agl = interpolate(tg, p, [ground])[0, 2] - segment[0, 2]
    drift = np.max(np.linalg.norm(segment[:, :2] - segment[0, :2], axis=1))
    return dict(kind=kind, run_id=run_id, fault_sim_s=t, altitude_gt_m=round(float(agl), 6),
                last_source_relative_s=round(float(logged[-1]) - t, 6), nav_state=action,
                mode=MODES.get(action, str(action)), response_s=round(response-t, 6),
                touchdown_s=round(touchdown-t, 6), disarm_s=round(disarm-t, 6),
                max_gt_xy_from_fault_m=round(float(drift), 6), dropouts=len(log.dropouts),
                used_log=closed.name if closed.is_file() else original.name,
                sha256=sha256(closed if closed.is_file() else original))


if __name__ == '__main__':
    attempts = json.loads((EV / 'm4_manifest.json').read_text())['attempts']
    rows = [replay(e) for e in attempts]
    if sorted(x['kind'] for x in rows) != sorted(SOURCES):
        raise ValueError('expected one experiment per fault')
    print(json.dumps(rows, indent=2, allow_nan=False))
