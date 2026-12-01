#ifndef LOWFAT_CONFIG_STM32_H
#define LOWFAT_CONFIG_STM32_H

#include <stddef.h>
#include <stdint.h>

/*
 * STM32 포팅 초기 버전
 * 작은 allocation size만 지원
 */

#define LOWFAT_STANDARD_REGIONS  13
#define LOWFAT_NUM_REGIONS       (LOWFAT_STANDARD_REGIONS + 1)
#define LOWFAT_REGION_SIZE       4096
#define LOWFAT_MIN_ALLOC_SIZE    16
/* Separate benchmark class. Its five slots are consecutive and MPU aligned. */
#define LOWFAT_BENCH_SLOT_BYTES  4128U
#define LOWFAT_BENCH_SLOT_COUNT  5U
#define LOWFAT_BENCH_REGION_SIZE (LOWFAT_BENCH_SLOT_BYTES * LOWFAT_BENCH_SLOT_COUNT)
#define LOWFAT_POOL_BYTES        (LOWFAT_STANDARD_REGIONS * LOWFAT_REGION_SIZE + LOWFAT_BENCH_REGION_SIZE)
#define LOWFAT_MAX_ALLOC_SIZE    LOWFAT_BENCH_SLOT_BYTES

extern const size_t lowfat_sizes[LOWFAT_NUM_REGIONS + 1];

size_t lowfat_heap_select(size_t size);

#endif
