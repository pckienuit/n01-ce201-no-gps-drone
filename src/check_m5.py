"""Read-only audit of the measured N01 data. Run: python src/check_m5.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EV = ROOT / 'sim/evidence'


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def call(name, *args, expected=0):
    result = subprocess.run([sys.executable, '-B', str(ROOT / 'src' / name), *args],
                            capture_output=True, text=True, timeout=180, cwd=ROOT)
    check(result.returncode == expected, f'{name}: {result.returncode}\n{result.stderr[-2000:]}')
    return result


def main():
    for name in ('prototype_mission.py', 'evaluate_logs.py', 'm4_analysis.py'):
        print(call(name, '--self-check').stdout.strip())
    tests = call('test_m4_regressions.py')
    print(tests.stderr.strip())
    with tempfile.TemporaryDirectory() as temp:
        for label, ref, rc in [('m5', 'm5_trials_summary.json', 0), ('m4', 'm4_analysis_replay.json', 1)]:
            output = Path(temp) / (label + '.json')
            call('m4_analysis.py', '--manifest', EV / (label + '_manifest.json'),
                 '--summary', output, expected=rc)
            data = json.loads(output.read_text())
            if label == 'm4':
                errors = [r for r in data['runs'] if 'audit_error' in r]
                check(len(errors) == 1 and errors[0]['attempt'] == 16 and
                      errors[0]['run_id'] == '20261209_190313', 'unexpected M4 exception')
                err = errors[0]['audit_error']
                check(err.startswith('FileNotFoundError:') and str(ROOT / 'sim/evidence/m4_flight_logs/proto_20261209_190313.json') in err,
                      'unexpected missing artifact')
                errors[0]['audit_error'] = err.replace(str(ROOT) + '/', '/workspace/')
            check(data == json.loads((EV / ref).read_text()), label + ' replay differs')
            print(label, data['counts'])
    faults = json.loads(call('m5_fault_replay.py').stdout)
    check(faults == json.loads((EV / 'm5_faults/analysis.json').read_text()), 'fault replay differs')
    print('faults', [(r['kind'], r['mode'], r['disarm_s']) for r in faults])
    print('Replay matched. M4 #16 remains unmeasurable. No hardware tested.')


if __name__ == '__main__':
    main()
