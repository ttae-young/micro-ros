"""Render the Linorobot2 comparison as an offline table and grouped bars."""

from html import escape
import math


LABELS = {
    'receive_executor_other': '수신 executor 및 대기',
    'receive_uart_read': '수신 중 UART 읽기',
    'receive_uart_write': '수신 중 UART 쓰기',
    'receive_allocator': '수신 중 할당 콜백',
    'unpack_command_payload': '명령 페이로드 검증 및 디코딩',
    'command_validation': '명령 검증',
    'dispatch_input_copy': '입력 복사',
    'control_dispatch_and_gates': '제어 태스크 디스패치 및 게이트',
    'mpu_svc_entry': 'MPU 시스템 호출 진입',
    'mpu_svc_exit': 'MPU 시스템 호출 복귀',
    'kinematics': '운동학',
    'wheel_pid': '휠 PID',
    'odometry': '오도메트리',
    'pack_odometry': '응답 메시지 조립',
    'pad_odometry_payload': '응답 페이로드 채우기',
    'publish_rcl_other': '발행 RCL 및 대기',
    'publish_uart_read': '발행 중 UART 읽기',
    'publish_uart_write': '발행 중 UART 쓰기',
    'publish_allocator': '발행 중 할당 콜백',
    'board_total': '보드 측 전체',
    'host_round_trip': '호스트 왕복',
    'lowfat_init': 'LowFat 초기화',
    'control_allocation': '제어 상태 할당',
    'control_task_create': '제어 태스크 생성',
    'ros_setup': 'ROS 초기화',
}
SERIES = (
    ('baseline_mean_us', 'Baseline', '#179ED2'),
    ('mpu_mean_us', 'MPU', '#F2C924'),
)
MAJOR_PHASES = (
    'board_total', 'host_round_trip', 'receive_executor_other', 'receive_uart_write',
    'publish_rcl_other', 'publish_uart_write',
)


def grouped_bars(rows, caption, unit, scale=1):
    points = [[float(row[key]) / scale for key, _, _ in SERIES] for row in rows]
    peak = max(max(v) for v in points) or 1
    tick_order = 10 ** math.floor(math.log10(peak / 5))
    tick = next(n * tick_order for n in (1, 2, 5, 10) if n * tick_order >= peak / 5)
    ticks = math.ceil(peak / tick)
    limit = ticks * tick
    origin, span = 250, 590
    bottom = 13 + len(rows) * 44
    chart = [f'<svg viewBox="0 0 960 {bottom + 46}" role="img" aria-label="{escape(caption)}">']
    for i in range(ticks + 1):
        px = origin + span * i / ticks
        chart.append(f'<path d="M{px:.2f} 5V{bottom}" stroke="#d9e2eb"/>'
                     f'<text x="{px:.2f}" y="{bottom + 17}" text-anchor="middle">{i * tick:g}</text>')
    for index, (row, values) in enumerate(zip(rows, points, strict=True)):
        y = 12 + index * 44
        label = escape(LABELS.get(row['phase'], row['phase']))
        chart.append(f'<text x="{origin - 12}" y="{y + 14}" text-anchor="end">{label}</text>')
        for sub, (value, (_, name, color)) in enumerate(zip(values, SERIES, strict=True)):
            top = y + 15 * sub
            width = span * value / limit
            chart.append(f'<rect x="{origin}" y="{top}" width="{width:.3f}" height="10" fill="{color}">'
                         f'<title>{label} · {name} · {value:,.3f} {unit}</title></rect>'
                         f'<text x="{origin + width + 6:.2f}" y="{top + 10}">{value:,.3f}</text>')
    chart.append(f'<text x="{origin + span / 2}" y="{bottom + 39}" text-anchor="middle">'
                 f'평균 시간 ({unit})</text></svg>')
    return '<div class="chart">' + ''.join(chart) + '</div>'


def table(rows, include_sfi):
    cells = []
    for row in rows:
        label = LABELS.get(row['phase'], row['phase'])
        values = [format(float(row[key]), ',.3f') for key in
                  ('baseline_mean_us', 'mpu_mean_us', 'mpu_delta_us')]
        if include_sfi:
            values.extend(format(float(row[key]), ',.3f') for key in ('sfi_mean_us', 'sfi_delta_us'))
        values.extend(f'{float(row[key]):.3f}%' if row[key] else '—' for key in
                      ('delta_pct_of_baseline_board_total', 'share_of_positive_board_deltas_pct'))
        cells.append('<tr><th scope="row">' + escape(label) + '</th>' +
                     ''.join(f'<td>{value}</td>' for value in values) + '</tr>')
    extra = '<th>SFI (µs)</th><th>SFI 차이 (µs)</th>' if include_sfi else ''
    return ('<div class="table"><table><thead><tr><th>구간</th><th>Baseline (µs)</th><th>MPU (µs)</th>'
            '<th>MPU 차이 (µs)</th>' + extra +
            '<th>Baseline 보드 전체 대비 MPU 차이</th><th>MPU 양수 증가분 중 비중</th>'
            f'</tr></thead><tbody>{"".join(cells)}</tbody></table></div>')


def write_html(path, rows):
    steady = [row for row in rows if row['scope'] == 'board_steady']
    other = [row for row in rows if row['scope'] != 'board_steady']
    include_sfi = 'sfi_mean_us' in rows[0]
    indexed = {row['phase']: row for row in rows}
    major = [indexed[phase] for phase in MAJOR_PHASES]
    detail = [row for row in steady if row['phase'] not in MAJOR_PHASES]
    legend = ''.join(f'<li><span style="background:{color}"></span>{name}</li>' for _, name, color in SERIES)
    payload = rows[0].get('payload_bytes')
    heading = f'Linorobot2 구간별 시간 · {escape(payload)}B' if payload else 'Linorobot2 구간별 시간'
    sfi_note = '<p>SFI 실측값은 아래 표와 CSV에서 확인할 수 있습니다.</p>' if include_sfi else ''
    with path.open('x', encoding='utf-8') as output:
        output.write(f'''<!doctype html>
<html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Linorobot2 구간별 오버헤드</title>
<style>
body{{font:16px system-ui,sans-serif; color:#182536; max-width:1060px; margin:2rem auto; padding:0 1.2rem}}
svg{{display:block;width:100%;min-width:720px;max-width:960px}}svg text{{font-size:13px;fill:#182536}}
.chart,.table{{overflow-x:auto}}
.legend{{display:flex;gap:.5rem 1rem;flex-wrap:wrap;list-style:none;padding:0}}
.legend span{{display:inline-block;width:12px;height:12px;margin-right:5px}}
table{{border-collapse:collapse;width:100%;margin-bottom:2rem;font-variant-numeric:tabular-nums}}
td,th{{padding:.5rem;border-bottom:1px solid #dce4ec;text-align:right}}
th:first-child{{text-align:left}}thead{{background:#edf3f9}}tbody tr:nth-child(even){{background:#f6f8fa}}
</style>
<h1>{heading}</h1>
<p>모드별 100회 평균 시간입니다. 보드 전체와 호스트 왕복은 별도 측정입니다.</p>
<ul class="legend">{legend}</ul>
<h2>전체 시간과 주요 통신 구간</h2>
{grouped_bars(major, '전체 시간과 주요 통신 구간', 'ms/회', 1000)}
<h2>나머지 보드 구간 확대</h2>
{grouped_bars(detail, '나머지 보드 구간 확대', 'µs/회')}
{sfi_note}
<h2>보드 측 반복 실행</h2>
{table(steady, include_sfi)}
<h2>시작 비용과 호스트 왕복</h2>
{table(other, include_sfi)}
</html>''')
