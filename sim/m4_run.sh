#!/usr/bin/env bash
# One M4 trial: fresh isolated container -> EKF gate -> optional real Gazebo GUI
# (EGL server rendering + Xvfb capture) -> one prototype mission -> stop.
# Every attempt is recorded in sim/evidence/m4_manifest.json, including failures.
# Usage: bash sim/m4_run.sh <headless|gui> <label>
set -uo pipefail
MODE=${1:?usage: m4_run.sh <headless|gui> <label>}
LABEL=${2:?usage: m4_run.sh <headless|gui> <label>}
[[ $MODE == headless || $MODE == gui ]] && [[ $LABEL =~ ^[a-zA-Z0-9_-]+$ ]] || exit 2
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
EVID="$ROOT/sim/evidence"
LOGS="$EVID/m4_logs"
SRC=${N01_PX4_SOURCE:-"$HOME/.local/share/n01-sitl/PX4-Autopilot"}
LAUNCH="$SRC/build/px4_sitl_default/etc/init.d-posix/px4-rc.gzsim"
IMAGE=n01-px4-sitl:v1.16.0
CONFIG=${N01_M4_CONFIG:-src/mission_config.json}
[[ $CONFIG =~ ^src/[a-zA-Z0-9_-]+\.json$ && -r $ROOT/$CONFIG ]] || exit 2
export N01_SITL_ISOLATED=1
mkdir -p "$LOGS" "$EVID/m4_flight_logs" "$EVID/m4_video"
CONSOLE="$LOGS/${LABEL}.log"
exec 9>"$LOGS/.runner.lock"
flock -n 9 || exit 2
if docker container inspect n01-sitl >/dev/null 2>&1; then
  echo 'Existing n01-sitl container; refusing to replace it' >&2
  exit 2
fi
(set -C; : >"$CONSOLE") || exit 2
VIDEO=""
STARTED=$(date --iso-8601=seconds)
LOAD_START=$(cut -d" " -f1-3 /proc/loadavg)
GATE_EXIT=99
MISSION_EXIT=99
NOTE=""

restore_launch() {
  if [ -f "$LAUNCH.m4bak" ]; then mv "$LAUNCH.m4bak" "$LAUNCH"; fi
}
stop_all() {
  if [ -n "${FFMPEG_PID:-}" ]; then kill -INT "$FFMPEG_PID" >/dev/null 2>&1 || true; fi
  bash "$ROOT/sim/sitl.sh" stop >/dev/null 2>&1 || true
}
trap 'stop_all; restore_launch' EXIT

FFMPEG_PID=""
VIDEO_START=""
if [ "$MODE" = gui ]; then
  # EGL offscreen rendering for sensors + GUI client on Xvfb :99 (M3-proven path).
  cp -p "$LAUNCH" "$LAUNCH.m4bak"
  sed -i 's#\${gz_command} \${gz_sub_command} --verbose#${gz_command} ${gz_sub_command} --headless-rendering --verbose#' "$LAUNCH"
  grep -q -- '--headless-rendering' "$LAUNCH" || { NOTE="launch patch failed"; }
  bash "$ROOT/sim/sitl.sh" rec >>"$CONSOLE" 2>&1
  VIDEO="$EVID/m4_video/${LABEL}_raw.mp4"
else
  bash "$ROOT/sim/sitl.sh" start >>"$CONSOLE" 2>&1
fi

sleep 35
{ bash "$ROOT/sim/ekf_gate.sh" 240; } >>"$CONSOLE" 2>&1
GATE_EXIT=$?
if [ "$GATE_EXIT" -ne 0 ]; then
  NOTE="${NOTE} EKF gate failed"
  docker logs --tail 400 n01-sitl >>"$CONSOLE" 2>&1 || true
else
  if [ "$MODE" = gui ]; then
    bash "$ROOT/sim/rec_setup.sh" >>"$CONSOLE" 2>&1 || NOTE="${NOTE} gui setup warning"
    VIDEO_START=$(date +%s.%N)
    ffmpeg -nostdin -loglevel error -f x11grab -video_size 1280x720 -framerate 20 \
      -i :99.0 -c:v libx264 -preset veryfast -crf 23 -pix_fmt yuv420p "$VIDEO" &
    FFMPEG_PID=$!
    sleep 3
  fi
  N01_FLIGHT_OUT=/workspace/sim/evidence/m4_flight_logs bash "$ROOT/sim/sitl.sh" proto --config "/workspace/$CONFIG" >>"$CONSOLE" 2>&1
  MISSION_EXIT=$?
  sleep 3
  if [ -n "$FFMPEG_PID" ]; then kill -INT "$FFMPEG_PID" >/dev/null 2>&1 || true; sleep 3; fi
  docker logs --tail 400 n01-sitl >>"$CONSOLE" 2>&1 || true
fi
stop_all
restore_launch
LOAD_END=$(cut -d" " -f1-3 /proc/loadavg)

RUN_ID=$(grep -oE 'Run ID: [0-9_]+' "$CONSOLE" | tail -1 | awk '{print $3}')
PARAMS_JSON="$LOGS/${LABEL}_params.json"
if [ -n "$RUN_ID" ] && [ -f "$EVID/m4_flight_logs/proto_${RUN_ID}.ulg" ]; then
  docker run --rm -i --network none -v "$ROOT:/workspace:ro" n01-px4-sitl:v1.16.0 \
    /opt/n01-venv/bin/python - "$RUN_ID" <<'PY' > "$PARAMS_JSON"
import json, sys
from pyulog import ULog
log = ULog(f'/workspace/sim/evidence/m4_flight_logs/proto_{sys.argv[1]}.ulg')
keys = ('SYS_HAS_GPS', 'SIM_GPS_USED', 'EKF2_GPS_CTRL', 'EKF2_EV_CTRL', 'EKF2_OF_CTRL', 'EKF2_RNG_CTRL',
        'EKF2_MAG_TYPE', 'COM_ARM_WO_GPS', 'COM_OBL_RC_ACT', 'COM_OF_LOSS_T', 'NAV_DLL_ACT', 'SDLOG_MODE')
print(json.dumps({k: log.initial_parameters.get(k) for k in keys}, indent=2))
PY
fi
ABORT=$(python3 - "$EVID/m4_flight_logs/proto_${RUN_ID}.json" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
print(json.loads(p.read_text()).get('abort_reason') if p.exists() else 'no_sidecar')
PY
)
python3 - "$ROOT" "$LABEL" "$MODE" "$STARTED" "$CONSOLE" "$VIDEO" "$GATE_EXIT" "$MISSION_EXIT" "$RUN_ID" "$ABORT" "$NOTE" "$SRC" "$PARAMS_JSON" "$VIDEO_START" "$LOAD_START" "$LOAD_END" "$CONFIG" <<'PY'
import hashlib, json, os, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
root, label, mode, started, console, video, gate, mission, run_id, abort, note, src, params, vstart, load0, load1, config = sys.argv[1:]
evid = Path(root) / 'sim/evidence'
def sha(p):
    p = Path(p)
    return hashlib.file_digest(p.open('rb'), 'sha256').hexdigest() if p.exists() else None
manifest = evid / 'm4_manifest.json'
data = json.loads(manifest.read_text()) if manifest.exists() else {'schema_version': 1, 'attempts': []}
side = evid / 'm4_flight_logs' / f'proto_{run_id}.json'
completed = bool(side.is_file() and json.loads(side.read_text()).get('mission_completed'))
entry = {
    'attempt': len(data['attempts']) + 1, 'label': label, 'mode': mode, 'run_id': run_id or None,
    'started_at': started, 'finished_at': datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds'),
    'gate_exit': int(gate), 'mission_exit': int(mission),
    'status': 'no_mission' if not run_id else ('completed' if completed else 'aborted'),
    'batch': os.environ.get('N01_M4_BATCH'),
    'abort_reason': None if abort in ('None', 'no_sidecar') else abort,
    'console_log': str(Path(console).relative_to(evid.parent)),
    'video': str(Path(video).relative_to(evid.parent)) if video and Path(video).is_file() else None,
    'video_start_wall': float(vstart) if vstart else None,
    'host_loadavg_start': load0, 'host_loadavg_end': load1,
    'host_cpus': len(os.sched_getaffinity(0)),
    'image': 'n01-px4-sitl:v1.16.0',
    'image_id': subprocess.run(['docker', 'image', 'inspect', 'n01-px4-sitl:v1.16.0', '--format', '{{.Id}}'],
                               capture_output=True, encoding='utf-8').stdout.strip(),
    'px4_binary_sha256': sha(Path(src) / 'build/px4_sitl_default/bin/px4'),
    'patch': 'sim/m3_px4_flow_startup.patch',
    'patch_sha256': sha(Path(root) / 'sim/m3_px4_flow_startup.patch'),
    'world_sha256': sha(Path(src) / 'Tools/simulation/gz/worlds/indoor_flow.sdf'),
    'config_sha256': sha(Path(root) / config),
    'config_path': config,
    'mission_sha256': sha(Path(root) / 'src/prototype_mission.py'),
    'runner_sha256': sha(Path(root) / 'sim/m4_run.sh'),
    'runtime_params': json.loads(Path(params).read_text()) if Path(params).exists() else None,
    'config': json.loads((Path(root) / config).read_text()),
    'note': note.strip(),
}
data['attempts'].append(entry)
tmp = manifest.with_suffix('.json.tmp')
tmp.write_text(json.dumps(data, indent=2) + '\n')
tmp.replace(manifest)
print(json.dumps(entry, indent=2))
PY
echo "LABEL=$LABEL gate=$GATE_EXIT mission=$MISSION_EXIT run_id=${RUN_ID:-none} abort=${ABORT}"
[[ $GATE_EXIT == 0 && $MISSION_EXIT == 0 ]]
