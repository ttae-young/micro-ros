#ifndef BENCH_PROFILE_H
#define BENCH_PROFILE_H

#include "benchmark_config.h"
#include "stm32l5xx.h"
#include <stdbool.h>
#include <stdint.h>

#if BENCH_PROFILE
#define BENCH_SFI_SAMPLE_PERIOD 64U

typedef enum {
    PROFILE_PUB_APP,
    PROFILE_SUB_APP,
    PROFILE_GATE,
    PROFILE_SVC_ENTRY,
    PROFILE_SVC_EXIT,
    PROFILE_FAULT,
    PROFILE_DIRECT,
    PROFILE_SFI_PROBE,
    PROFILE_PUB_MIDDLEWARE,
    PROFILE_SUB_MIDDLEWARE,
    PROFILE_UART_TX,
    PROFILE_UART_RX,
    PROFILE_ALLOCATOR,
    PROFILE_WORKER_DISPATCH,
    PROFILE_CONTROLLER,
    PROFILE_PHASE_COUNT
} bench_profile_phase_t;

/* CYCCNT wraps modulo 2^32. Each timed interval is shorter than that period. */
static inline uint32_t bench_profile_clock(void) { return DWT->CYCCNT; }
void bench_profile_record(bench_profile_phase_t phase, uint32_t elapsed);
bool bench_profile_svc_active(const void *task);
#endif

#endif
