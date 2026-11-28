#!/usr/bin/env python3
"""Render M3 figures from independently audited runs and raw ULog samples."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import numpy as np

from evaluate_logs import evaluate, square_vertices

ROOT = Path(__file__).resolve().parents[1]
BLUE, ORANGE, GREEN, PURPLE = '#176597', '#b64c16', '#247661', '#754b87'
INK, GRID, KPI = '#253247', '#e1e7ee', '#a23247'
METRICS = {
    'hover_gt_max_m': 'Hover: GT cực đại',
    'hover_est_vs_gt_rmse_m': 'Hover: RMSE EKF2/GT',
    'square_gt_cross_track_max_m': 'Vuông: GT xa cạnh nhất',
    'square_gt_loop_closure_m': 'Vuông: GT khép vòng',
}


def decimal(places):
    return FuncFormatter(lambda x, _: f'{x:.{places}f}'.replace('.', ',').replace('-', '−'))


def save(fig, output, name):
    fig.savefig(output / name, dpi=200, facecolor='white')
    plt.close(fig)


def hover(h, audit, run_id, output):
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(10, 7.3), sharex=True, layout='constrained')
    fig.suptitle(f'Giữ vị trí  |  {run_id}', fontweight='bold')
    start = audit['phases']['hover']['t_start_sim']
    te, tg = h['t_est'] - start, h['t_gt'] - start
    for i, (axis, color) in enumerate(zip(('Bắc', 'Đông'), (BLUE, ORANGE))):
        top.plot(te, h['est_xy'][:, i], color=color, lw=1.9, label=f'EKF2: {axis}')
        top.plot(tg, h['gt_xy'][:, i], color=color, lw=1.9, ls='--', label=f'GT: {axis}')
    lo = min(-.10, h['est_xy'].min() - .01, h['gt_xy'].min() - .01)
    hi = max(.12, h['est_xy'].max() + .01, h['gt_xy'].max() + .01)
    top.set(ylabel='Dịch chuyển từ đầu pha (m)', ylim=(lo, hi),
            title='A  |  Thành phần ngang (mốc ±0,50 m nằm ngoài khung)')
    top.yaxis.set_major_formatter(decimal(2))
    top.legend(ncol=4, loc='lower center', bbox_to_anchor=(.5, 1.14))

    h1, = bottom.plot(te, h['hold_est'], color=BLUE, label='Lệch EKF2')
    h2, = bottom.plot(tg, h['hold_gt'], color=ORANGE, ls='--', label='Lệch GT')
    h3 = bottom.axhline(.50, color=KPI, ls=':', label='Ngưỡng hover 0,50 m')
    alt = bottom.twinx()
    alt.grid(False)
    h4, = alt.plot(te, h['est_agl'], color=GREEN, lw=1.7, label='Cao độ EKF2')
    h5, = alt.plot(tg, h['gt_agl'], color=GREEN, lw=1.7, ls='--', label='Cao độ GT')
    target = audit['target_altitude_m']
    h6 = alt.axhline(target, color=GREEN, lw=1.2, ls=':', label=f'Cao độ đặt {target:.1f} m'.replace('.', ','))
    lo = min(h['gt_agl'].min(), h['est_agl'].min(), target)
    hi = max(h['gt_agl'].max(), h['est_agl'].max(), target)
    h6.set(color='#52625c', zorder=4)
    alt.set(ylim=(lo - .08, hi + .12), ylabel='Độ cao so với sàn (m)')
    alt.yaxis.label.set_color(GREEN)
    alt.tick_params(axis='y', colors=GREEN)
    alt.yaxis.set_major_formatter(decimal(1))
    alt.spines['right'].set_visible(True)
    bottom.set(xlim=(0, max(te[-1], tg[-1])), ylim=(-.02, max(.50, h['hold_est'].max(), h['hold_gt'].max()) + .05),
               xlabel='Thời gian mô phỏng PX4 từ đầu pha hover (s)', ylabel='Độ lệch ngang (m)',
               title='B  |  Độ lệch giữ vị trí và độ cao')
    bottom.yaxis.set_major_formatter(decimal(1))
    bottom.legend(handles=[h1, h4, h2, h5, h3, h6], ncol=3, loc='lower center', bbox_to_anchor=(.5, 1.15))
    save(fig, output, 'proto_hover_timeseries.png')


def square(s, audit, run_id, output):
    fig, ax = plt.subplots(figsize=(7.2, 7.2), layout='constrained')
    fig.suptitle(f'Bám quỹ đạo vuông  |  {run_id}', fontweight='bold')
    size = audit['square_size_m']
    path = square_vertices([0, 0], size)
    size_vi = f'{size:g}'.replace('.', ',')
    ax.plot(path[:, 1], path[:, 0], color='#a8b2be', lw=3.6, ls=(0, (6, 3)), zorder=2,
            label=f'Quỹ đạo đặt {size_vi} × {size_vi} m')
    ax.plot(s['est_xy'][:, 1], s['est_xy'][:, 0], color=BLUE, lw=1.8, zorder=3, label='Ước lượng EKF2')
    ax.plot(s['gt_xy'][:, 1], s['gt_xy'][:, 0], color=ORANGE, lw=2.0, zorder=4, label='Ground Truth Gazebo')
    ax.scatter(path[:4, 1], path[:4, 0], s=30, facecolor='white', edgecolor=INK, zorder=5)
    for i, ((north, east), (dx, dy)) in enumerate(zip(path[:4], ((8, -10), (8, 9), (-8, 9), (-8, -10)))):
        ax.annotate('WP0 / WP4' if i == 0 else f'WP{i}', (east, north), xytext=(dx, dy),
                    textcoords='offset points', ha='right' if dx < 0 else 'left',
                    va='top' if dy < 0 else 'bottom')
    ax.set(xlabel='Đông từ đầu pha vuông (m)', ylabel='Bắc từ đầu pha vuông (m)', aspect='equal')
    for axis in (ax.xaxis, ax.yaxis):
        axis.set_major_formatter(decimal(1))
    ax.set_yticks(np.arange(-.5, 2.6, .5))
    ax.set_xticks(np.arange(-.5, 2.6, .5))
    lo = min(s['est_xy'].min(), s['gt_xy'].min(), 0) - size * .27
    hi = max(s['est_xy'].max(), s['gt_xy'].max(), size) + size * .27
    ax.set(xlim=(lo, hi), ylim=(lo, hi))
    ax.legend(ncol=2, loc='lower center', bbox_to_anchor=(.5, 1.02), columnspacing=.85)
    save(fig, output, 'proto_square_2d_gt.png')


def comparison(runs, output):
    fig, ax = plt.subplots(figsize=(10, 4.9), layout='constrained')
    fig.suptitle(f'Sai số qua ba lần chạy không giao diện  |  N = {len(runs)}', fontweight='bold')
    x = np.arange(len(runs))
    width = .18
    highest = .50
    for i, ((key, label), color) in enumerate(zip(METRICS.items(), (BLUE, GREEN, ORANGE, PURPLE))):
        values = [r['metrics'][key] for r in runs]
        highest = max(highest, *values)
        bars = ax.bar(x + (i - 1.5) * width, values, width=width, label=label, color=color)
        ax.bar_label(bars, labels=[f'{v:.3f}'.replace('.', ',') for v in values], padding=4, fontsize=14.5, color=INK)
    ax.axhline(.50, color=KPI, ls='--', lw=1.3, label='Ngưỡng hover 0,50 m')
    ax.set(ylabel='Sai số (m)', xlabel='Mã lần chạy (giờ UTC)', ylim=(0, 1.15 * highest))
    ax.set_xticks(x, [r['run_id'] for r in runs])
    ax.yaxis.set_major_formatter(decimal(1))
    ax.xaxis.grid(False)
    ax.legend(ncol=3, loc='lower center', bbox_to_anchor=(.5, 1.02), columnspacing=.8, handletextpad=.45)

    save(fig, output, 'proto_trials_comparison.png')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--summary', type=Path, default=ROOT / 'sim/evidence/m3_trials_summary.json')
    p.add_argument('--output-dir', type=Path, default=ROOT / 'docs/M3/figures')
    args = p.parse_args()
    manifest = json.loads(args.summary.read_text())
    measured = [r for r in manifest['runs'] if r['mission_completed'] and all(r['metrics'].get(k) is not None for k in METRICS)]
    representative = next((r for r in measured if r['run_id'] == manifest['representative_run_id'] and r['status'] == 'passed'), None)
    if not measured:
        p.error('No completed prototype run with verified ULog series and metrics')
    plt.rcParams.update({'font.size': 15, 'axes.titlesize': 15, 'figure.titlesize': 19,
                         'legend.fontsize': 14.5, 'axes.labelcolor': INK, 'text.color': INK,
                         'axes.spines.top': False, 'axes.spines.right': False, 'axes.edgecolor': '#8392a4',
                         'xtick.color': INK, 'ytick.color': INK, 'axes.grid': True, 'axes.axisbelow': True,
                         'grid.color': GRID, 'grid.linewidth': .65, 'legend.frameon': False})
    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparison(measured, args.output_dir)
    if representative is None:
        p.error('Comparison rendered, but no independently passed representative run')
    artifacts = representative['artifacts']
    raw = ROOT / (artifacts.get('finalized_ulg') or artifacts['ulg'])
    sidecar, csv = (ROOT / artifacts[k] for k in ('json', 'csv'))
    series = {}
    audit = evaluate(raw, 'prototype', json.loads(sidecar.read_text()), csv, examples=series)
    if not all(audit['phases'][k].get('position_quality_ok') for k in ('hover', 'square')):
        p.error('Selected ULog lacks valid position samples for both phases')
    hover(series['hover'], audit, representative['run_id'], args.output_dir)
    square(series['square'], audit, representative['run_id'], args.output_dir)
    print(f"M3 figures: {args.output_dir}; representative={representative['run_id']}, N={len(measured)}")


if __name__ == '__main__':
    main()
