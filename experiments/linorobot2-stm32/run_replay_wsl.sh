#!/usr/bin/env bash
set -eo pipefail
project="$(cd -- "$(dirname -- "$0")" && pwd)"
source /opt/ros/humble/setup.bash
exec timeout 150s python3 "$project/replay.py" --output "$project/logs/linorobot2_host_$1.csv"
