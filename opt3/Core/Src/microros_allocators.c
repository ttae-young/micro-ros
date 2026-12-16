/* All callbacks run in the privileged micro-ROS task in this benchmark.
 * No silent fallback to another heap in LowFat modes. */
#include "bench_allocator.h"
#include "benchmark_config.h"
#include "bench_profile.h"
#include "lowfat_malloc.h"
#include <string.h>
static bench_allocator_stats_t stats;
#if BENCH_PROFILE
static void profile_allocator(uint32_t start)
{
    uint32_t elapsed = bench_profile_clock() - start;
    stats.callback_cycles += elapsed;
    bench_profile_record(PROFILE_ALLOCATOR, elapsed);
}
#endif
#if !BENCH_LOWFAT_ENABLED
extern void baseline_allocator_init(void);
extern void *pvPortMallocMicroROS(size_t);
extern void vPortFreeMicroROS(void *);
extern void *pvPortReallocMicroROS(void *, size_t);
#endif
bool bench_allocator_init(void)
{
#if BENCH_LOWFAT_ENABLED
    return lowfat_malloc_init();
#else
    baseline_allocator_init();
    return true;
#endif
}
bench_allocator_stats_t bench_allocator_stats(void) { return stats; }
static void *record(void *p, size_t n)
{
    if (n > stats.max_request) stats.max_request = n;
    if (!p && n) { stats.failures++; stats.last_failed_request = n; }
    return p;
}
void *microros_allocate(size_t n, void *state)
{
#if BENCH_PROFILE
    uint32_t start = bench_profile_clock();
#endif
    (void)state; stats.allocate_calls++;
#if BENCH_LOWFAT_ENABLED
    void *p = record(lowfat_malloc(n), n);
#else
    void *p = record(pvPortMallocMicroROS(n), n);
#endif
#if BENCH_PROFILE
    profile_allocator(start);
#endif
    return p;
}
void microros_deallocate(void *p, void *state)
{
#if BENCH_PROFILE
    uint32_t start = bench_profile_clock();
#endif
    (void)state; stats.free_calls++;
#if BENCH_LOWFAT_ENABLED
    if (!lowfat_free_checked(p)) stats.invalid_frees++;
#else
    vPortFreeMicroROS(p);
#endif
#if BENCH_PROFILE
    profile_allocator(start);
#endif
}
void *microros_reallocate(void *p, size_t n, void *state)
{
    (void)state; stats.realloc_calls++;
    if (!n) { microros_deallocate(p, NULL); return NULL; }
#if BENCH_PROFILE
    uint32_t start = bench_profile_clock();
#endif
#if BENCH_LOWFAT_ENABLED
    p = record(lowfat_realloc(p, n), n);
#else
    p = record(pvPortReallocMicroROS(p, n), n);
#endif
#if BENCH_PROFILE
    profile_allocator(start);
#endif
    return p;
}
void *microros_zero_allocate(size_t count, size_t size, void *state)
{
#if BENCH_PROFILE
    uint32_t start = bench_profile_clock();
#endif
    (void)state; stats.calloc_calls++;
    if (size && count > SIZE_MAX / size) return record(NULL, SIZE_MAX);
    size_t n = count * size;
#if BENCH_LOWFAT_ENABLED
    void *p = lowfat_calloc(count, size);
#else
    void *p = pvPortMallocMicroROS(n);
    if (p) memset(p, 0, n);
#endif
    p = record(p, n);
#if BENCH_PROFILE
    profile_allocator(start);
#endif
    return p;
}
