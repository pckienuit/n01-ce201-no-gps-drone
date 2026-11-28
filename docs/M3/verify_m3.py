#!/usr/bin/env python3
"""Run after XeLaTeX: python3 docs/M3/verify_m3.py. Requires Poppler, FFprobe and the locked Docker image with local ULogs."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import unicodedata
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
BASE = HERE / 'N01_M3_PROTOTYPE'
ROOT = HERE.parent.parent
EVIDENCE = ROOT / 'sim/evidence'
LOGS = EVIDENCE / 'flight_logs'
PDF = BASE.with_suffix('.pdf')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def poppler(program, *args):
    return subprocess.check_output([program, *args], encoding='utf-8')


def number(value, places):
    return f'{value:.{places}f}'.replace('.', ',')


def table(source, label):
    caption = re.search(r'\\caption\{[^\n]+?\}\\label\{' + re.escape(label) + r'\}', source)
    if caption is None:
        raise ValueError(f'Missing caption/label {label}')
    after = source[caption.end():]
    end = re.search(r'\\end\{(?:table|longtable)\}', after)
    if end is None:
        raise ValueError(f'Missing end of {label}')
    return after[:end.start()]


def load(path):
    return json.loads(path.read_text())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def replay(summary, *args, expected_exit=0):
    command = ['docker', 'run', '--rm', '--network', 'none', '-v', f'{ROOT}:/workspace:ro',
               '-w', '/workspace', summary['image'], '/opt/n01-venv/bin/python', *args]
    run = subprocess.run(command, capture_output=True, encoding='utf-8', timeout=90)
    require(run.returncode == expected_exit, f'Docker replay exit {run.returncode}: {args[0]}: {run.stderr.strip()}')
    return json.loads(run.stdout)


def flight(run_id, suffix=''):
    return load(LOGS / f'proto_{run_id}{suffix}.json')


def audit_flight(summary, run_id):
    base = f'sim/evidence/flight_logs/proto_{run_id}'
    observed = replay(summary, 'src/evaluate_logs.py', base + '.ulg', '--mission', 'prototype',
                      '--phase-json', base + '.json', '--telemetry-csv', base + '.csv')
    expected = flight(run_id, '_evaluation')
    require({k: v for k, v in observed.items() if k != 'ulog'} ==
            {k: v for k, v in expected.items() if k != 'ulog'}, f'GUI ULog replay differs for {run_id}')
    return observed


def pdf_row(text, label, cells):
    require(re.search(r'^[ \t]*' + re.escape(label) + r'[ \t]+' +
                      r'[ \t]+'.join(map(re.escape, cells)) + r'[ \t]*$', text, re.M),
            f'Rendered table row differs: {label} / {cells}')


def check_m3(source, text):
    summary = load(EVIDENCE / 'm3_trials_summary.json')
    attempts = sorted(summary['pre_mission_failures'] + summary['runs'], key=lambda r: r['attempt'])
    completed = [run for run in attempts if run.get('mission_completed')]
    observed = [run['run_id'] for run in attempts if run['run_id']]
    require((len(attempts), len(observed), len(completed), sum(r['status'] == 'passed' for r in completed)) ==
            tuple(summary[k] for k in ('attempted_boot_n', 'prototype_started_n', 'completed_n', 'passed_n')) ==
            (6, 4, 3, 3), 'Headless attempt/completion counts differ from evidence')
    require([r['status'] for r in attempts] == ['blocked_before_mission'] * 2 + ['aborted'] + ['passed'] * 3,
            'Headless outcomes differ from evidence')
    gui_ids = ('20261128_115437', '20261128_120524', '20261128_120959')
    data = [flight(run_id) for run_id in gui_ids]
    cap = load(EVIDENCE / 'm3_gui_capture.json')
    require(tuple(cap['prior_attempts']) == gui_ids[:2] and cap['run_id'] == gui_ids[-1] and
            cap['capture']['px4_binary_sha256'] == summary['firmware_variants']['flow_empty_slot_guard']['px4_binary_sha256'],
            'GUI evidence attempt coverage or binary mismatch')
    image_id = poppler('docker', 'image', 'inspect', summary['image'], '--format', '{{.Id}}').strip()
    require(image_id == summary['image_id'], 'Local Docker image does not match evidence lock')
    baseline = flight(completed[0]['run_id'])['config']
    require(all(r['config'] == baseline for r in data + [flight(r['run_id']) for r in completed]),
            'Final mission config differs across attempts')
    require(tuple(r['run_id'] for r in data) == gui_ids and
            [r['mission_completed'] for r in data] == [False, True, True] and
            all(r['disarmed'] and r['auto_land_seen'] for r in data) and
            data[0]['abort_reason'] == 'SQUARE_2X2: RuntimeError: Flight wall-clock hang guard' and
            all(r['abort_reason'] is None for r in data[1:]), 'GUI sidecar outcomes mismatch')
    abort_base = f'sim/evidence/flight_logs/proto_{gui_ids[0]}'
    abort_audit = replay(summary, 'src/evaluate_logs.py', abort_base + '.ulg', '--mission', 'prototype',
                         '--phase-json', abort_base + '.json', '--telemetry-csv', abort_base + '.csv', expected_exit=1)
    require(abort_audit['landing']['land_detector_at_disarm'] and abort_audit['landing']['auto_land_while_armed_seen'] and
            'error' in abort_audit['phases']['square'], 'Aborted GUI ULog does not confirm landing/unverified square')
    miss, gui = (audit_flight(summary, run_id) for run_id in gui_ids[1:])
    for a in (miss, gui):
        require(a['px4_sha'] == summary['px4_commit_sha'] and a['landing']['land_detector_at_disarm'] and
                a['landing']['auto_land_while_armed_seen'], 'GUI PX4 build/landing evidence mismatch')
    gui_passes = [False] + [a['phases']['hover']['hover_30s_kpi_demonstrated'] and
                           a['phases']['square']['commanded_corners_observed'] ==
                           a['phases']['square']['gt_corners_within_0_50m'] == 4 for a in (miss, gui)]
    require(gui_passes == [False, False, True], 'GUI pass rate mismatch')
    for i, r in enumerate(data, 7):
        t = datetime.fromisoformat(r['started_at']).astimezone(timezone(timedelta(hours=7)))
        attempts.append(dict(r, attempt=i, started_at=t.isoformat(timespec='seconds')))
    observed.extend(gui_ids)
    require(len(attempts) == 9 and len(observed) == 7 and sum(bool(r.get('mission_completed')) for r in attempts) == 5,
            'Combined attempt/completion counts mismatch')
    attempt_source = table(source, 'tab:attempts')
    require(re.findall(r'\\code\{(20261128_\d{6})\}', attempt_source) == observed, 'Attempt Run IDs or order mismatch')
    require(set(re.findall(r'\b20261128_\d{6}\b', text)) == set(observed), 'Rendered M3 Run IDs mismatch')
    outcomes = ['PX4 gốc kẹt', 'lặp lỗi bộ đệm gyro', 'hủy ở TAKEOFF', 'đạt sau khi sửa',
                'cùng cấu hình lần 4; đạt', 'cùng cấu hình lần 4; đạt', 'hủy pha vuông do chốt chống treo',
                f'không đạt; hover GT cực đại {number(miss["phases"]["hover"]["max_hold_error_gt_m"], 3)} m, '
                f'lệch cạnh {number(miss["phases"]["square"]["cross_track_gt_max_m"], 3)} m, '
                f'{miss["phases"]["square"]["gt_corners_within_0_50m"]}/4 đỉnh', 'đạt; đây là lần quay video']
    require(re.findall(r'^(\d+) &', attempt_source, re.M) == [str(i) for i in range(1, 10)],
            'Missing, duplicated, or extra source attempt row')
    pdf_attempts = re.search(r'(?ms)^[ \t]*Bảng 1: Nhật ký chín lần khởi chạy.*?(?=\f|\Z)', text.replace('\f', '\f\n'))
    require(pdf_attempts is not None, 'Cannot locate rendered attempt table')
    pdf_rows = re.split(r'(?m)^\s*(\d)\s+(?=\d\d:\d\d:\d\d)', pdf_attempts[0])
    require(pdf_rows[1::2] == [str(i) for i in range(1, 10)], 'Missing or extra rendered attempt row')
    for run, row, outcome in zip(attempts, pdf_rows[2::2], outcomes):
        require(outcome.replace(';', ';') in ' '.join(row.replace(';', ';').split()),
                f'Wrong rendered outcome for attempt {run["attempt"]}')
        time = run['started_at'][11:19]
        run_id = run['run_id'] or 'Không có'
        pattern = rf'^\s*{run["attempt"]}\s+{time}\s+{re.escape(run_id)}\s+'
        require(re.search(pattern, text, re.M), f'Wrong or missing rendered attempt {run["attempt"]}')

    metric_source = table(source, 'tab:metrics')
    headings = re.findall(r'\\code\{(\d{6})\}', metric_source)
    require(headings == [run['run_id'].split('_')[1] for run in completed], 'Wrong metric table column order')
    rows = re.findall(r'^([^&\n]+?)\s*&\s*(.*?)\\\\\s*% metric:(\w+)$', metric_source, re.M)
    require(len(rows) == len(summary['aggregate']) and {row[2] for row in rows} == set(summary['aggregate']),
            'Aggregate row coverage mismatch')
    for label, cells, key in rows:
        a = summary['aggregate'][key]
        values = [run['metrics'][key] for run in completed]
        places = 0 if 'corners' in key else 3 if key.endswith('_s') else 6
        computed = [statistics.mean(values), statistics.stdev(values)]
        require(a['n'] == len(values) and all(abs(got - a[k]) < 1e-10 for got, k in zip(computed, ('mean', 'std'))),
                f'Summary aggregation inconsistent for {key}')
        expected = [number(v, places) for v in (*values, a['mean'], a['std'])]
        require([v.strip() for v in cells.split('&')] == expected, f'Source table mismatch for {key}')
        # Labels may wrap after the numbers; Poppler returns first label line with data.
        prefix = re.escape(label.strip().split(' (')[0])
        pattern = rf'^[ \t]*{prefix}[^\n]*?[ \t]+' + r'[ \t]+'.join(map(re.escape, expected)) + r'[ \t]*$'
        require(re.search(pattern, text, re.M), f'PDF table mismatch for {key}')

    for stat, label in (('median', 'trung vị'), ('min', 'thấp nhất')):
        agl = [number(r['hover_gt_agl_m'][stat], 6) for r in completed]
        pdf_row(text, f'Hover GT AGL {label} (m)', [*agl, 'Không gộp'])
    for phase in ('hover', 'square'):
        expected_fusion = {'opt_flow': 100, 'rng_hgt': 100, 'gnss_pos': 0, 'ev_pos': 0,
                           'of_fused_observations_pct': 100, 'range_fused_observations_pct': 100}
        for key, val in expected_fusion.items():
            require(all(round(run['fusion_pct_by_phase'][phase][key], 8) == val for run in completed),
                    f'Recheck fusion statement for {phase}/{key}')
    flat = ' '.join(text.split())
    for claim in ('cs_opt_flow và cs_rng_hgt bật 100%', 'cs_gnss_pos và cs_ev_pos bằng 0%',
                  '100% mẫu quan sát quang lưu và khoảng cách được log'):
        require(claim in flat, f'Rendered fusion claim missing: {claim}')
    for claim in ('chín lần khởi chạy: sáu không giao diện và ba có giao diện', '4/6 lần: 3/3 không giao diện, 1/3 có giao diện',
                  'đã được đẩy lên kho công khai', 'GitHub Release m3-v1.0', 'không phủ sai số theo thời gian thực',
                  'chưa đo tần suất', 'chưa báo dự án PX4'):
        require(claim in flat, f'Rendered claim missing: {claim}')
    gui_result = check_gui(source, text, gui, cap)
    geometry = check_geometry(summary, source, text, [r['run_id'] for r in completed] + [cap['run_id']])
    return {'attempts': len(attempts), 'completed': sum(bool(r.get('mission_completed')) for r in attempts),
            'run_ids': observed, 'headless_attempts': len(attempts) - len(data), 'gui_attempts': len(data),
            'headless_metric_rows': len(rows), 'final_config_pass': f'{len(completed) + sum(gui_passes)}/{len(completed) + len(data)}',
            'headless_pass': f'{len(completed)}/{len(completed)}', 'gui_pass': f'{sum(gui_passes)}/{len(data)}',
            'gui_video_run': gui_result, 'geometry': geometry}


def check_gui(source, text, audit, cap):
    h, s = (audit['phases'][k] for k in ('hover', 'square'))
    for phase in (h, s):
        f = phase['fusion']
        require(phase['position_quality_ok'] and f['no_gnss_or_ev_position_fusion_verified'] and
                all(f[key]['active_pct'] == f[key]['time_active_pct'] == 100 for key in ('cs_opt_flow', 'cs_rng_hgt')) and
                all(f[key]['active_pct'] == f[key]['time_active_pct'] == 0 for key in
                    ('cs_gnss_pos', 'cs_gnss_yaw', 'cs_gnss_vel', 'cs_ev_pos', 'cs_ev_yaw', 'cs_ev_hgt', 'cs_ev_vel')) and
                all(f[key]['active_pct'] == 100 and f[key]['samples'] > 0 for key in ('optical_flow', 'range_height')),
                'GUI fusion/sample quality mismatch')
    dropout = audit['diagnostics']['ulog_dropout_count']
    require(dropout == 0, 'GUI ULog dropout count mismatch')
    expected = {
        'hover_duration': number(h['duration_sim_s'], 3), 'hover_gt_max': number(h['max_hold_error_gt_m'], 4),
        'hover_est_max': number(h['max_hold_error_est_m'], 4), 'hover_rmse': number(h['rmse_est_vs_gt_m'], 4),
        'square_duration': number(s['duration_sim_s'], 3), 'square_max': number(s['cross_track_gt_max_m'], 4),
        'square_rmse': number(s['cross_track_gt_rmse_m'], 4), 'closure': number(s['loop_closure_gt_m'], 4),
        'corners': f'{s["gt_corners_within_0_50m"]}/4', 'agl_med': number(h['gt_agl_m']['median'], 4),
        'agl_min': number(h['gt_agl_m']['min'], 4), 'of_range': '100% / 100%', 'gnss_ev': '0% / 0%',
        'dropouts': str(dropout),
    }
    gui_table = table(source, 'tab:gui')
    rows = re.findall(r'^([^&\n]+?)\s*&\s*(.*?)\\\\\s*% gui:(\w+)$', gui_table, re.M)
    require([k for _, _, k in rows] == list(expected), 'GUI metric table row coverage differs')
    require(re.search(r'(?m)^\s*Bảng 3: Chỉ số ULog của lần quay video$', text), 'Wrong rendered GUI metric table number')
    for label, cell, key in rows:
        require(cell.replace(r'\%', '%') == expected[key], f'Wrong GUI source value: {key}')
        pdf_row(text, label, [expected[key]])
    for path, sha in cap['sha256'].items():
        require(digest(ROOT / path) == sha, f'GUI artifact checksum mismatch: {path}')
    timeline = (LOGS / f'proto_{cap["run_id"]}_gui_timeline.log').read_text()
    wall = {}
    for ts, name in re.findall(r'(?m)^(\d+\.\d+) (TAKEOFF|HOVER_HOLD|SQUARE_2X2|LAND_DISARM)$', timeline):
        wall.setdefault(name, float(ts))
    recorded = cap['capture']['phase_starts_raw_wall_s']
    require(wall.keys() == recorded.keys() and all(abs((wall[k] - wall['TAKEOFF']) -
            (recorded[k] - recorded['TAKEOFF'])) < 1e-5 for k in wall), 'Capture phase offsets differ from recording log')
    rtf = (h['duration_sim_s'] + s['duration_sim_s']) / (wall['LAND_DISARM'] - wall['HOVER_HOLD'])
    require(abs(rtf - cap['capture']['average_gui_rtf_hover_and_square']) < 1e-6, 'GUI RTF differs from ULog / wall time')
    video = EVIDENCE / 'N01_M3_DEMO_GUI.mp4'
    probe = json.loads(poppler('ffprobe', '-v', 'error', '-show_entries',
                              'format=duration,size:stream=width,height,avg_frame_rate,codec_name', '-of', 'json', str(video)))
    v = cap['video']
    require(len(probe['streams']) == 1 and
            all(probe['streams'][0][k] == v[k] for k in ('width', 'height', 'avg_frame_rate', 'codec_name')) and
            float(probe['format']['duration']) == v['duration_s'] and int(probe['format']['size']) == v['size_bytes'],
            'Video media metadata differs from ffprobe')
    c = cap['capture']
    require(v['full_decode_ok'] and c['input_fps'] == 20 and c['speed_up'] == 1.1 and
            v['avg_frame_rate'] == '24/1' and v['width'] == 1280 and v['height'] == 720 and
            v['codec_name'] == 'h264' and digest(video).startswith('60df73fb'), 'Unexpected capture metadata')
    flat = ' '.join(text.split())
    for claim in ('N01_M3_DEMO_GUI.mp4', cap['run_id'], number(v['duration_s'], 1) + ' s', '1280 × 720 pixel',
                  '24 khung hình/s', 'tua ' + number(c['speed_up'], 1) + '×', digest(video)[:8],
                  'khoảng ' + number(c['average_gui_rtf_hover_and_square'], 2),
                  'GT thấp nhất khi hover là ' + number(h['gt_agl_m']['min'], 2) + ' m'):
        require(claim in flat, f'Video claim missing: {claim}')
    require(list(c['phase_starts_raw_wall_s']) == ['TAKEOFF', 'HOVER_HOLD', 'SQUARE_2X2', 'LAND_DISARM'],
            'Video timeline phase coverage mismatch')
    expected_timeline = {k: [number(t, 1), number((t - c['trim_start_wall_s']) / c['speed_up'], 1)]
                         for k, t in c['phase_starts_raw_wall_s'].items()}
    expected_timeline['Kết thúc'] = [number(c['raw_duration_s'], 1), number(v['duration_s'], 1)]
    timeline_source = table(source, 'tab:timeline')
    for label, cells in expected_timeline.items():
        require(((r'\code{' + label + '}') if label != 'Kết thúc' else label) + ' & ' + ' & '.join(cells) in timeline_source,
                f'Video timeline source mismatch: {label}')
        pdf_row(text, label, cells)
    return {'run_id': cap['run_id'], 'metric_rows': len(rows), 'video_sha256': digest(video),
            'video_duration_s': v['duration_s'], 'phase_times_verified': len(expected_timeline), 'ulog_replay': 'PASS'}


def check_geometry(summary, source, text, run_ids):
    saved = load(EVIDENCE / 'm3_geometry_diagnostics.json')
    require(replay(summary, 'src/m3_geometry_diagnostics.py') == saved, 'Geometry JSON differs from raw ULog replay')
    require([r['run_id'] for r in saved['runs']] == run_ids and saved['headless_run_ids'] == run_ids[:3] and
            saved['gui_run_id'] == run_ids[3], 'Geometry runs differ from report runs')
    source_table = table(source, 'tab:geometry')
    require(re.findall(r'\\code\{(20261128_\d{6})\}', source_table) == run_ids, 'Geometry table order differs')
    for r in saved['runs']:
        run_id = r['run_id']
        cells = [number(v, 4) for v in (*r['gt_side_lengths_m'], r['mean_side_scale'])] + [
            number(r['rigid_rotation_deg_north_toward_east'], 3).replace('-', '−')]
        require(r'\code{' + run_id + '} & ' + ' & '.join(cells[:-1] + [cells[-1].replace('−', '{−}')]) in source_table,
                f'Wrong geometry source values: {run_id}')
        pdf_row(text, run_id, cells)
    row = saved['runs'][0]
    bugs = table(source, 'tab:bugs')
    bug1 = next(line for line in bugs.splitlines() if r'\textbf{BUG-01}' in line)
    flat = ' '.join(text.split())
    for k in ('ground_distance_m', 'hover_median_distance_m', 'hover_minus_ground_m'):
        rendered = number(row['rangefinder'][k], 6) + ' m'
        require(rendered.replace(' ', '~') in bug1 and rendered in flat, f'BUG-01 range evidence missing: {k}')
    for token in (number(row['mean_gt_side_m'], 4), number(row['similarity_scale'], 4)):
        require(token in flat, f'Geometry summary number missing: {token}')
    bug7 = next(line for line in bugs.splitlines() if r'\textbf{BUG-07}' in line)
    for token in ('120524', '115437', '0,531', '0/4', 'chốt chống treo', 'chưa kiểm chứng', 'Ở M4'):
        require(token in bug7 and token in flat, f'BUG-07 evidence/action missing: {token}')
    return {'ulog_replay': 'PASS', 'runs': len(run_ids), 'json_sha256': digest(EVIDENCE / 'm3_geometry_diagnostics.json')}


def check_m2(text):
    audit = json.loads((EVIDENCE / 'm2_historical_audit.json').read_text())
    require(audit['ulog_count'] == len(audit['runs']) == 14, 'M2 log count mismatch')
    selected = 0
    for row in audit['runs']:
        mission = row['mission']
        run_id = Path(row['ulog']).stem.split('_', 1)[1]
        phase = row['phases'][mission]
        if mission == 'hover' and (run_id.startswith('20261107') or run_id == '20261108_133915'):
            values = [number(phase['duration_sim_s'], 3),
                      number(row['diagnostics']['old_whole_log_gt_max_from_world_origin_m'], 3),
                      number(phase['max_hold_error_gt_m'], 3), number(phase['fusion']['optical_flow']['active_pct'], 1)]
        elif mission == 'square':
            values = [number(phase['duration_sim_s'], 3), number(phase['cross_track_gt_max_m'], 4),
                      number(phase['loop_closure_gt_m'], 4), f'{phase["commanded_corners_observed"]}/4']
        else:
            continue
        row_pattern = r'^\s*' + r'\s+'.join(map(re.escape, (run_id, *values))) + r'(?:\s|$)'
        require(re.search(row_pattern, text, re.M), f'M2 audit PDF row mismatch: {run_id}')
        selected += 1
    require(selected == 8, 'M2 audit row coverage mismatch')
    sha = load(EVIDENCE / 'm3_trials_summary.json')['px4_commit_sha']
    require(all(r['px4_sha'] == sha for r in audit['runs']), 'M2 logs do not share M3 base commit')
    by_id = {Path(r['ulog']).stem.split('_', 1)[1]: r for r in audit['runs']}
    hover = by_id['20261108_133915']['phases']['hover']
    square = by_id['20261108_125334']['phases']['square']
    others = [r for r in audit['runs'] if r['mission'] == 'hover' and Path(r['ulog']).stem.split('_', 1)[1]
              not in ('20261107_100123', '20261107_100829', '20261107_101448', '20261108_133915')]
    worst = max(others, key=lambda r: r['phases']['hover'].get('max_hold_error_gt_m', -1))
    require(len(others) == 6 and worst is by_id['20261108_100738'], 'M2 additional hover audit coverage mismatch')
    w = worst['phases']['hover']
    flow = w['fusion']['optical_flow']
    flat = ' '.join(text.replace(';', ';').split())
    old = poppler('pdftotext', '-layout', str(ROOT / 'docs/M2/N01_M2_THU_NGHIEM_MODULE.pdf'), '-')
    require('0,1300 m' in old and '0,0647 m' in old, 'Original M2 report numbers not found')
    for claim in (f'20261108_133915, M2 báo 0,1300 m trong 30 s; kiểm toán lại theo ULog cho '
                  f'{number(hover["max_hold_error_gt_m"], 4)} m trong {number(hover["duration_sim_s"], 3)} s',
                  f'20261108_125334, M2 báo khép vòng 0,0647 m; kiểm toán lại theo cửa sổ ULog cho '
                  f'{number(square["loop_closure_gt_m"], 4)} m',
                  'Sáu ULog hover M2 còn lại', 'Đo đúng pha cho độ trôi thật 3,81 m và 2,46 m',
                  f'20261108_100738, có cửa sổ {number(w["duration_sim_s"], 2)} s, độ trôi GT cực đại '
                  f'{number(w["max_hold_error_gt_m"], 1)} m, {number(flow["active_pct"], 0)}% mẫu quang lưu được hợp nhất '
                  f'và {number(flow["innovation_rejection"]["active_pct"], 0)}% bị bác',
                  'cả 2/2 lần khởi động PX4 v1.16.0 gốc', f'cùng commit {sha[:7]}'):
        require(claim in flat, f'M2 corrected evidence missing: {claim}')
    return selected


def check_layout(source, log, text):
    for token in (r'\documentclass[a4paper,12pt]{article}', r'\setmainfont{Times New Roman}',
                  r'\@setfontsize\normalsize{13}{16}', r'\AtBeginDocument{\normalsize\onehalfspacing}',
                  'top=3cm,bottom=3.5cm,left=3.5cm,right=2cm'):
        require(token in source, f'FCE template setting missing: {token}')
    for name, baseline, stretch in (('body', 19.85596, '1.241'), ('table', 16, '1.0'), ('references', 16, '1.0')):
        match = re.search(rf'M3-QA {name}: size=13; baseline=([\d.]+)pt; stretch={stretch.replace(".", "[.]")}', log)
        require(match is not None and abs(float(match[1]) - baseline) < .01, f'FCE runtime font or line spacing: {name}')
    # geometry.sty reports TeX points; PDF bounds use PostScript points.
    for axis, margins in (('h', (3.5, 2)), ('v', (3, 3.5))):
        match = re.search(rf'{axis}-part:\([^)]*\)=\(([\d.]+)pt, [\d.]+pt, ([\d.]+)pt\)', log)
        require(match is not None and all(abs(float(actual) - cm * 72.27 / 2.54) < .02
                                          for actual, cm in zip(match.groups(), margins)), f'FCE runtime margins: {axis}')
    require('TimesNewRomanPSMT' in poppler('pdffonts', str(PDF)), 'Rendered Times New Roman regular face missing')
    pages = [p.strip().splitlines() for p in text.split('\f') if p.strip()]
    require(pages[1][-1].strip() == 'i' and pages[2][-1].strip() == 'ii' and
            all(p[-1].strip() == str(i) for i, p in enumerate(pages[3:], 1)), 'Page numbering mismatch')
    require(pages[3][0].strip() == 'Tóm tắt', 'Main part does not start with unnumbered abstract')
    bbox = ET.fromstring(poppler('pdftotext', '-bbox', str(PDF), '-'))
    boxed_pages = bbox.findall('.//{*}page')
    require(len(boxed_pages) == len(pages), 'Blank or unaccounted PDF page')
    for i, page in enumerate(boxed_pages, 1):
        w, h = float(page.attrib['width']), float(page.attrib['height'])
        require(abs(w - 210 * 72 / 25.4) < .1 and abs(h - 297 * 72 / 25.4) < .1, f'Page {i} is not A4')
        for word in page.findall('{*}word'):
            xmin, ymin, xmax, ymax = [float(word.attrib[k]) for k in ('xMin', 'yMin', 'xMax', 'yMax')]
            require(0 <= xmin <= xmax <= w and 0 <= ymin <= ymax <= h, f'Page {i} out of bounds: {word.text}')
            if i > 1 and word.text == pages[i - 1][-1].strip() and ymin >= h - 94:
                continue  # Centered folio outside text block, inside page.
            require(xmin >= 3.5 * 72 / 2.54 - 3 and xmax <= w - 2 * 72 / 2.54 + 3 and
                    ymin >= 3 * 72 / 2.54 - 3 and ymax <= h - 3.5 * 72 / 2.54 + 3,
                    f'Page {i}, word crosses text block: {word.text} ({xmin}, {ymin}, {xmax}, {ymax})')
    return len(pages)


def verify(result):
    source = BASE.with_suffix('.tex').read_text()
    log = BASE.with_suffix('.log').read_text(errors='replace')
    aux = BASE.with_suffix('.aux').read_text()
    text = unicodedata.normalize('NFC', poppler('pdftotext', '-layout', str(PDF), '-'))
    result['overfull_boxes'] = re.findall(r'^Overfull \\[hv]box.*$', log, re.M)
    result['underfull_boxes'] = re.findall(r'^Underfull \\[hv]box.*$', log, re.M)
    result['fatal_warnings'] = [line for line in log.splitlines() if re.search(
        r'\bundefined\b|Missing character|LaTeX Font Warning|^!|rerun to get|has changed\.', line, re.I)]
    result['other_warnings'] = [line for line in log.splitlines() if 'Warning:' in line and line not in result['fatal_warnings']]
    require(not result['fatal_warnings'] and '??' not in text, 'Fatal build warning or unresolved PDF reference')
    bad = [line for line in result['overfull_boxes'] if float(re.search(r'\(([.\d]+)pt', line)[1]) > 10]
    result['bad_overfull_boxes'] = bad
    require(not bad, 'Overfull box exceeds 10pt')
    require('\u2014' not in source and '\u2014' not in text and '---' not in source, 'Em-dash in source or PDF')
    for token in ('Stage 1B', 'sẽ được cập nhật'):
        for artifact in (source, ' '.join(text.split()), (EVIDENCE / 'm3_trials_summary.json').read_text(),
                         (ROOT / 'sim/README.md').read_text()):
            require(token.casefold() not in artifact.casefold(), f'Placeholder/internal label: {token}')
    result['em_dash_count'] = 0
    refs = re.findall(r'\\bibitem\{(source\d+)\}', source)
    citations = [key.strip() for call in re.findall(r'\\cite\{([^}]+)\}', source) for key in call.split(',')]
    require(len(refs) == 6 and refs == [f'source{i}' for i in range(1, len(refs) + 1)] == list(dict.fromkeys(citations)),
            'IEEE first-citation order mismatch')
    require(re.findall(r'\\bibcite\{(source\d+)\}\{(\d+)\}', aux) == [(k, str(i)) for i, k in enumerate(refs, 1)],
            'PDF citation mapping differs from source')
    shown = re.findall(r'^\s*\[(\d+)\] ', text, re.M)
    require(shown == [str(i) for i in range(1, 7)], 'Rendered reference list not sequential')
    require(text.count('Accessed: 28/11/2026') == 4 and all(f'docs.px4.io/v1.16/en/{p}' in text for p in
            ('sensor/optical_flow', 'advanced_config/tuning_the_ecl_ekf', 'flight_modes/offboard')),
            'PX4 reference versions, wrapping or access dates differ')
    result.update(references_count=len(refs), first_citation_order='PASS')
    for statement in ('Phan Chí Kiên (23520804)', 'Hồ Nhật Khanh (23520716)', 'Giảng viên hướng dẫn: ThS. Nguyễn Duy Xuân Bách',
                      'TP. Hồ Chí Minh, ngày 28 tháng 11 năm 2026', 'Thông tin và số liệu thực nghiệm cập nhật đến ngày 28/11/2026',
                      'Trạng thái tại thời điểm báo cáo:', '14/12/2026', *(f'BUG-0{i}' for i in range(1, 8))):
        require(statement in text, f'Required PDF text missing: {statement}')
    labels = re.findall(r'\\label\{((?:tab|fig):[^}]+)\}', source)
    require(len(labels) == len(set(labels)) == 12 and all(r'\ref{' + name + '}' in source for name in labels),
            'Figure/table coverage or reference mismatch')
    figures = re.findall(r'\\includegraphics\[[^]]+\]\{([^}]+)\}', source)
    require(set(figures) == {f'figures/{name}.png' for name in ('proto_hover_timeseries', 'proto_square_2d_gt', 'proto_trials_comparison')}
            and all((HERE / f).is_file() for f in figures), 'Required figure asset missing')
    result['m3_evidence'] = check_m3(source, text)
    result['m2_audit_rows_verified'] = check_m2(text)
    result['pages_total'] = check_layout(source, log, text)
    result.update(content_verification='PASS', page_bounds='PASS', fce_typography='PASS')
    result['sha256'] = hashlib.sha256(PDF.read_bytes()).hexdigest()


def main():
    result = {'report_name': PDF.name}
    try:
        verify(result)
    except (ValueError, IndexError, KeyError, OSError, StopIteration, subprocess.SubprocessError, ET.ParseError) as exc:
        result.update(qa_status='FAIL', error=str(exc))
    else:
        result['qa_status'] = 'PASS'
    output = json.dumps(result, ensure_ascii=False, indent=2)
    (HERE / 'QA_M3_RESULT.json').write_text(output + '\n')
    print(output)
    return int(result['qa_status'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
