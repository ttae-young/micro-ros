#include "linorobot_sfi.h"
#include <math.h>

float linorobot_scalar_sin(float value) { return sinf(value); }
float linorobot_scalar_cos(float value) { return cosf(value); }
double linorobot_clamp_pwm(double value) { return fmax(-255.0, fmin(255.0, value)); }

uint64_t linorobot_encoder_sample(uint32_t round)
{
    static const float rpm[][2] = {
        {0, 0}, {30, 30}, {42, 66}, {68, 40}, {70, 70}, {-32, -32}, {-30, 30}, {12, -18}
    };
    const unsigned index = (round - 1U) % (sizeof rpm / sizeof *rpm);
    const union { float number; uint32_t bits; } left = { .number = rpm[index][0] };
    const union { float number; uint32_t bits; } right = { .number = rpm[index][1] };
    return ((uint64_t)right.bits << 32) | left.bits;
}

#if BENCH_SFI_ENABLED
#define MPU_WRAPPERS_INCLUDED_FROM_API_FILE
#include "FreeRTOS.h"
#include "task.h"
#include "SEGGER_RTT.h"
#include "lowfat_malloc.h"

static linorobot_control_t *closed_state;
static const void *closed_worker;
static uint32_t checks;

static bool within_control(uintptr_t base, uintptr_t address, size_t length, size_t alignment)
{
    return length <= sizeof(linorobot_control_t) &&
        address >= base && (address & (alignment - 1U)) == 0 &&
        address - base <= sizeof(linorobot_control_t) - length;
}

bool linorobot_sfi_register(linorobot_control_t *state, const void *worker)
{
    if (closed_state || !state || !worker || !lowfat_check_access(state, sizeof(*state))) return false;
    uintptr_t address = (uintptr_t)state;
    const size_t word = sizeof(uint32_t);
    uintptr_t tail = address + sizeof(*state) - word;
    if (!within_control(address, address, word, word) ||
        !within_control(address, tail, word, word) ||
        within_control(address, address - word, word, word) ||
        within_control(address, address + sizeof(*state), word, word) ||
        within_control(address, address + 1U, word, word)) return false;
    closed_state = state;
    closed_worker = worker;
    return true;
}

uint32_t linorobot_sfi_checks(void)
{
    return checks;
}

static void validate_access(uintptr_t address, size_t length, size_t alignment)
{
    if (closed_state && xTaskGetCurrentTaskHandle() == closed_worker &&
        within_control((uintptr_t)closed_state, address, length, alignment)) {
        ++checks;
        return;
    }
    SEGGER_RTT_WriteString(0, "[BENCH ERROR] Linorobot2 SFI state access\n");
    for (;;) vTaskDelay(pdMS_TO_TICKS(1000));
}

float linorobot_sfi_read_float(const float *address)
{
    validate_access((uintptr_t)address, sizeof(*address), _Alignof(float));
    return *address;
}

double linorobot_sfi_read_double(const double *address)
{
    validate_access((uintptr_t)address, sizeof(*address), _Alignof(double));
    return *address;
}

uint32_t linorobot_sfi_read_u32(const uint32_t *address)
{
    validate_access((uintptr_t)address, sizeof(*address), _Alignof(uint32_t));
    return *address;
}

void linorobot_sfi_write_float(float *address, float value)
{
    validate_access((uintptr_t)address, sizeof(*address), _Alignof(float));
    *address = value;
}

void linorobot_sfi_write_double(volatile double *address, double value)
{
    validate_access((uintptr_t)address, sizeof(*address), _Alignof(double));
    *address = value;
}

void linorobot_sfi_write_u32(uint32_t *address, uint32_t value)
{
    validate_access((uintptr_t)address, sizeof(*address), _Alignof(uint32_t));
    *address = value;
}
#endif
