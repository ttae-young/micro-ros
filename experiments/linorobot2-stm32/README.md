# Linorobot2 메시지 길이별 오버헤드 측정

STM32L552의 Linorobot2 제어 워커가 선속도·각속도 명령을 받아 2륜 운동학, 휠 PID, 오도메트리를 계산합니다. 호스트는 명령 하나를 보낸 뒤 응답을 확인하며, 보드는 결정적인 합성 엔코더 RPM 기록을 사용합니다. 워밍업 10회 후 100회를 측정합니다. [Linorobot2 Humble 원본과 Apache-2.0 라이선스](https://github.com/linorobot/linorobot2_hardware/tree/077cfee58d6f7b9fd376857b104158c1b3b696e3)

## 메시지 길이와 보호 모드

64·96·128·256·512·1024·2048·4096B를 명령과 응답에 각각 적용합니다. 실험용 `UInt8MultiArray`의 앞부분에 실제 명령과 오도메트리 필드를 넣고 나머지를 결정적인 값으로 채웁니다. 양쪽에서 각 메시지의 길이, 순번, 채움 바이트를 검증합니다. 배열 직렬화 시 빈 레이아웃과 길이 필드가 12B 추가됩니다. 이 토픽은 비교 실험 전용입니다.

| 모드 | 제어 워커 |
|---|---|
| 1 · Baseline | LowFat 제어 상태와 전용 스택을 쓰며 공통 게이트를 직접 호출 |
| 2 · MPU | opt3 FreeRTOS MPU 포트와 SVC 게이트 사용. 비특권 워커에 전용 LowFat 제어 슬롯과 전용 스택을 매핑 |
| 3 · SFI | 제어 상태 접근 시 태스크, 주소 범위, 정렬을 소프트웨어로 검사. 빌드된 제어 워커의 분기와 스택 접근도 검증 |

세 모드는 같은 입력 기록과 연산을 사용합니다. micro-ROS, UART, 메시지 조립·검증과 제어 워커가 사용하는 스칼라 수학 함수는 신뢰 영역에 둡니다. 페이로드를 늘릴 때는 직렬화, 전송과 채움 바이트의 검증량이 함께 늘어납니다.

## 실행 · PowerShell 창 2개

배포 ZIP의 펌웨어로 실행하면 CubeIDE에서 가져오기나 빌드가 필요 없습니다. 아래 경로와 다르게 압축을 풀었다면 실제 경로를 사용합니다.

첫 번째 창에서 Agent를 시작하고 열어 둡니다. 기존 COM7·460800bps Agent가 정상 동작 중이면 그 창을 그대로 사용합니다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\micro-ros\linorobot2_payload_sweep\1_start_agent.ps1"
```

두 번째 창에서 아래 명령으로 64B의 Baseline·MPU·SFI를 차례로 측정합니다. `-PayloadBytes 4096`으로 한 크기를 지정하거나 `-AllSizes`로 여덟 크기를 모두 실행합니다. RTT가 준비 신호를 받으면 WSL의 입력 재생을 자동으로 시작합니다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\micro-ros\linorobot2_payload_sweep\3_run_sweep.ps1"
```

`logs`에 크기별 비교 CSV와 HTML이 생성됩니다. **막대 색은 Baseline과 MPU**를 나타내고, **SFI 실측값은 표와 CSV**에 포함됩니다. HTML의 확대 그래프에서 운동학, PID, 오도메트리, 시스템 호출 등 짧은 구간을 µs/회로 봅니다.

## 측정 범위

- **보드 합계**는 입력을 받은 executor 호출의 시작부터 오도메트리 응답의 `rcl_publish` 반환까지입니다. 이전의 빈 호출과 대기는 합계 밖입니다.
- **수신·발행**에서 UART 읽기·쓰기, 할당 콜백, RCL/XRCE 나머지를 구분합니다. RCL/XRCE 나머지에는 전송 확인 등 대기도 포함됩니다.
- **제어**는 입력 검증·복사, 워커 디스패치·게이트, MPU SVC 진입·복귀, 운동학, PID, 오도메트리, 응답 조립으로 나눕니다. 호스트 왕복과 보드 시작 비용은 별도로 기록합니다.

## 소스 빌드

저장소 루트에서 아래 명령으로 CubeIDE용 소스 ZIP을 만듭니다. ZIP을 푼 뒤 기존 프로젝트 가져오기로 `linorobot2_payload_sweep`을 가져오고 Debug를 빌드합니다. 다른 모드나 크기를 빌드하려면 `--mode`와 `--payload-bytes`를 바꿉니다.

```powershell
& "$env:USERPROFILE/pyocd-win/Scripts/python.exe" .\experiments\linorobot2-stm32\build_project.py --mode 3 --payload-bytes 64
```
