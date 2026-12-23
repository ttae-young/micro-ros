#include <uxr/client/transport.h>

#include <rmw_microxrcedds_c/config.h>

#include "main.h"
#include "cmsis_os.h"
#include "bench_profile.h"
#include "benchmark_config.h"

#include <unistd.h>
#include <stdio.h>
#include <string.h>
#include <stdbool.h>

#ifdef RMW_UXRCE_TRANSPORT_CUSTOM

// --- micro-ROS Transports ---
/* A publish can wait for an ACK while the Agent sends all four subscriptions. */
#if BENCH_MAX_PAYLOAD_BYTES == 9216U
#define UART_RX_SRAM2_BYTES (40U * 1024U)
#define UART_IT_BUFFER_SIZE UART_RX_SRAM2_BYTES
static uint8_t rx_sram2[UART_RX_SRAM2_BYTES] __attribute__((section(".uart_rx_pool")));
#else
#define UART_RX_SRAM2_BYTES (12U * 1024U)
#define UART_RX_SRAM1_BYTES (8U * 1024U)
#define UART_IT_BUFFER_SIZE (UART_RX_SRAM2_BYTES + UART_RX_SRAM1_BYTES)

static uint8_t rx_sram2[UART_RX_SRAM2_BYTES] __attribute__((section(".uart_rx_pool")));
static uint8_t rx_sram1[UART_RX_SRAM1_BYTES];
#endif
static volatile uint32_t rx_dropped;
static volatile uint32_t rx_errors;

uint32_t bench_uart_dropped_bytes(void) { return rx_dropped; }
uint32_t bench_uart_rx_errors(void) { return rx_errors; }
static uint8_t it_data;
static volatile size_t it_head = 0, it_tail = 0;

static inline uint8_t *rx_byte(size_t index)
{
#if BENCH_MAX_PAYLOAD_BYTES == 9216U
    return &rx_sram2[index];
#else
    return index < UART_RX_SRAM2_BYTES ? &rx_sram2[index] : &rx_sram1[index - UART_RX_SRAM2_BYTES];
#endif
}

static inline size_t rx_next(size_t index)
{
    return index + 1U == UART_IT_BUFFER_SIZE ? 0U : index + 1U;
}

bool cubemx_transport_open(struct uxrCustomTransport * transport){
    UART_HandleTypeDef * uart = (UART_HandleTypeDef*) transport->args;
    HAL_UART_Receive_IT(uart, &it_data, 1);
    return true;
}

bool cubemx_transport_close(struct uxrCustomTransport * transport){
    UART_HandleTypeDef * uart = (UART_HandleTypeDef*) transport->args;
    HAL_UART_Abort_IT(uart);
    return true;
}

size_t cubemx_transport_write(struct uxrCustomTransport* transport, const uint8_t * buf, size_t len, uint8_t * err){
    UART_HandleTypeDef * uart = (UART_HandleTypeDef*) transport->args;
    HAL_StatusTypeDef ret = HAL_BUSY;
#if BENCH_PROFILE
    uint32_t start = bench_profile_clock();
#endif
    if (uart->gState == HAL_UART_STATE_READY){
        ret = HAL_UART_Transmit_IT(uart, (uint8_t *)buf, len);
        while (ret == HAL_OK && uart->gState != HAL_UART_STATE_READY){
            HAL_Delay(1);
        }

    }
#if BENCH_PROFILE
    bench_profile_record(PROFILE_UART_TX, bench_profile_clock() - start);
#endif
    return (ret == HAL_OK) ? len : 0;
}

size_t cubemx_transport_read(struct uxrCustomTransport* transport, uint8_t* buf, size_t len, int timeout, uint8_t* err){
#if BENCH_PROFILE
    /* Empty polls stay in RCL/XRCE elapsed time, avoiding timer reads on a hot path. */
    if (it_head == it_tail || len == 0U) return 0;
    uint32_t start = bench_profile_clock();
#endif
    size_t wrote = 0;
    while ((it_head != it_tail) && (wrote < len)){
        size_t head = it_head;
        buf[wrote] = *rx_byte(head);
        it_head = rx_next(head);
        wrote++;
    }

#if BENCH_PROFILE
    if (wrote) bench_profile_record(PROFILE_UART_RX, bench_profile_clock() - start);
#endif
    return wrote;
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
    size_t tail = it_tail;
    size_t next = rx_next(tail);
    /* Keep both indices in range and reserve one slot to distinguish full from empty. */
    if (next != it_head) {
        *rx_byte(tail) = it_data;
        it_tail = next;
    } else {
        ++rx_dropped;
    }

    HAL_UART_Receive_IT(huart, &it_data, 1);
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    ++rx_errors;
    /* HAL stops interrupt reception on overrun. Rearm for XRCE retries. */
    if (huart->RxState == HAL_UART_STATE_READY) {
        HAL_UART_Receive_IT(huart, &it_data, 1);
    }
}

#endif //RMW_UXRCE_TRANSPORT_CUSTOM

