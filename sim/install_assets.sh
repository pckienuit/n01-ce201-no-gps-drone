#!/usr/bin/env bash
# Install the minimal Gazebo world/model assets into a PX4 source tree.
# A fresh PX4 clone has the gz-models submodule, but not this project's indoor_flow world;
# this archive also removes the dependency on a locally vendored Tools/simulation/gz tree.
# Usage: bash sim/install_assets.sh [PX4_SOURCE]   (needs zstd + tar)
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DEST=${1:-${N01_PX4_SOURCE:-"$HOME/.local/share/n01-sitl/PX4-Autopilot"}}
ARCHIVE="$ROOT/sim/assets/n01_gz_assets.tar.zst"
EXPECT=$(python3 -c "import json;print(json.load(open('$ROOT/sim/assets/MANIFEST.json'))['archive_sha256'])")
[ -d "$DEST/Tools/simulation/gz" ] || { echo "PX4 gz tree not found under $DEST" >&2; exit 1; }
actual=$(sha256sum "$ARCHIVE" | cut -d' ' -f1)
[ "$actual" = "$EXPECT" ] || { echo "asset archive hash mismatch: $actual" >&2; exit 1; }
zstd -dc "$ARCHIVE" | tar -C "$DEST/Tools/simulation/gz" -xf -
echo "installed $(python3 -c "import json;print(json.load(open('$ROOT/sim/assets/MANIFEST.json'))['file_count'])") files into $DEST/Tools/simulation/gz"
