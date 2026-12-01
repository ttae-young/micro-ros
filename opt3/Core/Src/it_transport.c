#include <uxr/client/transport.h>

#include <rmw_microxrcedds_c/config.h>

#include "main.h"
#include "cmsis_os.h"

#include <unistd.h>
#include <stdio.h>
#include <string.h>
#include <stdbool.h>

#ifdef RMW_UXRCE_TRANSPORT_CUSTOM

// --- micro-ROS Transports ---
#define UART_IT_BUFFER_SIZE 8192

static uint8_t it_buffer[UART_IT_BUFFER_SIZE] __attribute__((section(".uart_rx_pool")));
static volatile uint32_t rx_dropped;

uint32_t bench_uart_dropped_bytes(void) { return rx_dropped; }
static uint8_t it_data;
static volatile size_t it_head = 0, it_tail = 0;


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

    HAL_StatusTypeDef ret;
    if (uart->gState == HAL_UART_STATE_READY){
        ret = HAL_UART_Transmit_IT(uart, (uint8_t *)buf, len);
        while (ret == HAL_OK && uart->gState != HAL_UART_STATE_READY){
            HAL_Delay(1);
        }

        return (ret == HAL_OK) ? len : 0;
    }else{
        return 0;
    }
}

size_t cubemx_transport_read(struct uxrCustomTransport* transport, uint8_t* buf, size_t len, int timeout, uint8_t* err){
    size_t wrote = 0;
    while ((it_head != it_tail) && (wrote < len)){
        buf[wrote] = it_buffer[it_head];
        it_head = (it_head + 1) % UART_IT_BUFFER_SIZE;
        wrote++;
    }

    return wrote;
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
    size_t tail = it_tail;
    size_t next = (tail + 1U) % UART_IT_BUFFER_SIZE;
    /* Keep both indices in range and reserve one slot to distinguish full from empty. */
    if (next != it_head) {
        it_buffer[tail] = it_data;
        it_tail = next;
    } else {
        ++rx_dropped;
    }

    HAL_UART_Receive_IT(huart, &it_data, 1);
}

#endif //RMW_UXRCE_TRANSPORT_CUSTOM

