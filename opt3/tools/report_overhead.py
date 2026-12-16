"""Generate per-phase CSV tables and an offline stacked overhead chart."""

import argparse
import csv
import math
import re
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from pathlib import Path

from compare_overhead import parse as parse_run


MODE_NAMES = ("Baseline", "Ours (MPU)", "SFI")
TOTAL_METRIC = "pub_request_to_all_done"
PHASE_LABELS = {
    "publisher_app": "발행 태스크 앱 코드",
    "subscriber_app": "구독 태스크 앱 코드",
    "gate_bookkeeping": "앱 게이트 상태 처리",
    "mpu_svc_entry": "MPU 시스템 호출 진입",
    "mpu_svc_exit": "MPU 시스템 호출 복귀",
    "mpu_fault_handler": "MPU 메모리 예외 처리",
    "direct_read_bookkeeping": "직접 읽기 상태 처리",
    "sfi_direct_read": "SFI 직접 읽기 접근 검사",
    "publish_rcl_xrce": "발행 RCL/XRCE 처리·대기",
    "subscriber_spin_rcl_xrce": "구독 RCL/XRCE 처리·대기",
    "uart_tx_driver": "UART 송신 드라이버",
    "uart_rx_copy": "UART 수신 버퍼 복사",
    "allocator_callbacks": "할당자 콜백",
    "worker_dispatch": "FreeRTOS 태스크 디스패치",
    "controller_residual": "제어 태스크 및 잔여 시간",
    "allocator_init": "할당자 초기화",
    "object_allocation": "객체 할당",
    "object_bounds": "객체 경계 설정",
    "worker_create": "태스크 생성",
    "ros_setup": "ROS 엔티티 설정",
    "ros_allocator_callbacks": "ROS 설정 중 할당자 콜백",
    "agent_ping_wait": "Agent 응답 대기",
}
COLORS = (
    "#4477aa", "#cc6677", "#228833", "#dc991c", "#aa3377", "#2296a2",
    "#8876b0", "#9a6437", "#d17b5d", "#546571", "#6e8c3b", "#d6ad31",
    "#2371a0", "#999933", "#ae6081", "#5c7973",
)
APP_PHASES = {
    "publisher_app", "subscriber_app", "gate_bookkeeping", "mpu_svc_entry",
    "mpu_svc_exit", "mpu_fault_handler", "direct_read_bookkeeping",
    "sfi_direct_read", "worker_dispatch",
}


@dataclass
class Run:
    payload: int
    check_all: str
    direct_read: str
    clock_hz: int
    rounds: int
    phases: tuple
    setup: tuple
    sampled: tuple
    totals: tuple

    @property
    def label(self):
        return f"{self.payload} B · check_all={self.check_all} · direct_read={self.direct_read}"


def profile_records(path, mode):
    data = path.read_bytes()
    encoding = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    records = {"PROFILE": {}, "PROFILE_SETUP": {}, "PROFILE_SAMPLE": {}}
    for row in csv.reader(data.decode(encoding).splitlines()):
        if not row or row[0] not in records:
            continue
        tag = row[0]
        header = ["sampled_calls", "total_calls", "sampled_cycles"] if tag == "PROFILE_SAMPLE" else [
            "count", "total_cycles"
        ]
        if row[1:] == ["mode", "phase", *header]:
            continue
        if len(row) != 3 + len(header):
            raise ValueError(f"{path.name}: malformed {tag} row")
        _, row_mode, phase, *values = row
        if row_mode != mode or not re.fullmatch(r"[a-z][a-z0-9_]*", phase):
            raise ValueError(f"{path.name}: invalid {tag} mode or phase")
        if phase in records[tag] or phase == "total":
            raise ValueError(f"{path.name}: conflicting {tag} phase {phase}")
        if any(not value.isdigit() for value in values):
            raise ValueError(f"{path.name}: invalid {tag} count or cycles in {phase}")
        numbers = tuple(map(int, values))
        if tag == "PROFILE_SAMPLE":
            sampled, calls, cycles = numbers
            if sampled > calls or (sampled == 0 and cycles != 0):
                raise ValueError(f"{path.name}: inconsistent sampling counts in {phase}")
        records[tag][phase] = numbers
    if not records["PROFILE"]:
        raise ValueError(f"{path.name}: missing PROFILE data; run the instrumented firmware")
    return records["PROFILE"], records["PROFILE_SETUP"], records["PROFILE_SAMPLE"]


def load_group(paths):
    parsed = [parse_run(path) for path in paths]
    ids = [run[0][0] for run in parsed]
    if ids != ["1", "2", "3"]:
        raise ValueError("pass Baseline, MPU, then SFI logs in each --run")
    if any(run[0][1] != parsed[0][0][1] or run[1] != parsed[0][1] for run in parsed):
        raise ValueError("subscriber count, firmware or workload configuration differs across modes")

    config = parsed[0][1]
    clock, _, rounds = map(int, config[:3])
    payload = re.match(r"bytes=(\d+)\s+check_all=([01])(?:\s|$)", config[3])
    if not payload or clock <= 0 or rounds <= 0:
        raise ValueError("missing or invalid payload, CPU clock or measured interval count")

    measured, setup, sampled, totals = [], [], [], []
    for path, mode, (_, _, unprofiled) in zip(paths, ids, parsed):
        phases, startup, observations = profile_records(path, mode)
        count, total = unprofiled.get(TOTAL_METRIC, (0, 0))
        if count != rounds or total <= 0:
            raise ValueError(f"{path.name}: invalid {TOTAL_METRIC} sample count or cycles")
        if any(n != rounds for n, _ in phases.values()):
            raise ValueError(f"{path.name}: a PROFILE count differs from the measured round count")
        phase_sum = sum(cycles for _, cycles in phases.values())
        if phase_sum != total:
            raise ValueError(f"{path.name}: PROFILE sum {phase_sum} does not equal E2E cycles {total}")
        measured.append(phases)
        setup.append(startup)
        sampled.append(observations)
        totals.append(total)

    if any(phases.keys() != measured[0].keys() for phases in measured):
        raise ValueError("measured phase identifiers differ across modes")
    if any(phases.keys() != setup[0].keys() for phases in setup):
        raise ValueError("setup phase identifiers differ across modes")
    return Run(int(payload[1]), payload[2], config[6], clock, rounds,
               tuple(measured), tuple(setup), tuple(sampled), tuple(totals))


def phase_name(phase):
    return PHASE_LABELS.get(phase, phase.replace("_", " ").capitalize())


def cycle_percent(value, denominator):
    return Decimal(100 * value) / denominator if denominator else None


def overhead_rows(run):
    phases = [
        (phase, tuple(mode[phase][1] for mode in run.phases))
        for phase in run.phases[0]
    ]
    positive = [
        sum(max(0, cycles[mode] - cycles[0]) for _, cycles in phases)
        for mode in (1, 2)
    ]
    us_per_cycle_round = Decimal(1_000_000) / (run.clock_hz * run.rounds)
    for phase, cycles in [*phases, ("total", run.totals)]:
        deltas = tuple(value - cycles[0] for value in cycles[1:])
        yield dict(
            payload_bytes=run.payload,
            check_all=run.check_all,
            direct_read=run.direct_read,
            phase=phase,
            measured_rounds=run.rounds,
            baseline_total_cycles=cycles[0],
            mpu_total_cycles=cycles[1],
            sfi_total_cycles=cycles[2],
            baseline_mean_us=cycles[0] * us_per_cycle_round,
            mpu_mean_us=cycles[1] * us_per_cycle_round,
            sfi_mean_us=cycles[2] * us_per_cycle_round,
            baseline_elapsed_share_pct=cycle_percent(cycles[0], run.totals[0]),
            mpu_elapsed_share_pct=cycle_percent(cycles[1], run.totals[1]),
            sfi_elapsed_share_pct=cycle_percent(cycles[2], run.totals[2]),
            mpu_delta_mean_us=deltas[0] * us_per_cycle_round,
            sfi_delta_mean_us=deltas[1] * us_per_cycle_round,
            mpu_delta_pct_of_baseline_e2e=cycle_percent(deltas[0], run.totals[0]),
            sfi_delta_pct_of_baseline_e2e=cycle_percent(deltas[1], run.totals[0]),
            mpu_positive_delta_share_pct=cycle_percent(max(0, deltas[0]), positive[0])
            if phase != "total" else None,
            sfi_positive_delta_share_pct=cycle_percent(max(0, deltas[1]), positive[1])
            if phase != "total" else None,
        )


def setup_rows(run):
    us_per_cycle = Decimal(1_000_000) / run.clock_hz
    for phase in run.setup[0]:
        baseline, mpu, sfi = (mode[phase] for mode in run.setup)
        yield dict(
            payload_bytes=run.payload,
            check_all=run.check_all,
            direct_read=run.direct_read,
            phase=phase,
            included_in_setup_phase="ros_setup" if phase == "ros_allocator_callbacks" else "",
            baseline_events=baseline[0],
            mpu_events=mpu[0],
            sfi_events=sfi[0],
            baseline_setup_us=baseline[1] * us_per_cycle,
            mpu_setup_us=mpu[1] * us_per_cycle,
            sfi_setup_us=sfi[1] * us_per_cycle,
            mpu_delta_us=(mpu[1] - baseline[1]) * us_per_cycle,
            sfi_delta_us=(sfi[1] - baseline[1]) * us_per_cycle,
        )


def sampled_rows(run):
    us_per_cycle = Decimal(1_000_000) / run.clock_hz
    for mode, phase_records in zip(MODE_NAMES, run.sampled):
        for phase, (sample_count, call_count, cycles) in phase_records.items():
            mean = cycles * us_per_cycle / sample_count if sample_count else None
            yield dict(
                payload_bytes=run.payload,
                check_all=run.check_all,
                direct_read=run.direct_read,
                phase=phase,
                mode=mode,
                measured_rounds=run.rounds,
                sampled_calls=sample_count,
                total_calls=call_count,
                sampled_cycles=cycles,
                mean_sampled_us_per_call=mean,
                estimated_nested_us_per_round=mean * call_count / run.rounds
                if mean is not None else None,
            )


def write_csv(path, rows):
    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: f"{value:.6f}" if isinstance(value, Decimal) else value
                for key, value in row.items()
            })


def stacked_chart(sections, app_only=False):
    # Every bar uses the same signed scale. Negative and positive segments stack
    # independently, so large cancellation does not disguise either side.
    bars = []
    all_phases = dict.fromkeys(
        row["phase"] for _, rows in sections for row in rows if row["phase"] != "total"
    )
    colors = {phase: COLORS[index % len(COLORS)] for index, phase in enumerate(all_phases)}
    phases = [phase for phase in all_phases if not app_only or phase in APP_PHASES]
    axis_title = "앱·보호·디스패치 구간의 Baseline 합계 대비 증감율" if app_only else (
        "Baseline 전체 시간 대비 구간별 증감율"
    )
    chart_id = "app-chart" if app_only else "e2e-chart"
    for run, rows in sections:
        phases_in_run = [row for row in rows if row["phase"] in phases]
        denominator = sum(row["baseline_total_cycles"] for row in phases_in_run)
        if not denominator:
            continue
        for mode, name in zip(("mpu", "sfi"), MODE_NAMES[1:]):
            bars.append((f"{run.label} · {name}", [
                (row["phase"], float(cycle_percent(
                    row[f"{mode}_total_cycles"] - row["baseline_total_cycles"], denominator
                )))
                for row in phases_in_run
            ]))

    if not bars:
        return "<p>Baseline 기준 시간이 0인 구간은 배율을 계산할 수 없습니다.</p>"
    left = min(sum(min(0, value) for _, value in bar) for _, bar in bars)
    right = max(sum(max(0, value) for _, value in bar) for _, bar in bars)
    if left == right:
        return "<p>모든 측정 구간의 시간이 Baseline과 같았습니다.</p>"
    step = 10 ** math.floor(math.log10((right - left) / 5))
    if (right - left) / step > 8:
        step *= 2 if (right - left) / step <= 16 else 5
    left_tick = math.floor(left / step)
    right_tick = math.ceil(right / step)
    left, right = left_tick * step, right_tick * step
    plot_x, plot_width = 370, 665
    scale = plot_width / (right - left)
    plot_height = 37 * len(bars)
    svg = [
        f'<svg viewBox="0 0 1080 {plot_height + 65}" role="img" aria-labelledby="{chart_id}">',
        f'<title id="{chart_id}">{axis_title}</title>',
    ]
    for tick in range(left_tick, right_tick + 1):
        value = tick * step
        x = plot_x + (value - left) * scale
        color = "#48596b" if tick == 0 else "#dae0e6"
        svg.append(f'<path d="M{x:.2f} 10v{plot_height}" stroke="{color}"/>')
        svg.append(f'<text x="{x:.2f}" y="{plot_height + 34}" text-anchor="middle">{value:g}%</text>')
    for index, (label, bar) in enumerate(bars):
        y = 17 + 37 * index
        svg.append(f'<text x="{plot_x - 12}" y="{y + 15}" text-anchor="end">{escape(label)}</text>')
        positive, negative = 0.0, 0.0
        for phase, value in bar:
            if value == 0:
                continue
            start = positive if value > 0 else negative + value
            if value > 0:
                positive += value
            else:
                negative += value
            x = plot_x + (start - left) * scale
            width = abs(value) * scale
            description = escape(f"{label} · {phase_name(phase)} · {value:+.6f}%")
            svg.append(
                f'<rect x="{x:.4f}" y="{y}" width="{width:.4f}" height="20" fill="{colors[phase]}">'
                f'<title>{description}</title></rect>'
            )
    svg.append("</svg>")
    legend = "".join(
        f'<li><span style="background:{colors[phase]}"></span>{escape(phase_name(phase))}</li>'
        for phase in phases
    )
    return "".join(svg) + f'<ul class="legend">{legend}</ul>'


def measurement_table(rows):
    header = (
        "<tr><th>측정 구간</th><th>Baseline<br>µs/회</th><th>Ours (MPU)<br>µs/회</th>"
        "<th>SFI<br>µs/회</th><th>MPU 차이<br>전체 대비 %</th>"
        "<th>SFI 차이<br>전체 대비 %</th><th>MPU<br>양의 증가 비중</th>"
        "<th>SFI<br>양의 증가 비중</th></tr>"
    )
    cells = []
    for row in rows:
        phase = row["phase"]
        label = "전체 시간" if phase == "total" else phase_name(phase)
        values = [f'{row[f"{mode}_mean_us"]:,.3f}' for mode in ("baseline", "mpu", "sfi")]
        values.extend(f'{row[f"{mode}_delta_pct_of_baseline_e2e"]:+.4f}%' for mode in ("mpu", "sfi"))
        for mode in ("mpu", "sfi"):
            value = row[f"{mode}_positive_delta_share_pct"]
            values.append(f"{value:.2f}%" if value is not None else "—")
        css = ' class="total"' if phase == "total" else ""
        cells.append(f'<tr{css}><th scope="row">{escape(label)}</th>' +
                     "".join(f"<td>{value}</td>" for value in values) + "</tr>")
    return f"<table><thead>{header}</thead><tbody>{''.join(cells)}</tbody></table>"


def largest_increases(rows):
    findings = []
    for mode, label in zip(("mpu", "sfi"), MODE_NAMES[1:]):
        key = f"{mode}_positive_delta_share_pct"
        increases = [row for row in rows if row[key] is not None and row[key] > 0]
        if increases:
            peak = max(increases, key=lambda row: row[key])
            findings.append(
                f"{label}에서 증가 비중이 가장 큰 구간은 {phase_name(peak['phase'])}"
                f"({peak[key]:.2f}%)입니다."
            )
    return "".join(f"<p>{escape(message)}</p>" for message in findings)


def startup_table(run):
    rows = list(setup_rows(run))
    if not rows:
        return ""
    result = [
        "<h3>초기 설정 시간 (µs)</h3>",
        "<table><thead><tr><th>측정 구간</th><th>Baseline</th><th>Ours (MPU)</th>"
        "<th>SFI</th></tr></thead><tbody>",
    ]
    for row in rows:
        label = phase_name(row["phase"])
        if row["included_in_setup_phase"]:
            label += " (ROS 엔티티 설정에 포함)"
        values = [f'{row[f"{mode}_setup_us"]:,.3f}' for mode in ("baseline", "mpu", "sfi")]
        result.append(f'<tr><th scope="row">{escape(label)}</th>' +
                      "".join(f"<td>{value}</td>" for value in values) + "</tr>")
    result.append("</tbody></table>")
    return "".join(result)


def write_html(path, sections, startup_present, sampled_present):
    tables = "".join(
        f"<details open><summary>{escape(run.label)} · {run.rounds}회</summary>"
        f"{largest_increases(rows)}{measurement_table(rows)}{startup_table(run)}</details>"
        for run, rows in sections
    )
    setup_link = (
        '<p><a href="profile_setup.csv">초기 설정 CSV</a>에는 측정 루프 이전의 시간이 들어 있습니다.</p>'
        if startup_present else ""
    )
    sample_link = (
        '<p><a href="profile_sampled.csv">SFI 읽기·쓰기 검사 표본 CSV</a>에는 앱 구간에 '
        "이미 포함된 검사 시간을 추정한 값이 들어 있습니다.</p>"
        if sampled_present else ""
    )
    path.write_text(f"""<!doctype html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>micro-ROS FreeRTOS 구간별 오버헤드</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;color:#18283a;background:#f4f7fa;margin:0}}
main{{max-width:1120px;margin:auto;padding:24px}}
h1{{margin:0}} h2{{font-size:1.2rem}}
section,details{{background:#fff;border:1px solid #d8e0e9;border-radius:8px;padding:16px;margin:16px 0}}
.legend{{display:flex;flex-wrap:wrap;gap:6px 20px;list-style:none;padding:0;font-size:0.9rem}}
.legend span{{display:inline-block;width:12px;height:12px;margin-right:6px}}
svg{{display:block;width:100%;font:13px system-ui,sans-serif;fill:#18283a}}
summary{{font-weight:650;cursor:pointer}} table{{width:100%;border-collapse:collapse;margin-top:12px}}
th,td{{border-bottom:1px solid #d8e0e9;padding:7px 9px}} th:first-child{{text-align:left}}
td{{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}}
thead,.total{{background:#e9eff6;font-weight:650}}
@media(max-width:700px){{details{{overflow-x:auto}}}}
</style>
<main>
<h1>micro-ROS FreeRTOS 구간별 오버헤드</h1>
<p><a href="profile.csv">구간별 측정 CSV 다운로드</a></p>
<section>
<h2>Baseline 전체 시간 대비 구간별 증감</h2>
<p>각 색의 길이는 같은 구간의 Baseline 대비 시간 차이를 Baseline 전체 시간으로
나눈 값입니다. 음수는 관측 시간이 줄어든 구간입니다. 구간별 증감을 더하면
전체 시간의 Baseline 대비 증감과 일치합니다.</p>
{stacked_chart(sections)}
</section>
<section>
<h2>앱·보호·디스패치 구간 확대</h2>
<p>이 그래프의 100%는 표시된 구간들의 Baseline 시간 합계입니다.</p>
{stacked_chart(sections, app_only=True)}
</section>
<h2>구간별 측정 시간</h2>
<p>양의 증가 비중은 시간이 늘어난 구간들의 차이 합계를 기준으로 계산합니다.
발행·구독 처리 시간에는 해당 호출이 대기한 시간이 들어 있습니다.
별도로 잰 UART 드라이버와 할당자 콜백 시간은 발행·구독 구간에서 차감했습니다.
계측 코드, UART 인터럽트와 호스트 스케줄링은 관측 시간에 영향을 줄 수 있습니다.</p>
{tables}
{setup_link}
{sample_link}
</main>
</html>
""", encoding="utf-8")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--run", action="append", type=Path, nargs=3, required=True,
                     metavar=("BASELINE_LOG", "MPU_LOG", "SFI_LOG"),
                     help="matched RTT logs for one payload; repeat for more payloads")
    cli.add_argument("--out-dir", type=Path, required=True)
    args = cli.parse_args()
    try:
        runs = [load_group(paths) for paths in args.run]
        keys = {(run.payload, run.check_all, run.direct_read) for run in runs}
        if len(keys) != len(runs):
            raise ValueError("multiple run groups use the same payload and workload flags")
        runs.sort(key=lambda run: (run.payload, run.check_all, run.direct_read))
        sections = [(run, list(overhead_rows(run))) for run in runs]
        startup = [row for run in runs for row in setup_rows(run)]
        samples = [row for run in runs for row in sampled_rows(run)]
        args.out_dir.mkdir(parents=True, exist_ok=True)
        write_csv(args.out_dir / "profile.csv", [row for _, rows in sections for row in rows])
        write_csv(args.out_dir / "profile_setup.csv", startup)
        write_csv(args.out_dir / "profile_sampled.csv", samples)
        write_html(args.out_dir / "profile.html", sections, bool(startup), bool(samples))
    except (ValueError, OSError) as error:
        cli.exit(1, f"Overhead report rejected: {error}\n")
    print(f"Saved {args.out_dir / 'profile.html'}")


if __name__ == "__main__":
    main()
