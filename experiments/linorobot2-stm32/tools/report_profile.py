"""Validate paired RTT and host replay and compare matching control profiles."""
import argparse
import csv
from decimal import Decimal
from pathlib import Path
import re

from profile_chart import write_html


BOARD_TOTAL = "board_total"
PAYLOAD_SIZES = (64, 96, 128, 256, 512, 1024, 2048, 4096)
PHASES = (
    "receive_executor_other", "receive_uart_read", "receive_uart_write", "receive_allocator",
    "command_validation", "dispatch_input_copy", "control_dispatch_and_gates", "mpu_svc_entry",
    "mpu_svc_exit", "kinematics", "wheel_pid", "odometry", "pack_odometry", "publish_rcl_other",
    "publish_uart_read", "publish_uart_write", "publish_allocator",
)
BOOT = ("lowfat_init", "control_allocation", "control_task_create", "ros_setup")
PAYLOAD_PHASES = ("unpack_command_payload", "pad_odometry_payload")
REPORT_FIELDS = ("scope", "phase", "mode", "payload_bytes", "samples", "mean_us", "share_of_board_total_pct")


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
    match = re.findall(
        r"^\[LINOROBOT PROFILE\] version=1 mode=([123]) hz=(\d+) samples=(\d+) "
        r"timer_pair_cycles=(\d+)(?: payload_bytes=(\d+))?$",
        text, re.M,
    )
    if len(match) != 1:
        raise ValueError("Expected one Linorobot2 profile header")
    mode, hz, samples, timer_pair = map(int, match[0][:4])
    payload = match[0][4]
    if payload and int(payload) not in PAYLOAD_SIZES:
        raise ValueError("Unsupported Linorobot2 payload size")
    phases = PHASES + PAYLOAD_PHASES if payload else PHASES
    if hz <= 0 or samples != 100 or not re.search(
        rf"^\[BENCH DONE\] workload=linorobot2 mode={mode} valid=YES$", text, re.M
    ):
        raise ValueError("Expected 100 valid measurements for the declared mode")
    if payload and mode == 2 and not re.search(
        r"^\[LINOROBOT MPU\] tune_stage=\d+ trim_mask=\d+ stack_bytes=\d+ lowfat_bytes=\d+ PASS$",
        text, re.M,
    ):
        raise ValueError("Missing live MPU configuration check")
    if mode == 3 and not re.search(r"^\[LINOROBOT SFI\] checked_private_accesses=[1-9]\d*$", text, re.M):
        raise ValueError("Missing measured SFI checks")

    totals = {}
    for record_mode, name, count, cycles in re.findall(r"^LINOCSV,(\d+),(\w+),(\d+),(\d+)$", text, re.M):
        if int(record_mode) != mode or int(count) != samples or name in totals:
            raise ValueError(f"Inconsistent measurement row {name}")
        totals[name] = int(cycles)
    if set(totals) != {*phases, BOARD_TOTAL}:
        raise ValueError("Missing or unknown board phases")
    total = totals[BOARD_TOTAL]
    if total == 0 or total != sum(totals[name] for name in phases):
        raise ValueError("Exclusive board phases do not reconcile")

    host_rows = read_csv(host_path)
    if any(row.get("payload_bytes", "") != payload for row in host_rows):
        raise ValueError("Host and board payload sizes differ")
    measured = [row for row in host_rows if row["phase"] == "measured"]
    if [int(row["round"]) for row in measured] != list(range(11, 11 + samples)):
        raise ValueError("Host replay must contain measured rounds 11–110")
    elapsed = [Decimal(row["host_round_trip_us"]) for row in measured]
    if any(not value.is_finite() or value <= 0 for value in elapsed):
        raise ValueError("Host replay has invalid durations")
    records = []

    def append(scope, phase, mean_us, count=samples, pct=None):
        records.append(dict(scope=scope, phase=phase, mode=mode, payload_bytes=payload, samples=count, mean_us=decimal_text(mean_us),
                            share_of_board_total_pct="" if pct is None else decimal_text(pct)))

    def to_us(cycles, count):
        return Decimal(cycles) * 1_000_000 / hz / count

    append("host", "host_round_trip", sum(elapsed) / samples)
    for name in (*phases, BOARD_TOTAL):
        append("board_steady", name, to_us(totals[name], samples), pct=Decimal(totals[name]) * 100 / total)
    boot = re.findall(r"^\[LINOROBOT BOOT\] hz=(\d+) lowfat_init=(\d+) control_allocation=(\d+) control_task_create=(\d+) ros_setup=(\d+)$", text, re.M)
    if len(boot) != 1 or int(boot[0][0]) != hz:
        raise ValueError("Missing or incompatible Linorobot2 startup measurements")
    for name, value in zip(BOOT, boot[0][1:], strict=True):
        append("board_startup", name, to_us(int(value), 1), count=1)
    append("calibration", "timer_pair", to_us(timer_pair, 1), count=1)
    write_csv(output_path, REPORT_FIELDS, records)
    print(f"Saved {output_path}")


def compare(baseline, mpu, output, sfi=None):
    chart = output.with_suffix(".html")
    if chart.exists() or output.exists():
        raise FileExistsError("Choose a new output CSV path for this comparison")
    inputs = [read_csv(path) for path in (baseline, mpu, sfi) if path is not None]
    core = [{(row["scope"], row["phase"]): row for row in rows if row["scope"] != "calibration"} for rows in inputs]
    for idx, (rows, indexed) in enumerate(zip(inputs, core, strict=True), 1):
        if any(int(row["mode"]) != idx for row in rows) or len(indexed) != len(rows) - 1:
            raise ValueError("Use Baseline (mode 1), MPU (mode 2), and optional SFI (mode 3) profiles")
    payloads = {row.get("payload_bytes", "") for rows in inputs for row in rows}
    if len(payloads) != 1:
        raise ValueError("Incompatible payload sizes")
    payload = payloads.pop()
    if any(rows.keys() != core[0].keys() for rows in core[1:]):
        raise ValueError("Incompatible measurement scopes")
    if any(len({rows[key]["samples"] for rows in core}) != 1 for key in core[0]):
        raise ValueError("Incompatible sample counts")

    def means(key):
        return tuple(Decimal(rows[key]["mean_us"]) for rows in core)

    base_total = means(("board_steady", BOARD_TOTAL))[0]
    phases = {key for key in core[0] if key[0] == "board_steady" and key[1] != BOARD_TOTAL}
    positive_totals = [
        sum(max(0, values[index] - values[0]) for values in map(means, phases))
        for index in range(1, len(inputs))
    ]
    fields = ["payload_bytes", "scope", "phase", "baseline_mean_us", "mpu_mean_us", "mpu_delta_us",
              "delta_pct_of_baseline_board_total", "share_of_positive_board_deltas_pct"]
    if sfi is not None:
        fields.extend(("sfi_mean_us", "sfi_delta_us", "sfi_delta_pct_of_baseline_board_total",
                       "sfi_share_of_positive_board_deltas_pct"))
    rows = []
    for key in core[0]:
        scope, phase = key
        bl, mp, *others = means(key)
        delta = mp - bl
        row = dict(
            payload_bytes=payload, scope=scope, phase=phase,
            baseline_mean_us=decimal_text(bl), mpu_mean_us=decimal_text(mp),
            mpu_delta_us=decimal_text(delta),
            delta_pct_of_baseline_board_total=decimal_text(delta * 100 / base_total) if scope == "board_steady" else "",
            share_of_positive_board_deltas_pct=decimal_text(max(delta, 0) * 100 / positive_totals[0])
            if key in phases and positive_totals[0] else "",
        )
        if others:
            sf = others[0]
            delta = sf - bl
            row.update(
                sfi_mean_us=decimal_text(sf), sfi_delta_us=decimal_text(delta),
                sfi_delta_pct_of_baseline_board_total=decimal_text(delta * 100 / base_total)
                if scope == "board_steady" else "",
                sfi_share_of_positive_board_deltas_pct=decimal_text(max(delta, 0) * 100 / positive_totals[1])
                if key in phases and positive_totals[1] else "",
            )
        rows.append(row)
    write_csv(output, fields, rows)
    write_html(chart, rows)
    print(f"Saved {output}")
    print(f"Saved {chart}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("mpu", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sfi", type=Path)
    args = parser.parse_args()
    compare(args.baseline, args.mpu, args.output, args.sfi)
