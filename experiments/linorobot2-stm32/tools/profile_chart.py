"""Render the Linorobot2 comparison as an offline table and signed stacked bar."""

from html import escape


LABELS = {
    'receive_executor_other': '수신 executor 및 대기',
    'receive_uart_read': '수신 중 UART 읽기',
    'receive_uart_write': '수신 중 UART 쓰기',
    'receive_allocator': '수신 중 할당 콜백',
    'command_validation': '명령 검증',
    'dispatch_input_copy': '입력 복사',
    'control_dispatch_and_gates': '제어 태스크 디스패치 및 게이트',
    'mpu_svc_entry': 'MPU 시스템 호출 진입',
    'mpu_svc_exit': 'MPU 시스템 호출 복귀',
    'kinematics': '운동학',
    'wheel_pid': '휠 PID',
    'odometry': '오도메트리',
    'pack_odometry': '응답 메시지 조립',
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
COLORS = ('#4477aa', '#66ccee', '#228833', '#ccbb44', '#ee6677', '#aa3377',
          '#8c6bb1', '#d9822b', '#6b8e23', '#247c86', '#bb5566', '#7c7e82',
          '#8c604c', '#205687', '#893f6c', '#547e41', '#b46629')


def stacked_bar(rows):
    parts = [(LABELS[row['phase']], float(row['delta_pct_of_baseline_board_total']), color)
             for row, color in zip(rows, COLORS, strict=True)]
    negative = sum(value for _, value, _ in parts if value < 0)
    positive = sum(value for _, value, _ in parts if value > 0)
    span = positive - negative
    if span == 0:
        return '<p>측정한 보드 구간의 시간 차이가 모두 0%였습니다.</p>'
    zero = 20 - negative * 660 / span
    side = {False: zero, True: zero}
    rects = []
    legends = []
    for label, value, color in parts:
        if value == 0:
            continue
        width = abs(value) * 660 / span
        is_negative = value < 0
        x = side[is_negative] - width if is_negative else side[is_negative]
        side[is_negative] += -width if is_negative else width
        caption = escape(f'{label} {value:+.4f}%')
        rects.append(f'<rect x="{x:.3f}" y="21" width="{width:.3f}" height="28" fill="{color}">'
                     f'<title>{caption}</title></rect>')
        legends.append(f'<li><span style="background:{color}"></span>{caption}</li>')
    return ('<svg viewBox="0 0 700 87" role="img" aria-label="MPU 오버헤드 누적 막대">'
            f'{"".join(rects)}<line x1="{zero:.3f}" y1="12" x2="{zero:.3f}" y2="57" stroke="#152333"/>'
            f'<text x="20" y="73">{negative:+.2f}%</text>'
            f'<text x="680" y="73" text-anchor="end">{positive:+.2f}%</text></svg>'
            f'<ul class="legend">{"".join(legends)}</ul>')


def table(rows):
    cells = []
    for row in rows:
        label = LABELS.get(row['phase'], row['phase'])
        values = [format(float(row[key]), ',.3f') for key in
                  ('baseline_mean_us', 'mpu_mean_us', 'mpu_delta_us')]
        values.extend(f'{float(row[key]):.3f}%' if row[key] else '—' for key in
                      ('delta_pct_of_baseline_board_total', 'share_of_positive_board_deltas_pct'))
        cells.append('<tr><th scope="row">' + escape(label) + '</th>' +
                     ''.join(f'<td>{value}</td>' for value in values) + '</tr>')
    return ('<table><thead><tr><th>구간</th><th>Baseline (µs)</th><th>MPU (µs)</th>'
            '<th>차이 (µs)</th><th>Baseline 보드 전체 대비</th><th>양수 증가분 중 비중</th>'
            f'</tr></thead><tbody>{"".join(cells)}</tbody></table>')


def write_html(path, rows):
    steady = [row for row in rows if row['scope'] == 'board_steady']
    other = [row for row in rows if row['scope'] != 'board_steady']
    chart = stacked_bar([row for row in steady if row['phase'] != 'board_total'])
    with path.open('x', encoding='utf-8') as output:
        output.write(f'''<!doctype html>
<html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Linorobot2 구간별 오버헤드</title>
<style>
body{{font:16px system-ui,sans-serif; color:#182536; max-width:1060px; margin:2rem auto; padding:0 1.2rem}}
svg{{width:100%;max-width:860px}}svg text{{font-size:12px}}
.legend{{display:flex;gap:.5rem 1rem;flex-wrap:wrap;list-style:none;padding:0}}
.legend span{{display:inline-block;width:12px;height:12px;margin-right:5px}}
table{{border-collapse:collapse;width:100%;margin-bottom:2rem;font-variant-numeric:tabular-nums}}
td,th{{padding:.5rem;border-bottom:1px solid #dce4ec;text-align:right}}
th:first-child{{text-align:left}}thead{{background:#edf3f9}}tbody tr:nth-child(even){{background:#f6f8fa}}
</style>
<h1>Linorobot2 구간별 오버헤드</h1>
<p>구간별 MPU와 Baseline의 시간 차이를 Baseline 보드 전체 시간 대비 백분율로 표시했습니다.
   왼쪽은 시간이 줄어든 구간, 오른쪽은 늘어난 구간입니다.</p>
{chart}
<h2>보드 측 반복 실행</h2>
{table(steady)}
<h2>시작 비용과 호스트 왕복</h2>
{table(other)}
</html>''')
