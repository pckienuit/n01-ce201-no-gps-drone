#!/usr/bin/env python3
"""Continuous hover and square flight in isolated N01 Docker SITL only."""
import argparse
import asyncio
import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
from typing import Any
import shutil
import signal
import time

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'src/mission_config.json'
OUT = ROOT / 'sim/evidence/flight_logs'
LOG_DIR = Path('/px4/build/px4_sitl_default/rootfs/log')
PERIOD = .05
VERTICAL_SPEED = .4
PHASE_MARKERS = [f't_{phase}_{edge}_sim' for phase in ('hover', 'square') for edge in ('start', 'end')]


def load_config(path):
    c = json.loads(path.read_text())
    numeric = ('altitude_m', 'hover_duration_s', 'square_size_m', 'cruise_speed_m_s', 'corner_dwell_s')
    limits = ('hover_drift_m', 'square_cross_track_m', 'altitude_error_m',
              'telemetry_stale_wall_s', 'flight_wall_cap_s', 'landing_wall_cap_s')
    if not isinstance(c, dict) or set(c) != {'endpoint_uri', 'safety_limits', *numeric}:
        raise ValueError('Unexpected/missing mission config keys')
    s = c['safety_limits']
    if not isinstance(s, dict) or set(s) != set(limits):
        raise ValueError('Unexpected/missing safety_limits keys')
    for key, value in [(k, c[k]) for k in numeric] + list(s.items()):
        if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'{key} must be a positive finite number')
    endpoint = c['endpoint_uri']
    if not isinstance(endpoint, str) or not endpoint.startswith(('udpin://0.0.0.0:', 'udpin://127.0.0.1:')):
        raise ValueError('endpoint_uri must bind local UDP inside SITL; serial and outbound endpoints are unsupported')
    port = endpoint.rsplit(':', 1)[1]
    if not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise ValueError('Invalid UDP port')
    return c


def reference(a, b, elapsed, duration):
    fraction = min(1., max(0., elapsed / duration))
    return tuple(x + (y - x) * fraction for x, y in zip(a, b))


def require_safe(phase, position, target, limits, distance=None):
    horizontal = math.dist(position[:2], target[:2]) if distance is None else distance
    key = 'hover_drift_m' if phase == 'HOVER_HOLD' else 'square_cross_track_m'
    if horizontal > limits[key]:
        raise RuntimeError(f'{phase}: {key} {horizontal:.4f} m > {limits[key]:.4f} m')
    altitude = abs(position[2] - target[2])
    if altitude > limits['altitude_error_m']:
        raise RuntimeError(f'{phase}: altitude divergence {altitude:.4f} m')


def status_is_current(now_sim, status_sim, max_age_s):
    return abs(now_sim - status_sim) <= max_age_s


def estimator_position_valid(flags):
    # MAVLink ESTIMATOR_POS_HORIZ_REL (8) and ESTIMATOR_POS_VERT_ABS (32).
    return flags & (8 | 32) == (8 | 32)


def self_check():
    import tempfile
    assert status_is_current(15.3, 15., 2.)
    assert not status_is_current(17.001, 15., 2.)
    assert estimator_position_valid(367) and estimator_position_valid(495)
    assert not estimator_position_valid(8) and not estimator_position_valid(32)
    a, b = (2., 3., -1.), (4., 3., -1.)
    assert reference(a, b, 0., 8.) == a
    assert reference(a, b, 4., 8.) == (3., 3., -1.)
    assert reference(a, b, 10., 8.) == b
    c = load_config(CONFIG)
    require_safe('HOVER_HOLD', a, a, c['safety_limits'])
    for phase, pos, cross, message in [('HOVER_HOLD', b, None, 'hover_drift'),
                                       ('SQUARE_2X2', a, 2., 'square_cross_track'),
                                       ('SQUARE_2X2', (2., 3., -2.), 0., 'altitude')]:
        try:
            require_safe(phase, pos, a, c['safety_limits'], cross)
        except RuntimeError as exc:
            assert message in str(exc)
        else:
            raise AssertionError(f'Safety did not trip: {message}')
    with tempfile.TemporaryDirectory() as temp:
        bad = Path(temp) / 'bad.json'
        c['altitude_m'] = -1.
        bad.write_text(json.dumps(c))
        try:
            load_config(bad)
        except ValueError:
            pass
        else:
            raise AssertionError('Accepted negative altitude')
    print('prototype_mission.py self-check PASS')


def log_snapshot():
    return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in LOG_DIR.rglob('*.ulg')}


async def flight(c, record, writer, stream):
    from mavsdk import System
    from mavsdk.offboard import PositionNedYaw
    from mavsdk.telemetry import FlightMode, LandedState
    from evaluate_logs import segment_distance, square_vertices

    drone = System()
    alive = {}
    tasks = []
    state = 'PRECHECK'
    target = None
    stop_request = asyncio.Event()
    wall_deadline = math.inf
    may_be_armed = False
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_request.set)

    async def listen(name, updates):
        async for item in updates:
            previous = alive.get(name)
            if name == 'odom' and previous and item.time_usec <= previous[0].time_usec:
                continue
            stamp = alive['odom'][0].time_usec / 1e6 if 'odom' in alive else None
            if name == 'estimator':
                if item.component_id != 1:
                    continue
                data = json.loads(item.fields_json)
                item, stamp = int(data['flags']), int(data['time_usec']) / 1e6
            alive[name] = item, time.monotonic(), stamp

    def fresh(name):
        data = alive.get(name)
        if data is None:
            return None
        value, wall, stamp = data
        if name in ('odom', 'connection'):
            return value if time.monotonic() - wall <= c['safety_limits']['telemetry_stale_wall_s'] else None
        odom = fresh('odom')
        # Mode/armed are heartbeat driven (1 Hz PX4 time), not 1 Hz wall time.
        return value if odom and stamp is not None and status_is_current(odom.time_usec / 1e6, stamp, 2.) else None

    def position_ready():
        flags = fresh('estimator')
        return flags is not None and estimator_position_valid(flags)

    def sample(active=True):
        if stop_request.is_set() and active:
            raise RuntimeError('Stop requested by operator')
        if time.monotonic() >= wall_deadline and active:
            raise RuntimeError('Flight wall-clock hang guard')
        o = fresh('odom')
        if o is None:
            raise RuntimeError('Lost fresh PX4 odometry')
        if not position_ready():
            raise RuntimeError('PX4 ESTIMATOR_STATUS stale or relative XY / vertical estimate invalid')
        p = o.position_body
        pos = (p.x_m, p.y_m, p.z_m)
        if o.time_usec <= 0 or not all(map(math.isfinite, pos)):
            raise RuntimeError('Invalid PX4 odometry sample')
        return o.time_usec / 1e6, pos

    def emit(t, p, event=''):
        writer.writerow((f'{t:.6f}', state, event, *(target or ('', '', '')), *(p or ('', '', ''))))
        stream.flush()

    def marker(key, t, p):
        record[key] = t
        emit(t, p, key)

    def enter(name):
        nonlocal state
        state = name
        print(name, flush=True)

    async def wait_for(check, timeout, reason, interruptible=True):
        deadline = time.monotonic() + timeout
        while not check():
            if interruptible and stop_request.is_set():
                raise RuntimeError('Stop requested by operator')
            if time.monotonic() >= deadline:
                raise RuntimeError(reason)
            await asyncio.sleep(PERIOD)

    async def send(sp, stamp):
        nonlocal target
        target = sp
        await asyncio.wait_for(drone.offboard.set_position_ned(PositionNedYaw(*sp, 0.)), 1.)
        emit(*stamp)

    async def span(duration, a, b, check=None, start=None, active=True):
        initial = sample(active)[0] if start is None else start
        next_tick = time.monotonic()
        while True:
            stamp = sample(active)
            elapsed = round(stamp[0] - initial, 6)
            sp = reference(a, b, elapsed, duration)
            if check:
                check(stamp[1], sp)
            await send(sp, stamp)
            if elapsed >= duration:
                return stamp
            next_tick = max(next_tick + PERIOD, time.monotonic())
            await asyncio.sleep(max(0., next_tick - time.monotonic()))

    def monitor(pos, sp, edge=None):
        if fresh('mode') != FlightMode.OFFBOARD:
            raise RuntimeError(f'{state}: OFFBOARD lost or mode telemetry stale')
        distance = None if edge is None else float(segment_distance(pos[:2], *edge))
        require_safe(state, pos, sp, c['safety_limits'], distance)

    async def auto_land():
        try:
            await asyncio.wait_for(drone.action.land(), 4.)
        except Exception as exc:
            # Stop native MAVSDK resends if land command fails, invoking configured PX4 offboard-loss AUTO_LAND.
            record['land_command_error'] = str(exc)
            proc = getattr(drone, '_server_process', None)
            if proc is not None and proc.poll() is None:
                proc.terminate()
            raise RuntimeError('AUTO_LAND command failed; rely on configured PX4 offboard-loss action') from exc
        mode_after = time.monotonic()
        # Recovery still gets a landing window if the active-flight guard expired.
        deadline = mode_after + c['safety_limits']['landing_wall_cap_s']
        land_seen = False
        while time.monotonic() < deadline:
            land_seen |= fresh('mode') == FlightMode.LAND
            odom = fresh('odom')
            if odom is not None:
                p = odom.position_body
                emit(odom.time_usec / 1e6, (p.x_m, p.y_m, p.z_m))
            armed = alive.get('armed')
            if armed and armed[0] is False and armed[1] >= mode_after and fresh('landed') == LandedState.ON_GROUND:
                record.update(disarmed=True, auto_land_seen=land_seen)
                if not land_seen:
                    raise RuntimeError('DISARMED but AUTO_LAND mode not observed')
                return
            await asyncio.sleep(PERIOD)
        raise RuntimeError('Could not confirm ground/DISARMED after AUTO_LAND')

    try:
        enter('PRECHECK')
        await asyncio.wait_for(drone.connect(system_address=c['endpoint_uri']), 12.)
        telemetry = drone.telemetry
        for name, updates in [('connection', drone.core.connection_state()),
                              ('estimator', drone.mavlink_direct.message('ESTIMATOR_STATUS')),
                              ('odom', telemetry.odometry()), ('mode', telemetry.flight_mode()),
                              ('armed', telemetry.armed()), ('landed', telemetry.landed_state())]:
            tasks.append(asyncio.create_task(listen(name, updates)))
        await wait_for(lambda: getattr(fresh('connection'), 'is_connected', False), 25., 'No PX4 MAVLink connection')
        await asyncio.wait_for(telemetry.set_rate_odometry(30.), 6.)
        await wait_for(lambda: position_ready() and fresh('armed') is False
                       and fresh('landed') == LandedState.ON_GROUND,
                       60., 'PX4 ESTIMATOR_STATUS or disarmed on-ground state not ready')
        ground_t, origin = sample()
        target = origin
        record.update(t_ground_sim=ground_t, ground_origin_ned_m=origin)
        emit(ground_t, origin, 'ground_origin')
        enter('ARM_OFFBOARD')
        wall_deadline = time.monotonic() + c['safety_limits']['flight_wall_cap_s']
        for _ in range(25):
            await send(origin, sample())
            await asyncio.sleep(PERIOD)
        await asyncio.wait_for(drone.offboard.start(), 5.)
        may_be_armed = True  # Lost arm ACK can hide a successful arm.
        await asyncio.wait_for(drone.action.arm(), 5.)
        await wait_for(lambda: fresh('armed') is True and fresh('mode') == FlightMode.OFFBOARD,
                       5., 'Armed/OFFBOARD telemetry not confirmed')
        enter('TAKEOFF')
        height = c['altitude_m']
        level = (origin[0], origin[1], origin[2] - height)
        last = await span(height / VERTICAL_SPEED, origin, level)
        reached_deadline = last[0] + 8.
        while abs(last[1][2] - level[2]) > .12:
            if last[0] >= reached_deadline:
                raise RuntimeError('Takeoff altitude not reached after ramp')
            if fresh('mode') != FlightMode.OFFBOARD:
                raise RuntimeError('OFFBOARD lost in TAKEOFF')
            await asyncio.sleep(PERIOD)
            last = sample()
            await send(level, last)
        enter('HOVER_HOLD')
        record['hover_anchor_ned_m'] = level
        marker('t_hover_start_sim', *last)
        last = await span(c['hover_duration_s'], level, level, monitor, start=last[0])
        marker('t_hover_end_sim', *last)
        enter('SQUARE_2X2')
        marker('t_square_start_sim', *last)
        size, speed, dwell = (c[k] for k in ('square_size_m', 'cruise_speed_m_s', 'corner_dwell_s'))
        wp = [(*xy, level[2]) for xy in square_vertices(level[:2], size).tolist()]
        record['waypoints_ned_m'] = wp
        record['square_schedule'] = []
        last = await span(dwell, wp[0], wp[0], monitor, start=last[0])
        record['square_schedule'].append({'waypoint': 0, 'dwell_end_sim': last[0]})
        for k, (a, b) in enumerate(zip(wp, wp[1:]), 1):
            start = last[0]
            last = await span(size / speed, a, b, lambda p, sp: monitor(p, sp, (a[:2], b[:2])), start=start)
            marker(f't_wp{k}_arrive_sim', *last)
            arrive = last[0]
            last = await span(dwell, b, b, monitor, start=arrive)
            record['square_schedule'].append({'waypoint': k, 'leg_start_sim': start, 'arrive_sim': arrive, 'dwell_end_sim': last[0]})
        marker('t_square_end_sim', *last)
        enter('LAND_DISARM')
        await span(max(.05, (height - .15) / VERTICAL_SPEED), level, (*level[:2], origin[2] - min(.15, height)))
    except Exception as exc:
        record['abort_reason'] = f'{state}: {type(exc).__name__}: {exc}'
        print(record['abort_reason'], flush=True)
    finally:
        if may_be_armed:
            enter('LAND_DISARM')
            try:
                await auto_land()
            except Exception as exc:
                record['landing_error'] = str(exc)
                record['abort_reason'] = record['abort_reason'] or f'LAND_DISARM: {exc}'
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)


async def execute(config_path):
    from evaluate_logs import evaluate
    OUT.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    base = OUT / f'proto_{run_id}'
    rec: dict[str, Any] = dict(run_id=run_id, started_at=datetime.now().astimezone().isoformat(),
               abort_reason=None, disarmed=False, config_path=str(config_path),
               **dict.fromkeys(PHASE_MARKERS))
    paths = {ext: base.with_suffix('.' + ext) for ext in ('csv', 'json', 'ulg')}
    if any(p.exists() for p in paths.values()):
        raise RuntimeError(f'Run ID collision: {run_id}')
    before = log_snapshot()
    with paths['csv'].open('x', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('t_sim_s', 'phase', 'event', 'sp_x', 'sp_y', 'sp_z', 'est_x', 'est_y', 'est_z'))
        try:
            rec['config'] = load_config(config_path)
            print(f'Run ID: {run_id}', flush=True)
            await flight(rec['config'], rec, writer, stream)
        except Exception as exc:
            rec['abort_reason'] = f'{type(exc).__name__}: {exc}'
    # Allow PX4 logger to close arm-mode logs before taking the copy.
    await asyncio.sleep(2.)
    try:
        changed = sorted(p for p, info in log_snapshot().items() if before.get(p) != info)
        if len(changed) != 1:
            for i, p in enumerate(changed, 1):
                shutil.copy2(p, base.with_name(f'{base.name}_candidate{i}.ulg'))
            raise ValueError(f'{len(changed)} ULog candidates; expected exactly one; candidates preserved')
        shutil.copy2(changed[0], paths['ulg'])
        rec['evaluation'] = evaluate(paths['ulg'], 'prototype', rec, paths['csv'])
    except Exception as exc:
        rec['evaluation_error'] = f'{type(exc).__name__}: {exc}'
    phases = rec.get('evaluation', {}).get('phases', {})
    rec['mission_completed'] = (not rec['abort_reason'] and rec['disarmed'] and all(rec[k] is not None for k in PHASE_MARKERS))
    rec['evidence_verified'] = (len(phases) == 2 and all(p.get('position_quality_ok') and
        p['fusion']['no_gnss_or_ev_position_fusion_verified'] and
        all((p['fusion'][key]['time_active_pct'] or 0) > 0 for key in ('cs_opt_flow', 'cs_rng_hgt'))
        for p in phases.values()))
    paths['json'].write_text(json.dumps(rec, indent=2, allow_nan=False) + '\n')
    print(f"{paths['json']}: mission_completed={rec['mission_completed']} evidence_verified={rec['evidence_verified']}", flush=True)
    return int(not (rec['mission_completed'] and rec['evidence_verified']))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', type=Path, default=CONFIG)
    p.add_argument('--self-check', action='store_true')
    a = p.parse_args()
    if a.self_check:
        self_check()
        return 0
    if not Path('/.dockerenv').exists() or os.environ.get('GZ_PARTITION') != 'n01' or not LOG_DIR.is_dir():
        p.error('Flight allowed only in isolated N01 SITL container; use bash sim/sitl.sh proto after EKF gate')
    return asyncio.run(execute(a.config))


if __name__ == '__main__':
    raise SystemExit(main())
