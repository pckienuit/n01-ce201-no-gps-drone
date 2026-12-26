#!/usr/bin/env python3
"""Assemble the M4 demo clip from a real Gazebo GUI recording.

Only trims/burns captions onto the raw x11grab recording of one GUI run; no
synthesised animation or log-derived frames. Caption numbers come from
sim/evidence/m4_trials_summary.json, which is re-derived from the raw ULog.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def srt_time(seconds):
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', required=True)
    p.add_argument('--out', type=Path, default=ROOT / 'sim/evidence/N01_M4_DEMO_GUI_AUDITED.mp4')
    p.add_argument('--summary', type=Path, default=ROOT / 'sim/evidence/m4_trials_summary.json')
    p.add_argument('--manifest', type=Path, default=ROOT / 'sim/evidence/m4_manifest.json')
    a = p.parse_args()
    a.out = a.out.resolve()
    if a.out.exists() or a.out.with_suffix('.srt').exists():
        sys.exit(f'refusing to overwrite recording or captions: {a.out}')
    manifest = json.loads(a.manifest.read_text())
    entry = next((x for x in manifest['attempts'] if x.get('run_id') == a.run), None)
    if not entry or entry['mode'] != 'gui' or not entry.get('video'):
        sys.exit(f'no GUI recording for run {a.run}')
    summary = json.loads(a.summary.read_text())
    row = next((x for x in summary['runs'] if x['run_id'] == a.run), None)
    if summary.get('schema_version') != 2 or row is None or not row['mission_completed'] or row.get('audit_error'):
        sys.exit(f'run {a.run} has no completed mission in audited summary v2')
    side = json.loads((ROOT / 'sim/evidence/m4_flight_logs' / f'proto_{a.run}.json').read_text())
    wall = side['wall_phases']
    t0 = entry['video_start_wall']
    start = wall['TAKEOFF'] - t0 - 4.
    end = side['wall_end'] - t0 + 2.
    hover = wall['HOVER_HOLD'] - t0
    square = wall['SQUARE_2X2'] - t0
    agl = row['hover_gt_agl_m']

    def vn(x, places=3):
        return f'{x:.{places}f}'.replace('.', ',')

    valid_hover = not row['hover_audit_errors']
    if valid_hover:
        hover_text = (f'Giữ vị trí {vn(row["hover_sim_s"])} s (giờ mô phỏng)\n'
                      f'GT cao {vn(agl["min"])}–{vn(agl["max"])} m\n'
                      f'Lệch tâm lệnh tối đa {vn(row["hover_gt_max_vs_command_m"])} m\n'
                      f'KPI hover SITL: {"đạt" if row["hover_30s_full_kpi_demonstrated"] else "không đạt"}')
    elif 'hover_timing' in row and not row['hover_timing']['marker_valid']:
        observed = row['hover_timing']['first_phase_setpoint_to_end_sim_s']
        hover_text = (f'Pha HOVER_HOLD ghi nhận {vn(observed)} s theo PX4\n'
                      'Mốc bắt đầu cũ sai thời điểm; không xác nhận KPI 30 s')
    else:
        hover_text = 'Chưa đủ bằng chứng xác nhận KPI hover'
    corners = row.get('square_gt_command_corners_within_0_50m')
    square_text = ('Chưa đủ bằng chứng xác nhận quỹ đạo' if row['square_audit_errors'] else
                   f'{corners}/4 đỉnh cách đỉnh lệnh ≤0,50 m\n'
                   f'Lệch cạnh tối đa {vn(row["square_gt_vs_command_max_m"])} m\n'
                   f'Sai số khép vòng {vn(row["square_gt_loop_closure_m"])} m')
    cap = [
        (0.5, 5.5,
         'N01 | Bay mô phỏng không GPS\n'
         f'PX4 v1.16.0 + Gazebo Harmonic\nLần thử {a.run}'),
        (hover - start + .2, min(square - start, hover - start + 8), hover_text),
        (square - start + 2, square - start + 12,
         'Lệnh quỹ đạo vuông 2 × 2 m\n' + square_text),
        (end - start - 8, end - start - 0.5,
         'Hạ cánh AUTO_LAND, tiếp đất, disarm\n'
         'GT Gazebo độc lập, chỉ dùng khi phân tích\n'
         'Chỉ mô phỏng SITL, không thay thử bay thật'),
    ]
    srt = a.out.with_suffix('.srt')
    with srt.open('x', encoding='utf-8') as f:
        for i, (s, e, text) in enumerate(cap, 1):
            f.write(f'{i}\n{srt_time(max(0., s))} --> {srt_time(max(0., e))}\n{text}\n\n')
    raw = ROOT / 'sim' / entry['video']
    if not raw.is_file():
        raw = ROOT / entry['video']  # historical entries use paths relative to sim/
    cmd = ['ffmpeg', '-n', '-nostdin', '-ss', f'{start:.3f}', '-to', f'{end:.3f}',
           '-i', str(raw),
           '-vf', f"subtitles={srt.name}:force_style='FontName=DejaVu Sans,FontSize=23,"
                  "PrimaryColour=&H00FFFFFF,OutlineColour=&H00101010,BorderStyle=3,Outline=1,"
                  "Shadow=0,MarginV=28'",
           '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p',
           '-movflags', '+faststart', '-an', str(a.out)]
    subprocess.run(cmd, cwd=srt.parent, check=True)
    probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                            'format=duration,size:stream=width,height,avg_frame_rate',
                            '-of', 'json', str(a.out)], capture_output=True, text=True, check=True)
    print(probe.stdout)
    print(f'clip: {a.out} ({a.out.stat().st_size} bytes), captions: {srt}')


if __name__ == '__main__':
    main()
