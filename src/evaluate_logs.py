#!/usr/bin/env python3
"""Offline position and fusion evaluation for PX4 v1.16 ULogs."""
import argparse
import csv
import json
from pathlib import Path
import tempfile
from typing import Any

import numpy as np


def open_ulog(path):
    with Path(path).open('rb') as stream:
        if stream.read(7) != b'ULog\x01\x12\x35' or len(stream.read(9)) != 9:
            raise ValueError(f'Invalid ULog header: {path}')
    from pyulog import ULog
    log = ULog(str(path))
    if not log.data_list:
        raise ValueError(f'ULog has no readable topics: {path}')
    return log


def segment_distance(points, start, end):
    points, start, end = map(lambda x: np.asarray(x, dtype=float), (points, start, end))
    edge = end - start
    length2 = edge @ edge
    offset = points - start
    if length2:
        offset = offset - np.clip(offset @ edge / length2, 0, 1)[..., None] * edge
    return np.linalg.norm(offset, axis=-1)


def square_vertices(anchor, size):
    return np.asarray(anchor, dtype=float) + size * np.array([[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]])


def square_distance(points, anchor, size):
    vertices = square_vertices(anchor, size)
    return np.minimum.reduce([segment_distance(points, a, b) for a, b in zip(vertices, vertices[1:])])


def hover_window(t, altitude, eligible=None, max_gap_s=.25):
    t, altitude = np.asarray(t), np.asarray(altitude, dtype=float)
    valid = np.isfinite(altitude) if eligible is None else np.isfinite(altitude) & eligible
    if not valid.any() or altitude[valid].max() <= 0:
        raise ValueError('No positive hover altitude')
    idx = np.flatnonzero(valid & (altitude >= .85 * altitude[valid].max()))
    gaps = np.diff(idx) > 1
    gaps |= np.diff(t[idx]) > max_gap_s
    runs = np.split(idx, np.flatnonzero(gaps) + 1)
    run = max(runs, key=lambda rows: t[rows[-1]] - t[rows[0]])
    if len(run) < 2:
        raise ValueError('No contiguous hover plateau')
    return float(t[run[0]]), float(t[run[-1]])


def self_check():
    p = np.array([[1., 1.], [3., 4.], [-1., 0.]])
    np.testing.assert_allclose(segment_distance(p, [0, 0], [2, 0]), [1, np.sqrt(17), 1])
    np.testing.assert_allclose(segment_distance(p[:1], [0, 0], [0, 0]), [np.sqrt(2)])
    np.testing.assert_allclose(square_distance([[11, 10], [11, 11], [13, 13]], [10, 10], 2),
                               [0, 1, np.sqrt(2)])
    assert hover_window(np.arange(10) / 10, [0, .4, .87, 1., .99, .9, .6, .9, 1., 0]) == (.2, .5)
    schedule = [{'waypoint': 0, 'dwell_end_sim': 3}]
    schedule += [dict(waypoint=i, leg_start_sim=11*i-8, arrive_sim=11*i, dwell_end_sim=11*i+3)
                 for i in range(1, 5)]
    vertices = square_vertices([0, 0], 2)[1:]
    times = np.array([12., 23., 34., 45.])
    ds = {'trajectory_setpoint': {'timestamp': times * 1e6, 'position[0]': vertices[:, 0],
                                  'position[1]': vertices[:, 1]}}
    meta = {'square_schedule': schedule, 'hover_anchor_ned_m': [0, 0, -1],
            'config': {'corner_dwell_s': 3, 'cruise_speed_m_s': .25}}
    gt = vertices.copy()
    gt[-1] += .6
    corners = prototype_corners(ds, meta, (0, 47), {'t_gt': times + 2, 'gt_xy': gt}, 2)
    assert sum(r['command_observed'] for r in corners) == 4
    assert sum(r['gt_within_0_50m_at_dwell_end'] for r in corners) == 3
    with tempfile.TemporaryDirectory() as tmp:
        invalid = Path(tmp) / 'invalid.ulg'
        invalid.write_bytes(b'this is not a ULog')
        for path in (invalid, invalid.with_name('absent.ulg')):
            try:
                open_ulog(path)
            except (FileNotFoundError, ValueError):
                continue
            raise AssertionError(f'Accepted invalid input: {path}')
    print('evaluate_logs.py self-check PASS')


def topics(log):
    return {d.name: d.data for d in log.data_list if d.multi_id == 0 and len(d.data.get('timestamp', ()))}


def clock(data, field='timestamp'):
    return np.asarray(data[field], dtype=float) / 1e6


def position(data):
    return np.column_stack([data[key] for key in 'xyz']).astype(float)


def held(t, values, query):
    indices = np.searchsorted(t, query, side='right') - 1
    return values[np.maximum(indices, 0)]


def sample_percent(mask):
    count = len(mask)
    active = int(np.count_nonzero(mask))
    return {'active_samples': active, 'samples': count, 'active_pct': 100 * active / count if count else None}


def fusion(ds, bounds):
    start, end = bounds
    report = {}
    flags = ds.get('estimator_status_flags', {})
    status = ds.get('estimator_status', {})
    # PX4 v1.16 EstimatorStatusFlags; older releases may omit the separate GNSS velocity flag.
    for key, bit in {'cs_opt_flow': 3, 'cs_rng_hgt': 10, 'cs_gnss_pos': 2, 'cs_ev_pos': 12,
                     'cs_gnss_yaw': 22, 'cs_gnss_vel': 44, 'cs_ev_yaw': 13, 'cs_ev_hgt': 14, 'cs_ev_vel': 24}.items():
        if key in flags:
            t, x, source = clock(flags), flags[key], 'estimator_status_flags'
        elif 'control_mode_flags' in status:
            t, x, source = clock(status), (status['control_mode_flags'] >> bit) & 1, 'estimator_status.control_mode_flags'
        else:
            report[key] = {'source': None, 'active_pct': None, 'time_active_pct': None}
            continue
        inner = (t >= start) & (t <= end)
        # Sparse change-triggered topic: carry prior flag into window, not future flag backwards.
        left, right = max(start, t[0]), min(end, t[-1])
        edges = np.r_[left, t[(t > left) & (t < right)], right]
        sec = float((np.diff(edges) * held(t, x, edges[:-1])).sum()) if right > left else 0.
        report[key] = dict(sample_percent(x[inner]), source=source,
                           time_active_pct=100 * sec / (right - left) if right > left else None,
                           coverage_s=max(0., right - left))
    for key, topic in [('optical_flow', 'estimator_aid_src_optical_flow'), ('range_height', 'estimator_aid_src_rng_hgt')]:
        data = ds.get(topic, {})
        if 'fused' in data:
            t = clock(data)
            row = sample_percent(data['fused'][(t >= start) & (t <= end)])
            row['fusion_ratio'] = row['active_samples'] / row['samples'] if row['samples'] else None
            if 'innovation_rejected' in data:
                row['innovation_rejection'] = sample_percent(data['innovation_rejected'][(t >= start) & (t <= end)])
            report[key] = dict(row, source=topic + '.fused')
        else:
            report[key] = {'source': None, 'fusion_ratio': None}
    report['no_gnss_or_ev_position_fusion_verified'] = all(
        report[k]['active_pct'] == report[k]['time_active_pct'] == 0
        for k in ('cs_gnss_pos', 'cs_ev_pos'))
    return report


def scalar_stats(x):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return {k: float(fn(x)) if len(x) else None for k, fn in
            [('min', np.min), ('median', np.median), ('max', np.max)]}


def range_stats(ds, bounds):
    d = ds.get('distance_sensor')
    if d is None:
        return None
    t = clock(d)
    take = (t >= bounds[0]) & (t <= bounds[1]) & (d['orientation'] == 25)  # downward-facing
    r = d['current_distance'][take]
    return {'downward_samples': len(r), 'nonfinite_samples': int((~np.isfinite(r)).sum()),
            'distance_m': scalar_stats(r), 'signal_quality': scalar_stats(d['signal_quality'][take])}


def interpolate(t, p, query):
    return np.column_stack([np.interp(query, t, axis) for axis in p.T])


def time_window(t, p, start, end):
    i = max(0, np.searchsorted(t, start, side='right') - 1)
    j = min(len(t) - 1, np.searchsorted(t, end))
    if j <= i or not np.isfinite(p[i:j+1]).all() or np.any(np.diff(t[i:j+1]) <= 0):
        raise ValueError('Invalid position coverage or non-monotonic timestamps in phase')
    q = np.r_[start, t[(t > start) & (t < end)], end]
    return q, interpolate(t[i:j+1], p[i:j+1], q), float(np.diff(t[i:j+1]).max())


def rmse(x):
    return float(np.sqrt(np.mean(x ** 2)))


def phase_metrics(ds, phase, bounds, ground_z, target, hold_xy=None, size=2.):
    """Use native sample grids for path maxima; interpolate GT only for matched estimator error."""
    e, g = ds['vehicle_local_position'], ds['vehicle_local_position_groundtruth']
    te, tg = clock(e, 'timestamp_sample'), clock(g, 'timestamp_sample')
    pe, pg = position(e), position(g)
    start, end = map(float, bounds)
    if not np.isfinite([start, end]).all() or end <= start or start < max(te[0], tg[0]) or end > min(te[-1], tg[-1]):
        raise ValueError(f'{phase} has invalid bounds or incomplete position coverage: {bounds}')
    t, est, egap = time_window(te, pe, start, end)
    u, gt, ggap = time_window(tg, pg, start, end)
    select = (te >= start) & (te <= end)
    i, j = np.searchsorted(te, [start, end], side='right') - 1
    resets = {k: bool(np.any(np.diff(e[k][i:j+1]))) for k in ('xy_reset_counter', 'z_reset_counter') if k in e}
    local_valid = bool(all(np.all(e[k][select]) for k in ('xy_valid', 'z_valid')) and select.any())
    e0, g0 = est[0, :2], gt[0, :2]
    e_xy, g_xy = est[:, :2] - e0, gt[:, :2] - g0
    match = interpolate(u, g_xy, t)
    drift = np.linalg.norm(e_xy - match, axis=1)
    metrics = {'t_start_sim': start, 't_end_sim': end, 'duration_sim_s': round(end-start, 6),
               'est_samples': int(select.sum()), 'gt_samples': int(((tg >= start) & (tg <= end)).sum()),
               'max_est_sample_gap_s': egap, 'max_gt_sample_gap_s': ggap,
               'est_local_xy_z_valid': local_valid, 'est_reset_in_window': resets,
               'position_quality_ok': local_valid and not any(resets.values()) and max(egap, ggap) <= .25,
               'est_start_ned_m': est[0].tolist(), 'gt_start_ned_m': gt[0].tolist(),
               'alignment': 'PX4 timestamp_sample; GZBridge ENU->NED; remove each phase-start XY translation; no rotation fit'}
    est_agl, gt_agl = ground_z[0] - est[:, 2], ground_z[1] - gt[:, 2]
    series = {'t_est': t, 't_gt': u, 'est_xy': e_xy, 'gt_xy': g_xy, 'est_agl': est_agl, 'gt_agl': gt_agl}
    if phase == 'hover':
        hold_xy = e0 if hold_xy is None else np.asarray(hold_xy, dtype=float)
        eh, gh = np.linalg.norm(est[:, :2] - hold_xy, axis=1), np.linalg.norm(g_xy, axis=1)
        ez, gz = abs(est_agl-target), abs(gt_agl-target)
        metrics.update(max_hold_error_est_m=float(eh.max()), rmse_hold_error_est_m=rmse(eh),
                       max_hold_error_gt_m=float(gh.max()), p95_hold_error_gt_m=float(np.percentile(gh, 95)),
                       mean_hold_error_gt_m=float(gh.mean()), rmse_est_vs_gt_m=rmse(drift), max_est_vs_gt_m=float(drift.max()),
                       max_altitude_error_est_m=float(ez.max()), rmse_altitude_error_est_m=rmse(ez),
                       max_altitude_error_gt_m=float(gz.max()), rmse_altitude_error_gt_m=rmse(gz),
                       hover_command_xy_ned_m=hold_xy.tolist(), est_agl_m=scalar_stats(est_agl), gt_agl_m=scalar_stats(gt_agl))
        series.update(hold_est=eh, hold_gt=gh)
    else:
        eg, gg = square_distance(e_xy, [0, 0], size), square_distance(g_xy, [0, 0], size)
        metrics.update(cross_track_gt_max_m=float(gg.max()), cross_track_gt_rmse_m=rmse(gg),
                       cross_track_gt_p95_m=float(np.percentile(gg, 95)), cross_track_est_max_m=float(eg.max()),
                       cross_track_est_rmse_m=rmse(eg), loop_closure_gt_m=float(np.linalg.norm(g_xy[-1])),
                       loop_closure_est_m=float(np.linalg.norm(e_xy[-1])), rmse_est_vs_gt_square_m=rmse(drift))
    return metrics, series


def prototype_corners(ds, meta, bounds, series, size):
    """Check four scheduled dwell windows against logged commands and independent GT."""
    schedule = meta.get('square_schedule', [])
    if [row.get('waypoint') for row in schedule] != list(range(5)):
        raise ValueError('Missing complete WP0–WP4 schedule')
    vertices = square_vertices([0, 0], size)
    anchor = np.asarray(meta['hover_anchor_ned_m'][:2])
    setpoints = ds['trajectory_setpoint']
    t = clock(setpoints)
    xy = np.column_stack([setpoints[f'position[{i}]'] for i in range(2)])
    cfg = meta['config']
    dwell = float(cfg['corner_dwell_s'])
    leg = size / float(cfg['cruise_speed_m_s'])
    previous_end = float(schedule[0]['dwell_end_sim'])
    if previous_end - bounds[0] < dwell - 1e-6:
        raise ValueError('WP0 dwell shorter than configured sim duration')
    corners = []
    for i, row in enumerate(schedule[1:], 1):
        start, arrive, end = (float(row[k]) for k in ('leg_start_sim', 'arrive_sim', 'dwell_end_sim'))
        if not (bounds[0] <= start == previous_end < arrive < end <= bounds[1]
                and arrive - start >= leg - 1e-6 and end - arrive >= dwell - 1e-6):
            raise ValueError(f'Invalid PX4 times for WP{i} leg or dwell')
        previous_end = end
        command = np.linalg.norm(xy[(t >= arrive) & (t <= end)] - (anchor + vertices[i]), axis=1)
        gt = interpolate(series['t_gt'], series['gt_xy'], [end])[0]
        gt_error = float(np.linalg.norm(gt - vertices[i]))
        corners.append({'waypoint': i, 'arrive_sim': arrive, 'dwell_end_sim': end,
                        'command_observed': bool(np.any(command <= .03)),
                        'gt_error_at_dwell_end_m': gt_error, 'gt_within_0_50m_at_dwell_end': gt_error <= .50})
    if previous_end != bounds[1]:
        raise ValueError('WP4 dwell does not end at square end marker')
    return corners


def infer_square(ds, size):
    d = ds['trajectory_setpoint']
    t = clock(d)
    sp = np.column_stack([d[f'position[{i}]'] for i in range(3)])
    v = ds['vehicle_status']
    offboard = held(clock(v), v['nav_state'], t) == 14
    valid = offboard & np.isfinite(sp).all(axis=1)
    if not valid.any():
        raise ValueError('No finite OFFBOARD trajectory setpoints')
    # Historical mission holds fixed Z through all legs and dwells; descent changes Z.
    z = np.min(sp[valid, 2])
    idx = np.flatnonzero(valid & np.isclose(sp[:, 2], z, atol=.001, rtol=0))
    run = max(np.split(idx, np.flatnonzero(np.diff(idx) != 1) + 1), key=len)
    xy = sp[run, :2]
    vertices = square_vertices(xy[0], size)
    moving = np.flatnonzero(np.linalg.norm(xy - xy[0], axis=1) > .005)
    if not len(moving):
        raise ValueError('No XY movement in fixed-Z OFFBOARD command plateau')
    first = max(0, moving[0] - 1)
    cursor = moving[0]
    reached = 0
    for vertex in vertices[1:]:
        hits = np.flatnonzero(np.linalg.norm(xy[cursor:] - vertex, axis=1) <= .03)
        if not len(hits):
            break
        cursor += hits[0] + 1
        reached += 1
    end = run[-1] + 1
    # First changed command timestamps the end of the plateau to logger resolution (~0.2 s).
    return (t[run[first]], t[min(end, len(t)-1)]), reached


def csv_phases(path):
    """Read exact markers from prototype CSV; legacy wall-time CSV cannot timestamp ULog phases."""
    phases = {}
    with Path(path).open(newline='') as f:
        rows = csv.DictReader(f)
        if not {'event', 't_sim_s'} <= set(rows.fieldnames or []):
            raise ValueError('CSV missing event/t_sim_s; legacy relative or wall times are not PX4 phase timestamps')
        for row in rows:
            key = row['event']
            if key in {f't_{phase}_{edge}_sim' for phase in ('hover', 'square') for edge in ('start', 'end')}:
                value = float(row['t_sim_s'])
                if key in phases and phases[key] != value:
                    raise ValueError(f'Conflicting CSV marker: {key}')
                phases[key] = value
    return phases


def evaluate(path, mission='auto', metadata=None, csv_path=None, examples=None):
    path = Path(path)
    log = open_ulog(path)
    ds = topics(log)
    meta = metadata or {}
    markers = {k: v for k, v in meta.items() if k.startswith('t_') and v is not None}
    if csv_path:
        for key, val in csv_phases(csv_path).items():
            if key in markers and float(markers[key]) != val:
                raise ValueError(f'JSON/CSV disagreement for {key}')
            markers[key] = val
    if mission == 'auto':
        mission = 'prototype' if path.name.startswith('proto_') or 't_square_start_sim' in markers and 't_hover_start_sim' in markers else ('square' if path.name.startswith('square_') or 't_square_start_sim' in markers else 'hover')
    settings = meta.get('config', {})
    target = float(settings.get('altitude_m', meta.get('target_altitude_m', meta.get('altitude_m', 1.))))
    size = float(settings.get('square_size_m', 2.))
    if not np.isfinite([target, size]).all() or min(target, size) <= 0:
        raise ValueError('Altitude and square size must be positive finite numbers')
    e, g, v = (ds.get(k) for k in ('vehicle_local_position', 'vehicle_local_position_groundtruth', 'vehicle_status'))
    if e is None or g is None or v is None:
        raise ValueError('Missing required ULog topics: vehicle_local_position, vehicle_local_position_groundtruth, or vehicle_status')
    te, tg = clock(e, 'timestamp_sample'), clock(g, 'timestamp_sample')
    pe, pg = position(e), position(g)
    common = max(te[0], tg[0]), min(te[-1], tg[-1])
    arm = v['armed_time'][v['armed_time'] > 0]
    ground_t = float(np.clip(meta.get('t_ground_sim', arm[0] / 1e6 if len(arm) else common[0]), *common))
    ground_e = interpolate(te, pe, [ground_t])[0]
    ground_g = interpolate(tg, pg, [ground_t])[0]
    ground_z = (float(meta.get('ground_origin_ned_m', ground_e)[2]), float(ground_g[2]))
    agl, gagl = ground_z[0]-pe[:, 2], ground_z[1]-pg[:, 2]
    off = (held(clock(v), v['nav_state'], te) == 14) & (te >= common[0]) & (te <= common[1])
    ipeak = int(np.nanargmax(np.linalg.norm(pg[:, :2], axis=1)))
    health = {'ground_reference_t_sim': ground_t, 'ground_est_down_m': ground_z[0], 'ground_gt_down_m': ground_z[1],
              'peak_est_agl_m': float(np.nanmax(agl)), 'peak_gt_agl_m': float(np.nanmax(gagl)),
              'old_whole_log_gt_max_from_world_origin_m': float(np.linalg.norm(pg[ipeak, :2])),
              'old_gt_max_t_sim': float(tg[ipeak]), 'old_gt_max_agl_m': float(gagl[ipeak]),
              'old_gt_max_nav_state': int(held(clock(v), v['nav_state'], tg[ipeak])),
              'gt_final_from_ground_xy_m': float(np.linalg.norm(pg[-1, :2] - ground_g[:2])),
              'rangefinder': range_stats(ds, common),
              'nav_states': np.unique(v['nav_state']).tolist(),
              'ulog_dropout_count': len(log.dropouts)}
    landing = ds.get('vehicle_land_detected', {})
    end_square = markers.get('t_square_end_sim', common[0])
    status_t = clock(v)
    land_mode = (status_t > end_square) & (v['nav_state'] == 18) & (v['arming_state'] == 2)
    disarm_t = status_t[v['arming_state'] == 1]
    after_land = disarm_t[disarm_t > status_t[land_mode][0]] if land_mode.any() else []
    disarm = float(after_land[0]) if len(after_land) else None
    landed = bool(disarm is not None and landing and clock(landing)[0] <= disarm
                  and held(clock(landing), landing['landed'], disarm))
    result: dict[str, Any] = dict(ulog=str(path), mission=mission, px4_sha=log.msg_info_dict.get('ver_sw'),
                  landing={'auto_land_while_armed_seen': bool(land_mode.any()), 'disarm_t_sim': disarm,
                           'land_detector_at_disarm': landed,
                           'armed_duration_sim_s': round(disarm - float(arm[0]) / 1e6, 6) if disarm is not None and len(arm) else None},
                  px4_params={k: log.initial_parameters.get(k) for k in (
                      'SYS_HAS_GPS', 'SIM_GPS_USED', 'EKF2_GPS_CTRL', 'EKF2_EV_CTRL', 'EKF2_OF_CTRL',
                      'EKF2_RNG_CTRL', 'COM_ARM_WO_GPS', 'COM_OBL_RC_ACT', 'COM_OF_LOSS_T', 'NAV_DLL_ACT', 'SDLOG_MODE')},
                  ulog_duration_sim_s=round((log.last_timestamp-log.start_timestamp)/1e6, 6),
                  target_altitude_m=target, square_size_m=size, diagnostics=health,
                  full_log_fusion=fusion(ds, common), phases={})
    for phase in {'hover': ('hover',), 'square': ('square',), 'prototype': ('hover', 'square')}[mission]:
        try:
            start, end = (markers.get(f't_{phase}_{edge}_sim') for edge in ('start', 'end'))
            hold_xy = meta.get('hover_anchor_ned_m')
            if hold_xy is not None:
                hold_xy = hold_xy[:2]
            reached = None
            if start is not None and end is not None:
                bounds, source = (start, end), 'mission_px4_odometry'
            elif mission == 'prototype' or start is not None or end is not None:
                raise ValueError(f'Missing exact {phase} start/end marker; phase unverified')
            elif phase == 'hover':
                if health['peak_gt_agl_m'] < .15:
                    raise ValueError('No takeoff confirmed by GT (peak AGL below 0.15 m)')
                bounds, source = hover_window(te, agl, off), 'longest_OFFBOARD_est_AGL_at_least_85pct_peak'
                s = ds.get('trajectory_setpoint')
                if s is not None:
                    mask = (clock(s) >= bounds[0]) & (clock(s) <= bounds[1])
                    xy = np.column_stack([s['position[0]'], s['position[1]']])[mask]
                    xy = xy[np.isfinite(xy).all(axis=1)]
                    if len(xy):
                        hold_xy = np.median(xy, axis=0)
            else:
                bounds, reached = infer_square(ds, size)
                source = 'ulog_trajectory_setpoint_approximate'
            metrics, series = phase_metrics(ds, phase, bounds, ground_z, target, hold_xy, size)
            metrics.update(window_source=source, fusion=fusion(ds, bounds), rangefinder=range_stats(ds, bounds))
            if phase == 'hover':
                metrics['gt_takeoff_to_hover_start_xy_m'] = float(np.linalg.norm(np.array(metrics['gt_start_ned_m'][:2]) - ground_g[:2]))
                outside = (tg < bounds[0]) | (tg > bounds[1])
                metrics['old_gt_peak_outside_hover'] = bool(outside[ipeak])
                metrics['old_gt_max_from_origin_in_hover_m'] = float(np.linalg.norm(position_window_gt(ds, bounds)[:, :2], axis=1).max())
                minimum = float(settings.get('hover_duration_s', 30.))
                metrics['hover_duration_requirement_s'] = minimum
                metrics['hold_le_0_50m'] = metrics['max_hold_error_gt_m'] <= .5
                metrics['hover_30s_kpi_demonstrated'] = bool(source == 'mission_px4_odometry' and metrics['position_quality_ok'] and
                    metrics['duration_sim_s'] >= minimum and metrics['hold_le_0_50m'])
            elif mission == 'prototype':
                corners = prototype_corners(ds, meta, bounds, series, size)
                metrics['corners'] = corners
                metrics['commanded_corners_observed'] = sum(c['command_observed'] for c in corners)
                metrics['gt_corners_within_0_50m'] = sum(c['gt_within_0_50m_at_dwell_end'] for c in corners)
            elif reached is not None:
                metrics['commanded_corners_observed'] = reached
            result['phases'][phase] = metrics
            if examples is not None:
                examples[phase] = series
        except (KeyError, ValueError) as exc:
            result['phases'][phase] = {'error': str(exc)}
    return result


def position_window_gt(ds, bounds):
    g = ds['vehicle_local_position_groundtruth']
    return time_window(clock(g, 'timestamp_sample'), position(g), *bounds)[1]


def historical_audit(directory):
    paths = sorted({p for pattern in ('hover_20261107_*.ulg', 'hover_20261108_*.ulg', 'square_*.ulg')
                    for p in directory.glob(pattern)})
    if not paths:
        raise ValueError(f'No historical files in {directory}')
    results = []
    for path in paths:
        row: dict[str, Any]
        try:
            sidecar = path.with_suffix('.json')
            old = json.loads(sidecar.read_text()) if sidecar.exists() else {}
            row = evaluate(path, metadata=old)
            row['historical_sidecar'] = {k: old[k] for k in ('abort_reason', 'hover_duration_actual_s', 'total_duration_s',
                'kpi_result', 'trajectory_completed', 'ground_truth_metrics') if k in old}
            row['legacy_csv'] = {'path': str(path.with_suffix('.csv')), 'exact_px4_phase_timestamps': False} if path.with_suffix('.csv').exists() else None
        except (OSError, KeyError, ValueError) as exc:
            row = {'ulog': str(path), 'error': str(exc)}
        results.append(row)
    return {'ulog_count': len(paths), 'phase_timing': 'Historical CSV t_rel_s is not absolute PX4 sim time. Windows are inferred from ULog; not exact mission boundaries.',
            'old_hover_metric': 'Legacy max hypot(GT X, GT Y) over entire log; can include pre-hover, descent, land, and real estimator divergence.',
            'runs': results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ulog', type=Path, nargs='?')
    parser.add_argument('--mission', choices=['auto', 'hover', 'square', 'prototype'], default='auto')
    parser.add_argument('--phase-json', type=Path)
    parser.add_argument('--telemetry-csv', type=Path)
    parser.add_argument('--audit-dir', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--self-check', action='store_true')
    args = parser.parse_args()
    if args.self_check:
        self_check()
        return 0
    if (args.ulog is None) == (args.audit_dir is None):
        parser.error('supply one ULog or --audit-dir')
    try:
        if args.audit_dir:
            report = historical_audit(args.audit_dir)
        else:
            meta = json.loads(args.phase_json.read_text()) if args.phase_json else None
            if meta is not None and not isinstance(meta, dict):
                raise ValueError('Phase JSON must be an object')
            report = evaluate(args.ulog, args.mission, meta, args.telemetry_csv)
        text = json.dumps(report, indent=2, allow_nan=False) + '\n'
        if args.output:
            if args.output.resolve() in {p.resolve() for p in (args.ulog, args.phase_json, args.telemetry_csv) if p}:
                raise ValueError('Output cannot overwrite evaluator inputs')
            args.output.write_text(text)
        else:
            print(text, end='')
        return int(any('error' in phase for phase in report.get('phases', {}).values()) or
                   any('error' in row for row in report.get('runs', [])))
    except (OSError, ImportError, TypeError, KeyError, ValueError) as exc:
        parser.exit(1, f'evaluate_logs: {exc}\n')


if __name__ == '__main__':
    raise SystemExit(main())
