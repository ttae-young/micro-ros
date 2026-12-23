"""Build the three FreeRTOS benchmark modes with a common 9216-byte memory layout."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess
import sys


SOURCE = Path(__file__).resolve().parents[1]
REPO = SOURCE.parent
SIZES = (64, 96, 128, 256, 512, 1024, 2048, 4096, 9216)
PROJECT = "freertos_app_payload"
LIB = Path("micro_ros_stm32cubemx_utils/microros_static_library_ide/libmicroros")


def set_define(path, name, value):
    original = path.read_text(encoding="utf-8")
    updated, count = re.subn(rf"(?m)^(#define\s+{name}\s+)\d+U?\b",
                             lambda match: match[1] + str(value), original)
    if count != 1:
        raise ValueError(f"Expected one definition of {name} in {path}")
    path.write_text(updated, encoding="utf-8")


def copy_project(destination, files, mode, size):
    destination.mkdir(parents=True)
    for relative in files:
        source = SOURCE / relative
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    config = destination / "Core/Inc/benchmark_config.h"
    set_define(config, "BENCH_MAX_PAYLOAD_BYTES", 9216)
    set_define(config, "BENCH_MODE", mode)
    set_define(config, "BENCH_PAYLOAD_BYTES", size)
    set_define(destination / LIB / "include/uxr/client/config.h",
               "UXR_CONFIG_CUSTOM_TRANSPORT_MTU", 3136)
    shutil.copy2(SOURCE / "tools/libmicroros_9216.a", destination / LIB / "libmicroros.a")


def run_build(ide, workspace, project, log, *, first):
    command = [str(ide), "-nosplash", "-application", "org.eclipse.cdt.managedbuilder.core.headlessbuild",
               "-data", str(workspace)]
    if first:
        command += ["-import", str(project)]
    command += ["-build", f"{PROJECT}/Debug"]
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(command, check=True, stdout=output, stderr=subprocess.STDOUT)


def build(output, sizes, ide):
    from datetime import datetime

    # The source checkout already contains everything needed to build.
    # Git need not be installed in the user's PowerShell environment.
    directories = (".settings", "Core", "Drivers", "Middlewares",
                   "micro_ros_stm32cubemx_utils", "tools")
    files = [path.relative_to(SOURCE) for path in SOURCE.iterdir() if path.is_file()]
    for directory in directories:
        files.extend(path.relative_to(SOURCE) for path in (SOURCE / directory).rglob("*")
                     if path.is_file() and "__pycache__" not in path.parts)
    files = [name for name in files if name != Path("tools/libmicroros_9216.a")]
    output.mkdir(parents=True, exist_ok=True)
    # A distinct build directory also preserves prior maps and build logs.
    session = output / "build" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    firmware = session / "firmware"
    firmware.mkdir(parents=True)
    for mode in (1, 2, 3):
        project = session / f"mode{mode}"
        workspace = session / f"workspace{mode}"
        copy_project(project, files, mode, sizes[0])
        for index, size in enumerate(sizes):
            if index:
                set_define(project / "Core/Inc/benchmark_config.h", "BENCH_PAYLOAD_BYTES", size)
            log = session / f"payload{size}_mode{mode}.build.log"
            print(f"Building {size} B, mode {mode}. Log: {log}", flush=True)
            run_build(ide, workspace, project, log, first=(index == 0))
            elf = project / "Debug" / f"{PROJECT}.elf"
            subprocess.run([sys.executable, str(project / "tools/verify_worker.py"), str(elf)], check=True)
            name = f"payload{size}_mode{mode}"
            shutil.copy2(elf, firmware / f"{name}.elf")
            shutil.copy2(elf.with_suffix(".map"), firmware / f"{name}.map")

    # Publish the complete set only after all requested builds have passed.
    # Use a fresh runner for each build to keep logs/ELFs from different layouts separate.
    runner = session / "run"
    copy_project(runner, files, 1, sizes[0])
    shutil.copytree(firmware, runner / "firmware", copy_function=shutil.copyfile)
    print(f"\nBuild complete. Run from: {runner}", flush=True)
    (output / "latest_run.txt").write_text(str(runner), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", choices=SIZES, default=[9216])
    parser.add_argument("--all-sizes", action="store_true")
    parser.add_argument("--output", type=Path, default=REPO / "freertos_app_payload_9216")
    parser.add_argument("--ide", type=Path)
    args = parser.parse_args()
    ide = args.ide or next(iter(sorted(Path("C:/ST").glob("STM32CubeIDE*/STM32CubeIDE/stm32cubeidec.exe"),
                                       reverse=True)), None)
    if ide is None or not ide.is_file():
        parser.error("STM32CubeIDE not found. Use --ide with the path to stm32cubeidec.exe.")
    build(args.output.resolve(), SIZES if args.all_sizes else tuple(dict.fromkeys(args.sizes)), ide.resolve())
