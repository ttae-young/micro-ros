"""Package the committed opt3 board support and the Linorobot2 timing app."""
import argparse
import io
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NAME = "linorobot2_payload_sweep"
PAYLOAD_SIZES = (64, 96, 128, 256, 512, 1024, 2048, 4096)
KEEP = {"1_start_agent.ps1", "2_flash_and_rtt.ps1", "serial_tcp_bridge.py", "start_agent_wsl.sh"}


def compose(output, ref, mode=1, payload_bytes=64, firmware_dir=None):
    binaries = []
    if firmware_dir is not None:
        for size in PAYLOAD_SIZES:
            for firmware_mode in (1, 2, 3):
                path = firmware_dir / f"payload{size}_mode{firmware_mode}.elf"
                data = path.read_bytes()
                if not data.startswith(b"\x7fELF"):
                    raise ValueError(f"Not an ELF file: {path}")
                binaries.append((path.name, data))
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
                data = data.replace(b"Validating C applications and MPU syscall gate",
                                    b"Validating Linorobot2 control worker")
            if path == "2_flash_and_rtt.ps1":
                data = data.replace(b"'tools/capture_rtt.py') $Firmware", b"'tools/capture_rtt.py')")
            if path == "Core/Inc/benchmark_config.h":
                data, replaced = re.subn(rb"(?m)^#define BENCH_MODE [123]\b",
                                         f"#define BENCH_MODE {mode}".encode(), data)
                if replaced != 1:
                    raise ValueError("Expected one default BENCH_MODE in the board support")
                data, replaced = re.subn(rb"(?m)^#define BENCH_PAYLOAD_BYTES \d+\b",
                                         f"#define BENCH_PAYLOAD_BYTES {payload_bytes}".encode(), data)
                if replaced != 1:
                    raise ValueError("Expected one default BENCH_PAYLOAD_BYTES in the board support")
                data = re.sub(rb"(?m)^#define BENCH_PROFILE [01]\b", b"#define BENCH_PROFILE 1", data)
            result.writestr(f"{NAME}/{path}", data)

        for path in ("README.md", "3_run_sweep.ps1", "replay.py", "tools/capture_rtt.py", "tools/report_profile.py",
                     "tools/profile_chart.py", "tools/verify_linorobot.py"):
            result.write(HERE / path, f"{NAME}/{path}")
        for file in ("sfi_verify.py", "verify_worker.py", "verify_worker.ps1"):
            verifier = (ROOT / "opt3/tools" / file).read_bytes()
            if file == "verify_worker.ps1":
                verifier = verifier.replace(b"'verify_worker.py'", b"'verify_linorobot.py'")
            result.writestr(f"{NAME}/tools/{file}", verifier)
        result.writestr(f"{NAME}/run_replay_wsl.sh", (HERE / "run_replay_wsl.sh").read_bytes().replace(b"\r\n", b"\n"))
        result.write(HERE / "linorobot_control.h", f"{NAME}/Core/Inc/linorobot_control.h")
        result.write(HERE / "linorobot_control.c", f"{NAME}/Core/Src/linorobot_control.c")
        result.write(HERE / "linorobot_sfi.h", f"{NAME}/Core/Inc/linorobot_sfi.h")
        result.write(HERE / "linorobot_sfi.c", f"{NAME}/Core/Src/linorobot_sfi.c")
        license_path = ROOT / "research/microros-workloads/linorobot2-humble/LICENSE"
        result.write(license_path, f"{NAME}/LICENSE-Linorobot2")
        for filename, binary in binaries:
            # Write after the sources so the flash script accepts extracted binaries.
            result.writestr(f"{NAME}/firmware/{filename}", binary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / f"{NAME}_source.zip")
    parser.add_argument("--ref", default="HEAD", help="Git ref supplying opt3 board support")
    parser.add_argument("--mode", type=int, choices=(1, 2, 3), default=1, help="1 Baseline, 2 MPU, 3 SFI")
    parser.add_argument("--payload-bytes", type=int, choices=PAYLOAD_SIZES, default=64)
    parser.add_argument("--firmware-dir", type=Path, help="Directory with all 24 built ELF files")
    args = parser.parse_args()
    compose(args.output, args.ref, args.mode, args.payload_bytes, args.firmware_dir)
    print(args.output.resolve())
