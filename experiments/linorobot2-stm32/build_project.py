"""Package the committed opt3 board support and the Linorobot2 timing app."""
import argparse
import io
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "freertos_linorobot2"
KEEP = {"1_start_agent.ps1", "2_flash_and_rtt.ps1", "serial_tcp_bridge.py", "start_agent_wsl.sh"}


def compose(output, ref, mode=1):
    board = subprocess.check_output(["git", "archive", "--format=zip", ref, "opt3/"], cwd=ROOT)
    with ZipFile(io.BytesIO(board)) as base, ZipFile(output, "w", ZIP_DEFLATED) as result:
        if "opt3/Core/Inc/bench_profile.h" not in base.namelist():
            raise ValueError("Use an opt3 Git ref with the shared profiling hooks")
        for item in base.infolist():
            path = item.filename.removeprefix("opt3/")
            if item.is_dir() or path.startswith(("validation/", "tools/")):
                continue
            if "/" not in path and path.endswith((".md", ".cmd", ".ps1")) and path not in KEEP:
                continue
            if path == "Core/Src/pubsub_app.c":
                continue
            data = base.read(item)
            if path == "start_agent_wsl.sh":
                data = data.replace(b"\r\n", b"\n")
            if path == "Core/Src/freertos_mpu_demo.c":
                data = (HERE / "linorobot_app.c").read_bytes()
            if path in {".project", ".cproject", "2_flash_and_rtt.ps1"}:
                data = data.replace(b"freertos_app_payload", NAME.encode())
            if path == ".cproject":
                data = re.sub(rb' post(?:announcebuild|build)Step="[^"]*"', b"", data)
            if path == "2_flash_and_rtt.ps1":
                data = b"\n".join(
                    line for line in data.split(b"\n") if b"tools/verify_worker.ps1" not in line
                )
                data = data.replace(b"'tools/capture_rtt.py') $Firmware", b"'tools/capture_rtt.py')")
            if path == "Core/Inc/benchmark_config.h":
                data, replaced = re.subn(rb"(?m)^#define BENCH_MODE [123]\b",
                                         f"#define BENCH_MODE {mode}".encode(), data)
                if replaced != 1:
                    raise ValueError("Expected one default BENCH_MODE in the board support")
                data = re.sub(rb"(?m)^#define BENCH_PROFILE [01]\b", b"#define BENCH_PROFILE 1", data)
            result.writestr(f"{NAME}/{path}", data)

        for path in ("README.md", "replay.py", "tools/capture_rtt.py", "tools/report_profile.py",
                     "tools/profile_chart.py"):
            result.write(HERE / path, f"{NAME}/{path}")
        result.writestr(f"{NAME}/run_replay_wsl.sh", (HERE / "run_replay_wsl.sh").read_bytes().replace(b"\r\n", b"\n"))
        result.write(HERE / "linorobot_control.h", f"{NAME}/Core/Inc/linorobot_control.h")
        result.write(HERE / "linorobot_control.c", f"{NAME}/Core/Src/linorobot_control.c")
        license_path = ROOT / "research/microros-workloads/linorobot2-humble/LICENSE"
        result.write(license_path, f"{NAME}/LICENSE-Linorobot2")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"{NAME}.zip")
    parser.add_argument("--ref", default="HEAD", help="Git ref supplying opt3 board support")
    parser.add_argument("--mode", type=int, choices=(1, 2), default=1, help="1 Baseline, 2 MPU")
    args = parser.parse_args()
    compose(args.output, args.ref, args.mode)
    print(args.output.resolve())
