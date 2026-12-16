"""Capture RTT and start WSL replay in the same terminal after board readiness."""
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
from threading import Thread
from time import monotonic

from report_profile import PAYLOAD_SIZES, write_report


WSL = ["wsl.exe", "-d", "Ubuntu-22.04", "--exec"]


def stop(process):
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def read_lines(stream, lines):
    with stream:
        for line in stream:
            lines.put(line)
    lines.put(None)


def capture():
    root = Path(__file__).resolve().parents[1]
    directory = root / "logs"
    directory.mkdir(exist_ok=True)
    run_id = f"{datetime.now():%Y%m%d_%H%M%S_%f}"
    path = directory / f"linorobot2_{run_id}.log"
    host_path = directory / f"linorobot2_host_{run_id}.csv"
    replay_log = directory / f"linorobot2_replay_{run_id}.log"
    report_path = directory / f"linorobot2_profile_{run_id}.csv"
    script = subprocess.check_output(
        [*WSL, "wslpath", "-a", "-u", (root / "run_replay_wsl.sh").as_posix()],
        text=True, timeout=15,
    ).strip()
    print(f"Saving RTT to {path}", flush=True)
    reader = subprocess.Popen(
        [sys.executable, "-u", "-m", "pyocd", "rtt", "-t", "cortex_m", "-M", "attach",
         "-a", "0x20000000", "-s", "0x30000"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    lines = Queue()
    Thread(target=read_lines, args=(reader.stdout, lines), daemon=True).start()
    replay = None
    try:
        deadline = monotonic() + 60
        with path.open("xb") as log, replay_log.open("xb") as host_log:
            while monotonic() < deadline:
                if replay is not None and replay.poll() not in (None, 0):
                    raise RuntimeError(f"Replay failed. See {replay_log}")
                try:
                    line = lines.get(timeout=0.25)
                except Empty:
                    continue
                if line is None:
                    raise RuntimeError("RTT reader exited before completion")
                log.write(line)
                log.flush()
                print(line.decode(errors="replace"), end="", flush=True)
                if b"[LINOROBOT READY]" in line and replay is None:
                    fields = dict(re.findall(rb"(\w+)=(\d+)", line))
                    size = int(fields[b"payload_bytes"]) if b"payload_bytes" in fields else None
                    if size is not None and size not in PAYLOAD_SIZES:
                        raise ValueError(f"Unsupported firmware payload size {size}")
                    replay_timeout = 480 if size is not None and size >= 1024 else 150
                    replay = subprocess.Popen([*WSL, "bash", script, run_id, str(size or ""), str(replay_timeout)],
                                              stdout=host_log, stderr=subprocess.STDOUT)
                    deadline = monotonic() + replay_timeout + 20
                if b"[BENCH ERROR]" in line:
                    raise RuntimeError(f"Firmware reported an error. See {path}")
                if b"[BENCH DONE]" in line:
                    if replay is None or b"valid=YES" not in line:
                        raise RuntimeError(f"Incomplete measurement. See {path}")
                    break
            else:
                raise TimeoutError(f"Timed out waiting for Linorobot2. See {path} and {replay_log}")
        if replay.wait(timeout=15) != 0:
            raise RuntimeError(f"Replay verification failed. See {replay_log}")
        print(replay_log.read_text(encoding="utf-8", errors="replace"), end="")
        write_report(path, host_path, report_path)
        return 0
    except (KeyboardInterrupt, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        stop(reader)
        stop(replay)


if __name__ == "__main__":
    sys.exit(capture())
