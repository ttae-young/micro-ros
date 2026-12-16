# Linorobot2 구간별 시간 측정

Linorobot2 Humble의 2륜 운동학, PID, 오도메트리 경로를 STM32L552의 micro-ROS와 FreeRTOS에 이식했다. 호스트가 Twist를 한 건씩 보내면 보드가 합성 엔코더 RPM 기록으로 계산하고 Odometry로 응답한다. 논리적 제어 간격은 20ms이며 실제 모터와 엔코더는 필요 없다. [Linorobot2 Humble 원본과 Apache-2.0 라이선스](https://github.com/linorobot/linorobot2_hardware/tree/077cfee58d6f7b9fd376857b104158c1b3b696e3)

두 빌드에서 LowFat과 같은 제어 워커, ROS 토픽, 입력 기록을 사용한다. Mode 1은 Baseline이며 제어 워커가 공통 게이트를 직접 호출한다. Mode 2는 MPU를 켠 상태에서 제어 워커를 비특권 태스크로 만들고, 전용 스택과 LowFat 제어 상태 슬롯에 접근할 수 있게 구성한다. 게이트는 호출 태스크를 확인하고 FreeRTOS 시스템 호출을 통해 실행된다. micro-ROS 수신과 발행은 두 빌드 모두 신뢰되는 제어 태스크에서 수행한다. 현재 Linorobot2 프로파일의 지원 비교 대상은 Baseline과 MPU다.

## 빌드

저장소 루트에서 프로젝트 ZIP을 만든다.

```powershell
& "$env:USERPROFILE/pyocd-win/Scripts/python.exe" .\experiments\linorobot2-stm32\build_project.py
```

ZIP을 푼 뒤 STM32CubeIDE의 **File → Import → General → Existing Projects into Workspace**에서 프로젝트를 가져온다. 기본값은 Baseline이다. MPU는 `Core/Inc/benchmark_config.h`에서 `BENCH_MODE`를 `2`로 바꾼 다음 **Clean → Debug Build**를 실행한다. 패키징 단계에서 `--mode 2`로 기본값을 지정할 수도 있다.

## 실행

**PowerShell 창 1**에서 Agent를 실행한다. 호환되는 COM7 Agent가 이미 실행 중이면 그대로 사용한다.

```powershell
$project = "$env:USERPROFILE/STM32CubeIDE/workspace_2.2.0/freertos_linorobot2"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$project/1_start_agent.ps1"
```

**PowerShell 창 2**에서 CubeIDE 디버그 세션을 종료한 뒤 아래 명령을 실행한다. RTT가 보드 준비 신호를 받으면 WSL에서 ROS 2 Humble 입력 재생을 자동으로 시작한다. 각 모드는 워밍업 10회 뒤 측정 100회를 실행한다.

```powershell
$project = "$env:USERPROFILE/STM32CubeIDE/workspace_2.2.0/freertos_linorobot2"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$project/2_flash_and_rtt.ps1"
```

실제 프로젝트 위치에 맞춰 `$project`를 바꾼다. 첫 빌드 실행 후 `BENCH_MODE`를 바꾸고 다시 빌드한 뒤, 창 2의 명령을 한 번 더 실행한다. 두 실행 모두 `valid=YES`, `PASS verified=100`, 프로파일 CSV 저장까지 확인한다. RTT, 호스트 검증, 종합 CSV는 프로젝트 `logs` 폴더에 남는다.

두 모드의 `linorobot2_profile_*.csv` 경로를 사용해 비교한다.

```powershell
& "$env:USERPROFILE/pyocd-win/Scripts/python.exe" "$project/tools/report_profile.py" `
    "$project/logs/linorobot2_profile_첫번째실행.csv" `
    "$project/logs/linorobot2_profile_두번째실행.csv" `
    "$project/logs/linorobot2_comparison.csv"
```

## 측정 범위

- **보드 합계**는 Twist 수신에 성공한 executor 호출의 시작부터 Odometry `rcl_publish` 반환까지다. 그 전에 있었던 빈 호출이나 `vTaskDelay`는 합계 밖이다.
- **수신·발행**은 각각 데이터를 반환한 UART 읽기, UART 쓰기, 할당자 콜백, executor 또는 `rcl_publish`의 나머지로 나눈다. UART 계측값은 보드에서 관측한 함수 경과 시간이다.
- **제어**는 명령 검증, 입력 복사, 워커 호출·게이트의 나머지, 운동학, PID, 오도메트리, 메시지 조립으로 나눈다. MPU 시스템 호출 진입·복귀의 FreeRTOS C 루틴은 따로 측정해 제어 단계에서 뺀다. 계측 경계의 나머지 게이트 비용과 하드웨어 예외 진입·복귀 비용 일부는 각 단계 시간에 포함될 수 있다.
- **시작 단계**의 LowFat 초기화, 제어 상태 할당, 태스크 생성, ROS 초기화는 시작 시 한 번 측정한다. RTT는 측정 구간의 할당자 콜백 횟수, UART 호출 횟수, 드롭 및 하드웨어 오류 횟수도 출력한다.
- **호스트 왕복**은 Twist 발행 요청부터 호스트가 Odometry를 받을 때까지다. 보드의 발행 반환과 호스트의 수신이 겹칠 수 있으므로 호스트 왕복은 보드 구간 합계와 별도로 보고한다.

비교 CSV의 `mpu_delta_us`는 구간별 MPU 평균 시간에서 Baseline 평균 시간을 뺀 부호 있는 값이다. `delta_pct_of_baseline_board_total`은 같은 차이를 Baseline 보드 합계 대비 백분율로 표시한다. `share_of_positive_board_deltas_pct`는 시간이 늘어난 보드 구간들이 증가분 전체에서 차지하는 비율이다.

같은 이름의 HTML에는 구간별 비교 표와 부호 있는 누적 막대가 저장된다.
