# FreeRTOS PUB/SUB 오버헤드 분해

이 실험은 메시지 데이터 크기 64·96·128·256·512·1024·2048·4096B에서 Baseline, MPU, SFI를 비교합니다. 각 조건에서 PUB 1개와 SUB 4개, 워밍업 10회, 측정 100회, 전체 단어 검증과 같은 직접 읽기 시험을 사용합니다.

## 9216B까지 GitHub에서 직접 빌드 및 실행하기

9216B 측정에서는 PUB 1개, SUB 4개를 유지합니다. 최대 payload를 9216B로 설정한 펌웨어는 애플리케이션별 LowFat 슬롯 9248B, LowFat 일반 할당 영역 24KiB, UART 수신 버퍼 40KiB, XRCE MTU 3136B 및 reliable stream history 4를 사용합니다. 애플리케이션 스택은 각각 2048B이며 MPU 시스템 호출 스택은 2048B입니다. 기존 4096B용 구성에 사용한 정적 라이브러리는 그대로 저장되어 있습니다.

로컬 저장소에서 다음 명령을 실행합니다. `--all-sizes`는 64·96·128·256·512·1024·2048·4096·9216B의 세 모드를 모두 동일한 9216B 메모리 구성으로 빌드합니다. 9216B만 빌드하려면 `--sizes 9216`을 사용합니다.

```powershell
Set-Location C:\micro-ros
git switch experiment/payload-sweep
git pull --ff-only
& "$env:USERPROFILE\pyocd-win\Scripts\python.exe" .\opt3\tools\build_9216.py --all-sizes
```

CubeIDE의 headless build를 사용하므로 GUI에서 Import, Build할 필요가 없습니다. 빌드가 성공하면 `freertos_app_payload_9216\latest_run.txt`에 실행 폴더가 기록됩니다. 별도의 빌드 폴더에서 ELF, 링커 map 및 빌드 로그가 생성됩니다.

PowerShell 첫 번째 창에서 Agent를 실행합니다. 이미 같은 COM7 및 460800 baud로 Agent를 실행 중이면 기존 창을 사용합니다.

```powershell
$runner = (Get-Content C:\micro-ros\freertos_app_payload_9216\latest_run.txt -Raw).Trim()
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$runner\1_start_agent.ps1"
```

두 번째 창에서 원하는 payload를 선택해 Baseline, MPU, SFI를 순서대로 측정합니다. 전체 크기를 빌드했다면 `-PayloadBytes 9216` 대신 `-AllSizes`로 일괄 측정할 수 있습니다.

```powershell
$runner = (Get-Content C:\micro-ros\freertos_app_payload_9216\latest_run.txt -Raw).Trim()
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$runner\5_run_breakdown.ps1" -PayloadBytes 9216
```

같은 실행 폴더의 `logs`에 RTT 로그와 비교 CSV, 구간별 그래프가 저장됩니다. 기존 결과와 함께 논문에 사용할 경우 64~4096B도 같은 메모리 배치와 MTU 3136B로 다시 측정합니다. RTT의 `[MEMORY]`, `[PAYLOAD]`, `[STACK]`, `[UART RX]`, `[BENCH DONE]` 기록으로 설정과 유효성을 확인할 수 있습니다.

9216B용 `tools/libmicroros_9216.a`는 기존 정적 라이브러리에서 `tools/rebuild_transport_libraries.py`로 RMW 및 XRCE 전송 관련 오브젝트를 다시 빌드한 결과입니다. 해당 스크립트에 명시된 기존 소스 커밋과 MTU 3136B 헤더를 사용했습니다. `build_9216.py`가 빌드 폴더에 이 라이브러리와 일치하는 헤더를 복사합니다.

## 배포 ZIP 실행

ZIP에는 8개 크기와 3개 모드의 ELF 24개가 포함됩니다. ZIP을 풀고 PowerShell 창 두 개를 엽니다. 기존 COM7 Agent가 동작 중이면 종료합니다. 보드 USB와 WSL Ubuntu-22.04의 기존 micro-ROS Agent 설정을 사용합니다.

첫 번째 창에서 아래 명령을 실행하고 창을 열어 둡니다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\micro-ros\freertos_app_payload_breakdown\1_start_agent.ps1"
```

두 번째 창에서 아래 명령을 실행하면 64B의 세 모드를 차례로 플래시하고 RTT를 읽습니다. `-PayloadBytes 4096`처럼 특정 크기를 선택하거나 `-AllSizes`로 전체 크기를 실행할 수 있습니다.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\micro-ros\freertos_app_payload_breakdown\5_run_breakdown.ps1"
```

## 결과 해석

- `logs/breakdown_날짜_시각/profile.html`은 구간별로 Baseline과 MPU의 평균 시간을 나란히 그립니다. 표와 `profile.csv`에는 SFI를 포함한 세 모드의 시간, Baseline 대비 차이와 증가분 비중을 기록합니다.
- 전체 시간과 주요 통신 구간의 가로축은 ms/회이고, 확대 구간은 µs/회입니다. 표에서 음수 차이는 해당 구간이 Baseline보다 짧게 관측된 경우입니다. 증가분 비중은 증가한 구간만을 분모에 포함합니다.
- 구간 합계는 발행 요청부터 SUB 네 개의 완료까지 걸린 시간에 맞춥니다. PUB·SUB 앱, 게이트, MPU 시스템 호출 진입·복귀, MPU 예외 처리, 직접 읽기 및 SFI 정책 검사, publish·executor, UART TX·RX, 할당 콜백, RTOS 디스패치, 제어 태스크 시간을 기록합니다.
- RTOS 디스패치에는 스케줄링과 MPU 영역 갱신이 함께 들어갑니다. UART TX는 드라이버 호출 경과 시간이고, RX는 버퍼 복사 시간입니다. Agent·DDS·전송 확인 대기 시간은 publish·executor 측정에 함께 들어갑니다.
- `profile_setup.csv`에서 초기화 중 할당자, 객체, 워커, Agent, ROS 설정 비용을 확인합니다. `profile_sampled.csv`의 SFI 접근 검사 비용은 64회당 1회 샘플에서 추정합니다. 이 시간은 앱 실행 구간에 포함됩니다.
- 계측도 실행 시간을 쓰므로, 세 모드 모두 같은 설정으로 다시 측정해 비교합니다. CubeIDE에서 직접 빌드할 때는 `Core/Inc/benchmark_config.h`의 `BENCH_PROFILE=1`을 사용합니다.
