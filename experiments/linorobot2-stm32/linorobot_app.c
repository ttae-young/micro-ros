/* Adapted from Linorobot2 Humble (077cfee58d6f7b9fd376857b104158c1b3b696e3).
 * Copyright (c) 2021 Juan Miguel Jimeno. SPDX-License-Identifier: Apache-2.0
 * Changes: C port of the two-wheel path, deterministic encoder input,
 * no motor output, and one sized benchmark response per Twist command.
 */
#include "main.h"
#define MPU_WRAPPERS_INCLUDED_FROM_API_FILE
#include "FreeRTOS.h"
#include "task.h"
#include "SEGGER_RTT.h"
#include "bench_allocator.h"
#include "bench_profile.h"
#include "benchmark_config.h"
#include "freertos_mpu_demo.h"
#include <std_msgs/msg/u_int8_multi_array.h>
#include <rclc/executor.h>
#include <rclc/rclc.h>
#include <rmw_microros/rmw_microros.h>
#include <uxr/client/transport.h>
#include "lowfat_malloc.h"
#include <math.h>
#include <string.h>
#include "linorobot_control.h"
#if BENCH_SFI_ENABLED
#include "linorobot_sfi.h"
#endif
#if !BENCH_PROFILE
#error "Linorobot2 timings require BENCH_PROFILE=1."
#endif
#if BENCH_PAYLOAD_BYTES != 64 && BENCH_PAYLOAD_BYTES != 96 && BENCH_PAYLOAD_BYTES != 128 && \
    BENCH_PAYLOAD_BYTES != 256 && BENCH_PAYLOAD_BYTES != 512 && BENCH_PAYLOAD_BYTES != 1024 && \
    BENCH_PAYLOAD_BYTES != 2048 && BENCH_PAYLOAD_BYTES != 4096
#error "Linorobot2 supports 64, 96, 128, 256, 512, 1024, 2048 or 4096 payload bytes."
#endif
#if !defined(__BYTE_ORDER__) || (__BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__)
#error "Linorobot2 benchmark wire values are little-endian."
#endif

enum { WARMUP = 10, SAMPLES = 100, TOTAL_ROUNDS = WARMUP + SAMPLES };
enum { RECEIVE_RCL, RECEIVE_READ, RECEIVE_WRITE, RECEIVE_ALLOC, UNPACK, VALIDATE, COPY_INPUT,
       CONTROL_DISPATCH, SVC_ENTRY, SVC_EXIT, KINEMATICS, PID, ODOMETRY, PACK, PAD, PUBLISH_RCL,
       PUBLISH_READ, PUBLISH_WRITE, PUBLISH_ALLOC, BOARD_TOTAL, PHASES };
static const char *const phase_names[PHASES] = {
    "receive_executor_other", "receive_uart_read", "receive_uart_write", "receive_allocator",
    "unpack_command_payload", "command_validation", "dispatch_input_copy",
    "control_dispatch_and_gates", "mpu_svc_entry", "mpu_svc_exit", "kinematics", "wheel_pid",
    "odometry", "pack_odometry", "pad_odometry_payload", "publish_rcl_other", "publish_uart_read",
    "publish_uart_write", "publish_allocator", "board_total"
};

enum { ROUND_BYTES = 4, VALUE_BYTES = 8, COMMAND_BYTES = ROUND_BYTES + 2 * VALUE_BYTES,
       RESPONSE_BYTES = ROUND_BYTES + 5 * VALUE_BYTES, ROS_SEQUENCE_BYTES = 12 };
_Static_assert(sizeof(uint32_t) == ROUND_BYTES && sizeof(double) == VALUE_BYTES,
    "Linorobot2 uses uint32 and binary64 values on the wire");
_Static_assert(sizeof(linorobot_control_t) <= LOWFAT_BENCH_SLOT_BYTES,
    "Control state must fit one isolated LowFat slot");

static rcl_publisher_t publisher;
static uint8_t rx_payload[BENCH_MAX_PAYLOAD_BYTES];
static uint8_t tx_payload[BENCH_MAX_PAYLOAD_BYTES];
static std_msgs__msg__UInt8MultiArray command;
static std_msgs__msg__UInt8MultiArray odom;
static uint32_t rounds, phase[PHASES], timer_pair_cycles;
static uint64_t totals[PHASES];
static uint32_t read_cycles, write_cycles, allocator_cycles, read_calls, write_calls;
static uint32_t receive_read_calls, receive_write_calls, publish_read_calls, publish_write_calls;
static bench_allocator_stats_t warmup_alloc;
static bool measuring_middleware, received;
static volatile bool measuring_control;
static volatile bool active;
static TaskHandle_t controller, worker;
static StackType_t worker_stack[1024] __attribute__((aligned(32)));
static StaticTask_t worker_tcb;
static linorobot_control_t *control;
static uint32_t segment_start, segment_svc_start, next_stage;

extern UART_HandleTypeDef hlpuart1;
extern const uint32_t bench_policy_mode;
bool cubemx_transport_open(struct uxrCustomTransport *);
bool cubemx_transport_close(struct uxrCustomTransport *);
size_t cubemx_transport_write(struct uxrCustomTransport *, const uint8_t *, size_t, uint8_t *);
size_t cubemx_transport_read(struct uxrCustomTransport *, uint8_t *, size_t, int, uint8_t *);
uint32_t bench_uart_dropped_bytes(void);
uint32_t bench_uart_rx_errors(void);

static uint32_t cycles(void)
{
    __DSB(); __ISB();
    return DWT->CYCCNT;
}

void bench_profile_record(bench_profile_phase_t kind, uint32_t elapsed)
{
    if (kind == PROFILE_SVC_ENTRY) phase[SVC_ENTRY] += elapsed;
    else if (kind == PROFILE_SVC_EXIT) phase[SVC_EXIT] += elapsed;
    else if (measuring_middleware) {
        if (kind == PROFILE_ALLOCATOR) allocator_cycles += elapsed;
        else if (kind == PROFILE_UART_RX) { read_cycles += elapsed; ++read_calls; }
        else if (kind == PROFILE_UART_TX) { write_cycles += elapsed; ++write_calls; }
    }
}

bool bench_profile_svc_active(const void *task)
{
    return measuring_control && task == &worker_tcb;
}

static void fail(const char *stage, int code)
{
    SEGGER_RTT_printf(0, "[BENCH ERROR] linorobot2 %s code=%d\n", stage, code);
    for (;;) vTaskDelay(pdMS_TO_TICKS(1000));
}

void vAssertCalled(const char *file, int line)
{
    taskDISABLE_INTERRUPTS();
    SEGGER_RTT_printf(0, "[BENCH ERROR] FreeRTOS assert %s:%d\n", file, line);
    for (;;) {}
}

static void check(const char *stage, rcl_ret_t status)
{
    if (status != RCL_RET_OK) fail(stage, status);
}

#if BENCH_MPU_ENABLED
static bool matches_worker_region(uint32_t rbar, uint32_t rlar, const void *address, size_t length)
{
    const uintptr_t base = (uintptr_t)address;
    /* ARMv8-M dynamic normal-memory regions are unprivileged RW and XN. */
    return (rbar & MPU_RBAR_BASE_Msk) == base &&
        (rbar & MPU_RBAR_AP_Msk) == (1U << MPU_RBAR_AP_Pos) &&
        (rbar & MPU_RBAR_XN_Msk) != 0U &&
        (rlar & MPU_RLAR_EN_Msk) != 0U &&
        ((rlar & MPU_RLAR_LIMIT_Msk) | 31U) == base + length - 1U;
}

static void require_worker_regions(void)
{
    const xMPU_SETTINGS *settings = xTaskGetMPUSettings(worker);
    if ((MPU->CTRL & MPU_CTRL_ENABLE_Msk) == 0U ||
        !matches_worker_region(settings->xRegionsSettings[0].ulRBAR,
            settings->xRegionsSettings[0].ulRLAR, worker_stack, sizeof worker_stack) ||
        !matches_worker_region(settings->xRegionsSettings[1].ulRBAR,
            settings->xRegionsSettings[1].ulRLAR, control, LOWFAT_BENCH_SLOT_BYTES))
        fail("worker MPU stack or object region", 0);
    for (unsigned region = 2; region < sizeof settings->xRegionsSettings / sizeof settings->xRegionsSettings[0]; ++region) {
        if ((settings->xRegionsSettings[region].ulRLAR & MPU_RLAR_EN_Msk) != 0U)
            fail("extra worker MPU region", (int)region);
    }
    SEGGER_RTT_printf(0, "[LINOROBOT MPU] tune_stage=%u trim_mask=%u stack_bytes=%u lowfat_bytes=%u PASS\n",
        BENCH_TUNE_STAGE, BENCH_TRIM_MASK, (unsigned)sizeof worker_stack, LOWFAT_BENCH_SLOT_BYTES);
}
#endif

static void split_calls(unsigned other, uint32_t elapsed)
{
    uint64_t children = (uint64_t)read_cycles + write_cycles + allocator_cycles;
    if (children > elapsed) fail("middleware span overlap", 0);
    phase[other] = elapsed - (uint32_t)children;
    phase[other + 1U] = read_cycles;
    phase[other + 2U] = write_cycles;
    phase[other + 3U] = allocator_cycles;
}

uint32_t app_gate_impl(uint32_t op) PRIVILEGED_FUNCTION;
uint32_t app_gate_impl(uint32_t op)
{
    uint32_t end = cycles();
    if (xTaskGetCurrentTaskHandle() != (TaskHandle_t)&worker_tcb)
        fail("control gate caller", op);
    if ((control->application_control & 1U) != BENCH_MPU_ENABLED)
        fail("control privilege", op);
    if (op != LINO_WAIT) {
        if (!active || op != next_stage || op > LINO_DONE)
            fail("control phase order", op);
        uint32_t svc = phase[SVC_ENTRY] + phase[SVC_EXIT] - segment_svc_start;
        if (svc > end - segment_start) fail("control SVC span overlap", op);
        phase[KINEMATICS + op - LINO_KINEMATICS_END] = end - segment_start - svc;
        ++next_stage;
        if (op != LINO_DONE) {
            segment_svc_start = phase[SVC_ENTRY] + phase[SVC_EXIT];
            segment_start = cycles();
            return 0;
        }
        active = false;
        xTaskNotifyGive(controller);
    }
    if (ulTaskNotifyTake(pdTRUE, portMAX_DELAY) != 1U || !active)
        fail("control notification", op);
    next_stage = LINO_KINEMATICS_END;
    segment_svc_start = phase[SVC_ENTRY] + phase[SVC_EXIT];
    segment_start = cycles();
    return 0;
}

static void on_command(const void *input)
{
    if (input != &command || received) fail("receive callback", 0);
    received = true;
}

static void print_result(bool valid, bench_allocator_stats_t before, bench_allocator_stats_t after)
{
    SEGGER_RTT_printf(0, "[LINOROBOT PROFILE] version=1 mode=%u hz=%lu samples=%u timer_pair_cycles=%lu payload_bytes=%u\n",
        BENCH_MODE, (unsigned long)SystemCoreClock, SAMPLES, (unsigned long)timer_pair_cycles,
        BENCH_PAYLOAD_BYTES);
    for (unsigned i = 0; i < PHASES; ++i) {
        /* RTT's small printf has no 64-bit integer formatting. */
        char count[21];
        unsigned pos = sizeof(count) - 1U;
        uint64_t value = totals[i];
        count[pos] = '\0';
        do { count[--pos] = (char)('0' + value % 10U); value /= 10U; } while (value);
        SEGGER_RTT_printf(0, "LINOCSV,%u,%s,%u,%s\n", BENCH_MODE, phase_names[i], SAMPLES, &count[pos]);
    }
    SEGGER_RTT_printf(0, "[LINOROBOT ALLOC] malloc=%lu calloc=%lu realloc=%lu free=%lu failures=%lu invalid_frees=%lu\n",
        (unsigned long)(after.allocate_calls - before.allocate_calls),
        (unsigned long)(after.calloc_calls - before.calloc_calls),
        (unsigned long)(after.realloc_calls - before.realloc_calls),
        (unsigned long)(after.free_calls - before.free_calls),
        (unsigned long)(after.failures - before.failures),
        (unsigned long)(after.invalid_frees - before.invalid_frees));
    SEGGER_RTT_printf(0, "[UART RX] dropped_bytes=%lu hardware_errors=%lu\n",
        (unsigned long)bench_uart_dropped_bytes(), (unsigned long)bench_uart_rx_errors());
    SEGGER_RTT_printf(0, "[LINOROBOT TRANSPORT CALLS] receive_read=%lu receive_write=%lu publish_read=%lu publish_write=%lu\n",
        (unsigned long)receive_read_calls, (unsigned long)receive_write_calls,
        (unsigned long)publish_read_calls, (unsigned long)publish_write_calls);
#if BENCH_SFI_ENABLED
    SEGGER_RTT_printf(0, "[LINOROBOT SFI] checked_private_accesses=%lu\n", (unsigned long)linorobot_sfi_checks());
#endif
    SEGGER_RTT_printf(0, "[BENCH DONE] workload=linorobot2 mode=%u valid=%s\n",
        BENCH_MODE, valid ? "YES" : "NO");
}

static void handle_command(uint32_t spin_start, uint32_t spin_end)
{
    bool measured = rounds >= WARMUP;
    uint32_t start = cycles();
    if (command.layout.dim.size != 0 || command.layout.data_offset != 0 ||
        command.data.size != BENCH_PAYLOAD_BYTES || command.data.data != rx_payload)
        fail("command payload layout", 0);
    uint32_t round;
    memcpy(&round, rx_payload, ROUND_BYTES);
    if (round != rounds + 1U) fail("command payload sequence", (int)round);
    for (unsigned i = COMMAND_BYTES; i < BENCH_PAYLOAD_BYTES; ++i) {
        if (rx_payload[i] != (uint8_t)(round + i)) fail("command payload padding", (int)i);
    }
    double forward, turn;
    memcpy(&forward, rx_payload + ROUND_BYTES, VALUE_BYTES);
    memcpy(&turn, rx_payload + ROUND_BYTES + VALUE_BYTES, VALUE_BYTES);
    uint32_t end = cycles();
    phase[UNPACK] = end - start;
    phase[RECEIVE_RCL] += start - spin_end;
    start = end;
    if (!isfinite(forward) || !isfinite(turn) || fabs(forward) > 2.0 || fabs(turn) > 10.0) {
        fail("invalid Twist", 0);
    }
    end = cycles();
    phase[VALIDATE] = end - start;
    start = end;
    rounds = round;
    control->command_forward = (float)forward;
    control->command_turn = (float)turn;
    control->round = round;
    end = cycles();
    phase[COPY_INPUT] = end - start;
    start = end;
    phase[SVC_ENTRY] = phase[SVC_EXIT] = 0;
    measuring_control = measured;
    active = true;
    xTaskNotifyGive(worker);
    if (ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(2000)) != 1U || active)
        fail("control completion", 0);
    end = cycles();
    measuring_control = false;
    uint32_t app_cycles = phase[KINEMATICS] + phase[PID] + phase[ODOMETRY] + phase[SVC_ENTRY] + phase[SVC_EXIT];
    if (app_cycles > end - start) fail("control span overlap", 0);
    phase[CONTROL_DISPATCH] = end - start - app_cycles;
    start = end;
    const double output[] = {control->x, control->y, control->heading,
        control->velocity, control->yaw_rate};
    memcpy(tx_payload, &round, ROUND_BYTES);
    memcpy(tx_payload + ROUND_BYTES, output, sizeof output);
    end = cycles();
    phase[PACK] = end - start;
    start = end;
    for (unsigned i = RESPONSE_BYTES; i < BENCH_PAYLOAD_BYTES; ++i) {
        tx_payload[i] = (uint8_t)(round + i);
    }
    read_cycles = write_cycles = allocator_cycles = read_calls = write_calls = 0;
    measuring_middleware = measured;
    end = cycles();
    phase[PAD] = end - start;
    start = end;
    rcl_ret_t status = rcl_publish(&publisher, &odom, NULL);
    end = cycles();
    measuring_middleware = false;
    check("publish Odometry payload", status);
    if (round == WARMUP) warmup_alloc = bench_allocator_stats();

    if (measured) {
        publish_read_calls += read_calls;
        publish_write_calls += write_calls;
        split_calls(PUBLISH_RCL, end - start);
        phase[BOARD_TOTAL] = end - spin_start;
        uint64_t sum = 0;
        for (unsigned i = 0; i < BOARD_TOTAL; ++i) sum += phase[i];
        if (sum != phase[BOARD_TOTAL]) fail("board span mismatch", 0);
        for (unsigned i = 0; i < PHASES; ++i) totals[i] += phase[i];
        if (round == TOTAL_ROUNDS) {
            bench_allocator_stats_t after = bench_allocator_stats();
            bool valid = bench_uart_dropped_bytes() == 0 && after.failures == warmup_alloc.failures &&
                after.invalid_frees == warmup_alloc.invalid_frees;
#if BENCH_SFI_ENABLED
            valid = valid && linorobot_sfi_checks() != 0U;
#endif
            print_result(valid, warmup_alloc, after);
        }
    }
}

static void linorobot_task(void *arg)
{
    (void)arg;
    controller = xTaskGetCurrentTaskHandle();
    uint32_t start = cycles();
    if (!bench_allocator_init()) fail("LowFat init", 0);
    uint32_t init_cycles = cycles() - start;
    start = cycles();
    control = lowfat_calloc(1, LOWFAT_BENCH_SLOT_BYTES);
    if (!control || ((uintptr_t)control % 32U) != 0U || lowfat_base(control) != control ||
        lowfat_requested_size(control) != LOWFAT_BENCH_SLOT_BYTES ||
        !lowfat_check_access(control, sizeof *control))
        fail("control region", 0);
    uint32_t allocation_cycles = cycles() - start;
    start = cycles();
#if BENCH_SFI_ENABLED
    if (!linorobot_sfi_register(control, &worker_tcb)) fail("SFI policy", 0);
#endif
#if BENCH_MPU_ENABLED
    const TaskParameters_t parameters = {
        .pvTaskCode = linorobot_worker, .pcName = "LinoControl",
        .usStackDepth = sizeof(worker_stack) / sizeof(*worker_stack), .pvParameters = control,
        .uxPriority = tskIDLE_PRIORITY + 4U, .puxStackBuffer = worker_stack,
        .xRegions = {{control, LOWFAT_BENCH_SLOT_BYTES, tskMPU_REGION_READ_WRITE | tskMPU_REGION_EXECUTE_NEVER}, {0}, {0}},
        .pxTaskBuffer = &worker_tcb
    };
    if (xTaskCreateRestrictedStatic(&parameters, &worker) != pdPASS) fail("control task", 0);
#else
    worker = xTaskCreateStatic(linorobot_worker, "LinoControl", sizeof(worker_stack) / sizeof(*worker_stack),
        control, tskIDLE_PRIORITY + 4U, worker_stack, &worker_tcb);
    if (!worker) fail("control task", 0);
#endif
    uint32_t task_cycles = cycles() - start;
#if BENCH_MPU_ENABLED
    require_worker_regions();
#endif
    rmw_ret_t transport_status = rmw_uros_set_custom_transport(true, &hlpuart1, cubemx_transport_open,
        cubemx_transport_close, cubemx_transport_write, cubemx_transport_read);
    if (transport_status != RMW_RET_OK) fail("UART transport", transport_status);
    rcl_allocator_t allocator = rcl_get_default_allocator();
    allocator.allocate = microros_allocate;
    allocator.deallocate = microros_deallocate;
    allocator.reallocate = microros_reallocate;
    allocator.zero_allocate = microros_zero_allocate;
    if (!rcutils_set_default_allocator(&allocator)) fail("install allocator", 0);

    SEGGER_RTT_WriteString(0, "[LINOROBOT] Waiting for Agent\n");
    while (rmw_uros_ping_agent(1000, 1) != RMW_RET_OK) vTaskDelay(pdMS_TO_TICKS(1000));

    start = cycles();
    rclc_support_t support = {0};
    rcl_node_t node = rcl_get_zero_initialized_node();
    rcl_subscription_t subscription = rcl_get_zero_initialized_subscription();
    rclc_executor_t executor = rclc_executor_get_zero_initialized_executor();
    publisher = rcl_get_zero_initialized_publisher();
    command.data = (rosidl_runtime_c__uint8__Sequence){rx_payload, 0, sizeof rx_payload};
    odom.data = (rosidl_runtime_c__uint8__Sequence){tx_payload, BENCH_PAYLOAD_BYTES, sizeof tx_payload};

    check("support", rclc_support_init(&support, 0, NULL, &allocator));
    check("node", rclc_node_init_default(&node, "linorobot2_bench", "", &support));
    check("publisher", rclc_publisher_init_default(&publisher, &node,
        ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, UInt8MultiArray), "/linorobot2_bench/odom_payload"));
    if (rmw_uros_set_publisher_session_timeout(rcl_publisher_get_rmw_handle(&publisher),
            BENCH_PUBLISH_TIMEOUT_MS) != RMW_RET_OK)
        fail("publisher session timeout", 0);
    check("subscription", rclc_subscription_init_default(&subscription, &node,
        ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, UInt8MultiArray), "/linorobot2_bench/cmd_payload"));
    check("executor", rclc_executor_init(&executor, &support.context, 1, &allocator));
    check("add subscription", rclc_executor_add_subscription(&executor, &subscription,
        &command, on_command, ON_NEW_DATA));
    uint32_t ros_setup = cycles() - start;
    SEGGER_RTT_printf(0, "[LINOROBOT BOOT] hz=%lu lowfat_init=%lu control_allocation=%lu control_task_create=%lu ros_setup=%lu\n",
        (unsigned long)SystemCoreClock, (unsigned long)init_cycles, (unsigned long)allocation_cycles,
        (unsigned long)task_cycles, (unsigned long)ros_setup);
    SEGGER_RTT_printf(0, "[LINOROBOT WIRE] type=UInt8MultiArray payload_bytes=%u cdr_bytes=%u publish_timeout_ms=%u\n",
        BENCH_PAYLOAD_BYTES, BENCH_PAYLOAD_BYTES + ROS_SEQUENCE_BYTES, BENCH_PUBLISH_TIMEOUT_MS);
    SEGGER_RTT_printf(0, "[LINOROBOT READY] mode=%u LowFat=1 MPU=%u warmup=%u samples=%u payload_bytes=%u\n",
        BENCH_MODE, BENCH_MPU_ENABLED, WARMUP, SAMPLES, BENCH_PAYLOAD_BYTES);

    for (;;) {
        read_cycles = write_cycles = allocator_cycles = read_calls = write_calls = 0;
        received = false;
        measuring_middleware = rounds >= WARMUP && rounds < TOTAL_ROUNDS;
        start = cycles();
        rcl_ret_t status = rclc_executor_spin_some(&executor, RCL_MS_TO_NS(10));
        uint32_t end = cycles();
        measuring_middleware = false;
        if (status != RCL_RET_TIMEOUT) check("spin", status);
        if (received && rounds < TOTAL_ROUNDS) {
            split_calls(RECEIVE_RCL, end - start);
            receive_read_calls += read_calls;
            receive_write_calls += write_calls;
            handle_command(start, end);
        }
        vTaskDelay(1);
    }
}

void MPU_Demo_Start(void)
{
    SEGGER_RTT_Init();
    SEGGER_RTT_SetFlagsUpBuffer(0, SEGGER_RTT_MODE_BLOCK_IF_FIFO_FULL);
    if (bench_policy_mode != BENCH_MODE) fail("linked worker mode", 0);
#if !BENCH_MPU_ENABLED
    __DMB();
    MPU->CTRL = 0U;
    __DSB();
    __ISB();
#endif
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    uint32_t start = cycles();
    timer_pair_cycles = cycles() - start;
    if (xTaskCreate(linorobot_task, "Linorobot", 3072, NULL,
        (tskIDLE_PRIORITY + 3U) | portPRIVILEGE_BIT, NULL) != pdPASS) fail("task", 0);
}

void HardFault_Handler(void)
{
    SEGGER_RTT_printf(0, "[BENCH ERROR] linorobot2 HardFault CFSR=%lx\n", (unsigned long)SCB->CFSR);
    for (;;) { __NOP(); }
}

void MemManage_Handler(void)
{
    SEGGER_RTT_printf(0, "[BENCH ERROR] linorobot2 MemManage CFSR=%lx\n", (unsigned long)SCB->CFSR);
    for (;;) { __NOP(); }
}
