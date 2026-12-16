#ifndef LINOROBOT_SFI_H
#define LINOROBOT_SFI_H

#include "benchmark_config.h"
#include "linorobot_control.h"
#include <stdbool.h>
#include <stdint.h>

#if BENCH_SFI_ENABLED
bool linorobot_sfi_register(linorobot_control_t *state, const void *worker);
uint32_t linorobot_sfi_checks(void);
float linorobot_sfi_read_float(const float *address);
double linorobot_sfi_read_double(const double *address);
uint32_t linorobot_sfi_read_u32(const uint32_t *address);
void linorobot_sfi_write_float(float *address, float value);
void linorobot_sfi_write_double(volatile double *address, double value);
void linorobot_sfi_write_u32(uint32_t *address, uint32_t value);
#endif

/* Read-only deterministic encoder fixture with an index reduced to its length. */
uint64_t linorobot_encoder_sample(uint32_t round);
float linorobot_scalar_sin(float value);
float linorobot_scalar_cos(float value);
double linorobot_clamp_pwm(double value);

#endif
