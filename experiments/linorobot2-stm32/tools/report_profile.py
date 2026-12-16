"""Validate a paired RTT and host replay, and compare the two control profiles."""
import argparse
import csv
from decimal import Decimal
from pathlib import Path
import re

from profile_chart import write_html


BOARD_TOTAL = "board_total"
PHASES = (
    "receive_executor_other", "receive_uart_read", "receive_uart_write", "receive_allocator",
    "command_validation", "dispatch_input_copy", "control_dispatch_and_gates", "mpu_svc_entry",
    "mpu_svc_exit", "kinematics", "wheel_pid", "odometry", "pack_odometry", "publish_rcl_other",
    "publish_uart_read", "publish_uart_write", "publish_allocator",
)
BOOT = ("lowfat_init", "control_allocation", "control_task_create", "ros_setup")
REPORT_FIELDS = ("scope", "phase", "mode", "samples", "mean_us", "share_of_board_total_pct")


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as source:
        return list(csv.DictReader(source))


def write_csv(path, fields, records):
    with path.open("x", newline="", encoding="utf-8-sig") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)


def decimal_text(value):
    return f"{value:.9f}"


def write_report(rtt_path, host_path, output_path):
    text = rtt_path.read_text(encoding="utf-8", errors="replace")
    match = re.findall(r"^\[LINOROBOT PROFILE\] version=1 mode=([12]) hz=(\d+) samples=(\d+) timer_pair_cycles=(\d+)$", text, re.M)
    if len(match) != 1:
        raise ValueError("Expected one Linorobot2 profile header")
    mode, hz, samples, timer_pair = map(int, match[0])
    if hz <= 0 or samples != 100 or not re.search(
        rf"^\[BENCH DONE\] workload=linorobot2 mode={mode} valid=YES$", text, re.M
    ):
        raise ValueError("Expected 100 valid measurements for the declared mode")

    totals = {}
    for record_mode, name, count, cycles in re.findall(r"^LINOCSV,(\d+),(\w+),(\d+),(\d+)$", text, re.M):
        if int(record_mode) != mode or int(count) != samples or name in totals:
            raise ValueError(f"Inconsistent measurement row {name}")
        totals[name] = int(cycles)
    if set(totals) != {*PHASES, BOARD_TOTAL}:
        raise ValueError("Missing or unknown board phases")
    total = totals[BOARD_TOTAL]
    if total == 0 or total != sum(totals[name] for name in PHASES):
        raise ValueError("Exclusive board phases do not reconcile")

    measured = [row for row in read_csv(host_path) if row["phase"] == "measured"]
    if [int(row["round"]) for row in measured] != list(range(11, 11 + samples)):
        raise ValueError("Host replay must contain measured rounds 11–110")
    elapsed = [Decimal(row["host_round_trip_us"]) for row in measured]
    if any(not value.is_finite() or value <= 0 for value in elapsed):
        raise ValueError("Host replay has invalid durations")
    records = []

    def append(scope, phase, mean_us, count=samples, pct=None):
        records.append(dict(scope=scope, phase=phase, mode=mode, samples=count, mean_us=decimal_text(mean_us),
                            share_of_board_total_pct="" if pct is None else decimal_text(pct)))

    def to_us(cycles, count):
        return Decimal(cycles) * 1_000_000 / hz / count

    append("host", "host_round_trip", sum(elapsed) / samples)
    for name in (*PHASES, BOARD_TOTAL):
        append("board_steady", name, to_us(totals[name], samples), pct=Decimal(totals[name]) * 100 / total)
    boot = re.findall(r"^\[LINOROBOT BOOT\] hz=(\d+) lowfat_init=(\d+) control_allocation=(\d+) control_task_create=(\d+) ros_setup=(\d+)$", text, re.M)
    if len(boot) != 1 or int(boot[0][0]) != hz:
        raise ValueError("Missing or incompatible Linorobot2 startup measurements")
    for name, value in zip(BOOT, boot[0][1:], strict=True):
        append("board_startup", name, to_us(int(value), 1), count=1)
    append("calibration", "timer_pair", to_us(timer_pair, 1), count=1)
    write_csv(output_path, REPORT_FIELDS, records)
    print(f"Saved {output_path}")


def compare(baseline, mpu, output):
    chart = output.with_suffix(".html")
    if chart.exists() or output.exists():
        raise FileExistsError("Choose a new output CSV path for this comparison")
    inputs = [read_csv(baseline), read_csv(mpu)]
    core = [{(row["scope"], row["phase"]): row for row in rows if row["scope"] != "calibration"} for rows in inputs]
    for idx, (rows, indexed) in enumerate(zip(inputs, core, strict=True), 1):
        if any(int(row["mode"]) != idx for row in rows) or len(indexed) != len(rows) - 1:
            raise ValueError("Use Baseline (mode 1) first and MPU (mode 2) second")
    if core[0].keys() != core[1].keys():
        raise ValueError("Incompatible measurement scopes")

    def means(key):
        return tuple(Decimal(rows[key]["mean_us"]) for rows in core)

    base_total, _ = means(("board_steady", BOARD_TOTAL))
    deltas = {key: means(key)[1] - means(key)[0] for key in core[0]}
    positive_total = sum(max(deltas[("board_steady", phase)], 0) for phase in PHASES)
    fields = ("scope", "phase", "baseline_mean_us", "mpu_mean_us", "mpu_delta_us",
              "delta_pct_of_baseline_board_total", "share_of_positive_board_deltas_pct")
    rows = []
    for key in core[0]:
        scope, phase = key
        bl, mp = means(key)
        delta = deltas[key]
        rows.append(dict(
            scope=scope, phase=phase, baseline_mean_us=decimal_text(bl), mpu_mean_us=decimal_text(mp),
            mpu_delta_us=decimal_text(delta),
            delta_pct_of_baseline_board_total=decimal_text(delta * 100 / base_total) if scope == "board_steady" else "",
            share_of_positive_board_deltas_pct=decimal_text(max(delta, 0) * 100 / positive_total)
            if scope == "board_steady" and phase in PHASES and positive_total else "",
        ))
    write_csv(output, fields, rows)
    write_html(chart, rows)
    print(f"Saved {output}")
    print(f"Saved {chart}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("mpu", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    compare(args.baseline, args.mpu, args.output)
