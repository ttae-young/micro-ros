#!/usr/bin/env bash
set -eo pipefail
project="$(cd -- "$(dirname -- "$0")" && pwd)"
source /opt/ros/humble/setup.bash
args=()
if [[ -n ${2:-} ]]; then
    args+=(--payload-bytes "$2")
fi
exec timeout "${3:-150}s" python3 "$project/replay.py" --output "$project/logs/linorobot2_host_$1.csv" "${args[@]}"
