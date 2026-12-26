#!/usr/bin/env python3
"""M4 evidence: re-derive per-run metrics from raw ULogs and write the trials summary.

Adds the two measurements M3 lacked: GT error relative to the commanded centre
(the M3 metric was relative to the GT hover-start point) and per-phase real-time
factor from the mission's wall timestamps. Does not alter evaluate_logs.py, so the
frozen M3 verifier replay stays byte-identical.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from evaluate_logs import (clock, evaluate, open_ulog, position, scalar_stats,
                           square_distance, square_vertices, time_window, topics)

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load_sidecar(path):
    return json.loads(Path(path).read_text())


def covered(t, start, end, gap):
    """Require samples bracketing both endpoints, without extrapolation or gaps."""
    if (not len(t) or not np.isfinite([start, end]).all() or end < start or start < t[0] or end > t[-1]
            or not np.isfinite(t).all()):
        raise ValueError('missing endpoint coverage')
    invalid = np.flatnonzero(np.diff(t) <= 0)
    if any(t[i] >= start and t[i + 1] <= end for i in invalid):
        raise ValueError('non-monotonic clock in evidence interval')
    i = np.searchsorted(t, start, side='right') - 1
    j = np.searchsorted(t, end)
    dt = np.diff(t[i:j + 1])
    if np.any((dt <= 0) | (dt > gap)):
        raise ValueError('invalid sampling gap or non-monotonic clock')
    return slice(i, j + 1)


def validate_frame(state, rows):
    for key in ('xy_reset_counter', 'z_reset_counter', 'heading_reset_counter'):
        if np.any(np.diff(state[key][rows])):
            raise ValueError(f'{key}: estimator reset after ground anchor')
    if not (np.all(state['xy_valid'][rows] == 1) and np.all(state['z_valid'][rows] == 1)):
        raise ValueError('invalid local XY/Z')


def verify_ground_csv(path, ground_t):
    with path.open(newline='') as stream:
        anchors = [float(row['t_sim_s']) for row in csv.DictReader(stream) if row['event'] == 'ground_origin']
    if anchors != [ground_t]:
        raise ValueError('ground marker disagreement')


def phase_csv(path, phase, start, end):
    """Reject markers that precede samples already emitted in a prior phase."""
    with path.open(newline='') as stream:
        rows = list(csv.DictReader(stream))
    name = {'hover': 'HOVER_HOLD', 'square': 'SQUARE_2X2'}[phase]
    lo, hi = ([i for i, row in enumerate(rows) if row['event'] == f't_{phase}_{edge}_sim']
              for edge in ('start', 'end'))
    if len(lo) != 1 or len(hi) != 1 or not 0 < lo[0] < hi[0]:
        raise ValueError('missing or duplicate CSV phase markers')
    previous = float(rows[lo[0] - 1]['t_sim_s'])
    take = rows[lo[0]:hi[0] + 1]
    t = np.array([float(row['t_sim_s']) for row in take])
    if t[0] != start or t[-1] != end or any(row['phase'] != name for row in take):
        raise ValueError('phase CSV disagrees with markers')
    if not np.isfinite(t).all() or np.any(np.diff(t[1:]) < 0) or t[1] > end:
        raise ValueError('non-monotonic phase data')
    return {'marker_valid': bool(np.isfinite(previous) and previous <= start <= t[1]
                                 and t[1] - start <= .25 and np.all(np.diff(t) >= 0)),
            'previous_phase_last_sample_sim_s': previous, 'first_phase_setpoint_sim_s': float(t[1]),
            'first_phase_setpoint_to_end_sim_s': round(end - float(t[1]), 6)}


def verified_phase(ds, start, end, anchor=None):
    """Require Offboard, valid no-GNSS/EV mode flags, and continuous aid evidence."""
    flags = ds['estimator_status_flags']
    ftime = clock(flags)
    fs = covered(ftime, start, end, 1.25)  # status flags heartbeat: ~1 Hz
    fs = slice(fs.start, np.searchsorted(ftime, end, side='right'))
    for key in ('cs_opt_flow', 'cs_rng_hgt', 'cs_gnss_pos', 'cs_gnss_vel', 'cs_gnss_yaw', 'cs_gps_hgt',
                'cs_ev_pos', 'cs_ev_vel', 'cs_ev_hgt', 'cs_ev_yaw'):
        expected = int(key in ('cs_opt_flow', 'cs_rng_hgt'))
        if not np.all(flags[key][fs] == expected):
            raise ValueError(f'{key}: unexpected fusion mode')
    out = {}
    for key, topic in [('optical_flow', 'estimator_aid_src_optical_flow'),
                       ('range_height', 'estimator_aid_src_rng_hgt')]:
        aid = ds[topic]
        published = clock(aid)
        observed = clock(aid, 'timestamp_sample')
        try:
            sl = covered(observed, start, end, .25)
            if np.any(np.diff(published[sl]) < 0) or np.any(published[sl] < observed[sl]):
                raise ValueError('invalid aid publication clock')
            t_fused = observed[aid['fused'] == 1]
            sl = covered(t_fused, start, end, .25)
        except ValueError as exc:
            raise ValueError(f'{key}: {exc}') from exc
        out[key] = float(np.diff(t_fused[sl]).max())
    status = ds['vehicle_status']
    st = clock(status)
    ss = covered(st, start, end, 1.25)
    ss = slice(ss.start, np.searchsorted(st, end, side='right'))
    if not (np.all(status['arming_state'][ss] == 2) and np.all(status['nav_state'][ss] == 14)):
        raise ValueError('not continuously armed and OFFBOARD')
    if anchor is not None:
        sp = ds['trajectory_setpoint']
        t = clock(sp)
        sl = covered(t, start, end, .35)  # logger decimates setpoints to ~5 Hz
        sl = slice(sl.start, np.searchsorted(t, end, side='right'))
        target = np.column_stack([sp[f'position[{i}]'][sl] for i in range(3)])
        if not np.allclose(target, anchor, rtol=0., atol=.005):
            raise ValueError('ULog does not show constant hover setpoint')
    return out


def command_frame_metrics(ulog, sidecar, *, ds=None, square=True):
    """Translate log GT once at a verified ground anchor; never re-zero at phase start."""
    ds = topics(open_ulog(ulog)) if ds is None else ds
    e, g = (ds[k] for k in ('vehicle_local_position', 'vehicle_local_position_groundtruth'))
    te, tg = clock(e, 'timestamp_sample'), clock(g, 'timestamp_sample')
    pe, pg = position(e), position(g)
    out = {}
    start, end = sidecar['t_hover_start_sim'], sidecar['t_hover_end_sim']
    ground = float(sidecar['t_ground_sim'])
    if not ground < start < end:
        raise ValueError('ground anchor must precede hover')
    for name, key, expected in [('vehicle_land_detected', 'landed', 1), ('vehicle_status', 'arming_state', 1)]:
        state = ds[name]
        ts = clock(state)
        sl = covered(ts, ground, ground, 1.25)
        if state[key][sl.start] != expected:
            raise ValueError('ground marker is not landed and disarmed in ULog')
    es, gs = covered(te, ground, end, .25), covered(tg, ground, end, .25)
    validate_frame(e, es)
    if not np.isfinite(pe[es]).all() or not np.isfinite(pg[gs]).all():
        raise ValueError('nonfinite position between ground anchor and hover end')
    def at(t, p, instant):
        return np.array([np.interp(instant, t, col) for col in p.T])
    ge, gg = at(te, pe, ground), at(tg, pg, ground)
    if not np.allclose(ge, sidecar['ground_origin_ned_m'], rtol=0., atol=.005):
        raise ValueError('ground origin disagrees with ULog')
    anchor = np.asarray(sidecar['hover_anchor_ned_m'], dtype=float)
    if anchor.shape != (3,) or not np.isfinite(anchor).all():
        raise ValueError('invalid hover command centre')
    _, gt, _ = time_window(tg, pg, start, end)
    cmd = gt[:, :2] - gg[:2] + ge[:2] - anchor[:2]
    error = np.linalg.norm(cmd, axis=1)
    out.update(hover_gt_max_vs_command_m=float(error.max()),
               hover_gt_rmse_vs_command_m=float(np.sqrt(np.mean(error ** 2))),
               hover_gt_p95_vs_command_m=float(np.percentile(error, 95)),
               command_centre_gt_takeoff_offset_m=float(error[0]),
               hover_gt_max_abs_xy_vs_command_m=np.max(np.abs(cmd), axis=0).tolist(),
               hover_gt_agl_m=scalar_stats(gg[2] - gt[:, 2]))
    if not square:
        return out
    s, f = sidecar['t_square_start_sim'], sidecar['t_square_end_sim']
    validate_frame(e, covered(te, ground, f, .25))
    covered(tg, s, f, .25)
    _, gt, _ = time_window(tg, pg, s, f)
    size = float(sidecar['config']['square_size_m'])
    gt_cmd = gt[:, :2] - gg[:2] + ge[:2] - anchor[:2]
    v = square_vertices([0., 0.], size)
    dist = square_distance(gt_cmd, [0., 0.], size)
    out['square_gt_vs_command_max_m'] = float(np.max(dist))
    out['square_gt_vs_command_rmse_m'] = float(np.sqrt(np.mean(dist ** 2)))
    out['square_start_command_offset_m'] = float(np.linalg.norm(gt_cmd[0]))
    times = [row['dwell_end_sim'] for row in sidecar['square_schedule']]
    corners = np.column_stack([np.interp(times, tg, pg[:, i]) for i in (0, 1)]) - gg[:2] + ge[:2] - anchor[:2]
    errors = np.linalg.norm(corners[1:] - v[1:], axis=1)
    out['square_gt_command_corner_errors_m'] = errors.tolist()
    out['square_gt_command_corners_within_0_50m'] = int(np.count_nonzero(errors <= .5))
    out['square_gt_corners_rel_m'] = (corners - gt_cmd[0]).tolist()
    out['square_gt_sides_m'] = [round(float(v), 4) for v in np.linalg.norm(np.diff(corners, axis=0), axis=1)]
    return out


def per_phase_rtf(sidecar):
    """Phase-level sim/wall ratio: diagnostic only, gz real-time catch-up is bursty."""
    wall = sidecar.get('wall_phases') or {}
    sim = {k: sidecar.get(k) for k in ('t_hover_start_sim', 't_hover_end_sim',
                                       't_square_start_sim', 't_square_end_sim')}
    names = [('hover', 'HOVER_HOLD', 'SQUARE_2X2', 't_hover_start_sim', 't_hover_end_sim'),
             ('square', 'SQUARE_2X2', 'LAND_DISARM', 't_square_start_sim', 't_square_end_sim')]
    out = {}
    for label, wa, wb, sa, sb in names:
        if wall.get(wa) and wall.get(wb) and sim.get(sa) is not None and sim.get(sb) is not None:
            dw = wall[wb] - wall[wa]
            out[label] = round((sim[sb] - sim[sa]) / dw, 3) if dw > 0 else None
    return out


def overall_rtf(sidecar, report):
    wall = sidecar.get('wall_phases') or {}
    armed = (report.get('landing') or {}).get('armed_duration_sim_s')
    if not armed or not wall.get('ARM_OFFBOARD') or not sidecar.get('wall_end'):
        return None
    wall_s = sidecar['wall_end'] - wall['ARM_OFFBOARD']
    return round(armed / wall_s, 3) if wall_s > 0 else None


def kpi_split(duration, hold_max, quality, source, agl, minimum=30.):
    """Full KPI requires an unclipped, validated window and every GT height sample in band."""
    horizontal = bool(source == 'mission_px4_odometry' and quality and duration is not None
                      and duration >= minimum and hold_max is not None and hold_max <= .5)
    lo, hi = (agl or {}).get('min'), (agl or {}).get('max')
    full = bool(horizontal and lo is not None and hi is not None and 1.0 <= lo <= hi <= 1.5)
    return horizontal, full


def run(run_id, mode, attempt, batch=None):
    base = ROOT / 'sim/evidence/m4_flight_logs' / f'proto_{run_id}'
    side = load_sidecar(base.with_suffix('.json'))
    report = evaluate(base.with_suffix('.ulg'), 'prototype', side, base.with_suffix('.csv'))
    hover, square = report['phases'].get('hover', {}), report['phases'].get('square', {})
    agl = hover.get('gt_agl_m') or {}
    cfg = side['config']
    row = {
        'attempt': attempt, 'run_id': run_id, 'mode': mode, 'batch': batch,
        'status': 'completed' if side.get('mission_completed') else 'aborted',
        'abort_reason': side.get('abort_reason'),
        'mission_completed': bool(side.get('mission_completed')),
        'legacy_sidecar_evidence_verified': bool(side.get('evidence_verified')),
        'landing': report['landing'],
        'disarmed': bool(side.get('disarmed')), 'auto_land_seen': bool(side.get('auto_land_seen')),
        'config_altitude_m': cfg['altitude_m'],
        'hover_sim_s': hover.get('duration_sim_s'),
        'hover_gt_agl_m': agl,
        'position_coverage': {phase: {k: values.get(k) for k in
                              ('est_samples', 'gt_samples', 'max_est_sample_gap_s', 'max_gt_sample_gap_s',
                               'est_local_xy_z_valid', 'est_reset_in_window')}
                              for phase, values in (('hover', hover), ('square', square))},
        'hover_gt_max_from_start_m': hover.get('max_hold_error_gt_m'),
        'hover_gt_max_vs_command_m': None,
        'hover_est_max_vs_command_m': hover.get('max_hold_error_est_m'),
        'hover_rmse_est_vs_gt_m': hover.get('rmse_est_vs_gt_m'),
        'gt_takeoff_to_hover_start_xy_m': hover.get('gt_takeoff_to_hover_start_xy_m'),
        'square_gt_cross_track_max_m': square.get('cross_track_gt_max_m'),
        'square_gt_loop_closure_m': square.get('loop_closure_gt_m'),
        'square_gt_corners_within_0_50m': square.get('gt_corners_within_0_50m'),
        'square_commanded_corners': square.get('commanded_corners_observed'),
        'fusion': {p: {k: (v or {}).get('active_pct') for k, v in (ph.get('fusion') or {}).items()
                       if k in ('cs_opt_flow', 'cs_rng_hgt', 'cs_gnss_pos', 'cs_ev_pos',
                                'optical_flow', 'range_height')}
                   for p, ph in (('hover', hover), ('square', square))},
        'fused_denominators': {p: {k: {'active': (ph.get('fusion') or {}).get(k, {}).get('active_samples'),
                                       'samples': (ph.get('fusion') or {}).get(k, {}).get('samples')}
                                  for k in ('optical_flow', 'range_height')}
                               for p, ph in (('hover', hover), ('square', square))},
        'yaw_gate': {'span_8s_deg': side.get('yaw_span_8s_deg'), 'yaw_at_ground_deg': side.get('yaw_at_ground_deg')},
        'range_anchor': side.get('range_anchor'),
        'rtf_by_phase': per_phase_rtf(side),
        'rtf_overall': overall_rtf(side, report),
        'px4_sha': report.get('px4_sha'),
        'px4_params': {k: report.get('px4_params', {}).get(k) for k in
                       ('SYS_HAS_GPS', 'SIM_GPS_USED', 'EKF2_GPS_CTRL', 'EKF2_EV_CTRL',
                        'EKF2_OF_CTRL', 'EKF2_RNG_CTRL', 'COM_ARM_WO_GPS', 'COM_OBL_RC_ACT')},
        'runtime_params': None,
        'artifacts': {ext: str(base.with_suffix('.' + ext).relative_to(ROOT)) for ext in ('ulg', 'json', 'csv')},
        'artifact_sha256': {ext: sha256(base.with_suffix('.' + ext)) for ext in ('ulg', 'json', 'csv')},
    }
    log = open_ulog(base.with_suffix('.ulg'))
    ds = topics(log)
    row['runtime_params'] = {k: log.initial_parameters.get(k) for k in
                             ('SYS_HAS_GPS', 'SIM_GPS_USED', 'EKF2_GPS_CTRL', 'EKF2_EV_CTRL',
                              'EKF2_OF_CTRL', 'EKF2_RNG_CTRL', 'EKF2_MAG_TYPE', 'COM_ARM_WO_GPS',
                              'COM_OBL_RC_ACT', 'COM_OF_LOSS_T', 'NAV_DLL_ACT', 'SDLOG_MODE')}
    row['hover_audit_errors'] = []
    row['square_audit_errors'] = []
    for name, ph in [('hover', hover), ('square', square)]:
        errors = row[f'{name}_audit_errors']
        if not ph.get('position_quality_ok'):
            errors.append(ph.get('error', 'invalid position evidence'))
            continue
        start, end = ph['t_start_sim'], ph['t_end_sim']
        try:
            timing = phase_csv(base.with_suffix('.csv'), name, start, end)
            row[f'{name}_timing'] = timing
            if not timing['marker_valid']:
                errors.append('phase CSV clock invalid: backdated marker or phase start gap >0.25 s')
                row['rtf_by_phase'].pop(name, None)
        except (OSError, KeyError, ValueError) as exc:
            errors.append(str(exc))
        try:
            row[f'{name}_max_fused_gap_s'] = verified_phase(ds, start, end,
                                                           side['hover_anchor_ned_m'] if name == 'hover' else None)
        except (KeyError, ValueError) as exc:
            errors.append(str(exc))
    if hover.get('position_quality_ok'):
        try:
            verify_ground_csv(base.with_suffix('.csv'), side['t_ground_sim'])
            row.update(command_frame_metrics(base.with_suffix('.ulg'), side, ds=ds, square=False))
        except (OSError, KeyError, ValueError) as exc:
            row['hover_audit_errors'].append(str(exc))
        else:
            if square.get('position_quality_ok'):
                try:
                    row.update(command_frame_metrics(base.with_suffix('.ulg'), side, ds=ds))
                except (KeyError, ValueError) as exc:
                    row['square_audit_errors'].append(str(exc))
    agl = row['hover_gt_agl_m']
    row['hover_gt_agl_all_in_band'] = bool(agl and 1. <= agl['min'] <= agl['max'] <= 1.5)
    row['hover_30s_gt_start_drift_legacy_window'] = bool(hover.get('hover_30s_kpi_demonstrated'))
    row['hover_30s_horizontal_demonstrated'], row['hover_30s_full_kpi_demonstrated'] = kpi_split(
        hover.get('duration_sim_s'), row['hover_gt_max_vs_command_m'], not row['hover_audit_errors'],
        hover.get('window_source'), agl, max(30., cfg['hover_duration_s']))
    row['square_command_4of4_verified'] = bool(not row['square_audit_errors']
        and row.get('square_gt_command_corners_within_0_50m') == row['square_commanded_corners'] == 4)
    row['evidence_verified'] = bool(not row['hover_audit_errors'] and not row['square_audit_errors']
                                    and row['landing']['land_detector_at_disarm'])
    return row


def audit_attempt(entry):
    info = {k: entry.get(k) for k in ('attempt', 'label', 'run_id', 'mode', 'batch', 'status',
                                      'abort_reason', 'gate_exit', 'mission_exit', 'console_log', 'note')}
    defaults = dict(mission_completed=entry['status'] == 'completed', evidence_verified=False,
                    hover_30s_horizontal_demonstrated=False, hover_30s_full_kpi_demonstrated=False,
                    square_command_4of4_verified=False)
    if not entry['run_id']:
        return {**info, **defaults}
    try:
        row = run(entry['run_id'], entry['mode'], entry['attempt'], entry.get('batch'))
        if row['status'] != entry['status']:
            raise ValueError('manifest and sidecar mission status disagree')
        if entry.get('runtime_params') is not None and entry['runtime_params'] != row['runtime_params']:
            raise ValueError('manifest runtime params disagree with ULog')
        return {**info, **row}
    except (OSError, KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
        return {**info, **defaults, 'audit_error': f'{type(exc).__name__}: {exc}'}


def counts(rows):
    return {'attempts': len(rows), 'runs': sum(bool(r['run_id']) for r in rows),
            'completed': sum(r['mission_completed'] for r in rows),
            'aborted': sum(r['status'] == 'aborted' for r in rows),
            'no_mission': sum(r['status'] == 'no_mission' for r in rows),
            'hover_30s_horizontal': sum(r['hover_30s_horizontal_demonstrated'] for r in rows),
            'hover_30s_full_kpi': sum(r['hover_30s_full_kpi_demonstrated'] for r in rows),
            'square_4of4_gt': sum(r['square_command_4of4_verified'] for r in rows)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--summary', type=Path, default=ROOT / 'sim/evidence/m4_trials_summary.json')
    p.add_argument('--manifest', type=Path, default=ROOT / 'sim/evidence/m4_manifest.json')
    p.add_argument('--runs', nargs='*', default=None)
    p.add_argument('--self-check', action='store_true')
    a = p.parse_args()
    if a.self_check:
        assert kpi_split(30., .06, True, 'mission_px4_odometry', {'min': .945, 'median': .945, 'max': .946}) == (True, False)
        assert kpi_split(30., .06, True, 'mission_px4_odometry', {'min': 1.0, 'max': 1.5}) == (True, True)
        assert kpi_split(29.9, .06, True, 'mission_px4_odometry', {'min': .99, 'median': 1.0, 'max': 1.01}) == (False, False)
        assert kpi_split(30., .06, True, 'ulog_trajectory_setpoint_approximate',
                         {'min': .99, 'median': 1.0, 'max': 1.01}) == (False, False)
        print('m4_analysis.py self-check PASS')
        return
    entries = json.loads(a.manifest.read_text())['attempts']
    ids = [e['run_id'] for e in entries if e['run_id']]
    if len(ids) != len(set(ids)) or [e['attempt'] for e in entries] != list(range(1, len(entries) + 1)):
        p.error('duplicate run ID or inconsistent attempt numbering')
    if a.runs is not None and (not a.runs or set(a.runs) - set(ids)):
        p.error('--runs requires known run IDs')
    if (a.summary.resolve() == a.manifest.resolve()
            or ((a.runs is not None or a.manifest.resolve() != p.get_default('manifest').resolve())
                and a.summary.resolve() == p.get_default('summary').resolve())):
        p.error('use a separate --summary for a subset or alternate manifest')
    rows = [audit_attempt(e) for e in entries if a.runs is None or e['run_id'] in a.runs]
    summary = {'schema_version': 2,
               'scope': ('M5 SITL nominal attempts; fixed 1.2 m configuration; faults separate'
                         if entries and all(e.get('batch') == 'm5-fixed-120' for e in entries) else
                         'M4 SITL nominal attempts (fault run separate); mixed configurations and batches'),
               'metric_notes': {
                   'hover_gt_max_from_start_m': 'M3 metric: GT XY displacement from the GT hover-start point.',
                   'hover_gt_max_vs_command_m': 'GT native timestamps plus endpoints; translate once at verified '
                                                'disarmed and landed anchor using GZBridge NED axes. '
                                                'Do not zero at hover; no fitted rotation.',
                   'altitude': 'GT down at verified ground anchor minus GT down at every sample and both endpoints.',
                   'kpi_split': 'Same exact validated >=30 s hover window; ground-anchored max XY radius <=0.50 m '
                                '(proposed); full also requires GT AGL min>=1.0 and max<=1.5, no tolerance.',
                   'fusion': 'Require bracketing samples, continuous corresponding flags, OFFBOARD and '
                             'fused observation gaps <=0.25 s on timestamp_sample; GNSS/EV flags disabled. '
                             'Fused sample counts shown separately on publication timestamps (legacy).',
                   'legacy_window': 'Metrics on invalid historical marker spans are diagnostics, not KPI evidence.'},
               'counts': counts(rows), 'runs': rows}
    summary['by_batch'] = {name: counts([r for r in rows if (r['batch'] or 'unassigned') == name])
                           for name in sorted({r['batch'] or 'unassigned' for r in rows})}
    a.summary.write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')
    print(json.dumps(summary, indent=2, allow_nan=False))
    return int(any('audit_error' in r for r in rows))


if __name__ == '__main__':
    raise SystemExit(main())
