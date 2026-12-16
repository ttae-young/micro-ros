/* Adapted from Linorobot2 Humble (077cfee58d6f7b9fd376857b104158c1b3b696e3).
 * Copyright (c) 2021 Juan Miguel Jimeno. SPDX-License-Identifier: Apache-2.0
 */
#include "linorobot_control.h"
#include "linorobot_sfi.h"
#include "main.h"
#include <math.h>

extern uint32_t app_gate(uint32_t op);

static const float wheel_circumference = 0.065f * 3.14159265358979323846f;
static const float half_track = 0.095f;
static const float step_seconds = 0.02f;
static const float rpm_limit = 180.0f;
#if BENCH_SFI_ENABLED
#define READ_FLOAT(field) linorobot_sfi_read_float(&(field))
#define READ_DOUBLE(field) linorobot_sfi_read_double(&(field))
#define READ_U32(field) linorobot_sfi_read_u32(&(field))
#define WRITE_FLOAT(field, value) linorobot_sfi_write_float(&(field), (value))
#define WRITE_DOUBLE(field, value) linorobot_sfi_write_double(&(field), (value))
#define WRITE_U32(field, value) linorobot_sfi_write_u32(&(field), (value))
#else
#define READ_FLOAT(field) (field)
#define READ_DOUBLE(field) (field)
#define READ_U32(field) (field)
#define WRITE_FLOAT(field, value) ((field) = (value))
#define WRITE_DOUBLE(field, value) ((field) = (value))
#define WRITE_U32(field, value) ((field) = (value))
#endif

static __attribute__((noinline, noclone)) double linorobot_wheel_pid(
    double *integral, double *previous_error, float target, float actual)
{
    double error = target - actual;
    double derivative = error - READ_DOUBLE(*previous_error);
    double accumulated = READ_DOUBLE(*integral) + error;
    if (target == 0.0f && error == 0.0f) {
        accumulated = 0.0;
        derivative = 0.0;
    }
    WRITE_DOUBLE(*integral, accumulated);
    WRITE_DOUBLE(*previous_error, error);
    double output = 0.6 * error + 0.08 * accumulated + 0.02 * derivative;
    return linorobot_clamp_pwm(output);
}

void linorobot_worker(void *argument)
{
    linorobot_control_t *state = argument;
    WRITE_U32(state->application_control, __get_CONTROL());
    app_gate(LINO_WAIT);
    for (;;) {
        float forward_rpm = READ_FLOAT(state->command_forward) * 60.0f / wheel_circumference;
        float turn_rpm = READ_FLOAT(state->command_turn) * half_track * 60.0f / wheel_circumference;
        float peak = fabsf(forward_rpm) + fabsf(turn_rpm);
        if (peak > rpm_limit) {
            float scale = rpm_limit / peak;
            forward_rpm *= scale;
            turn_rpm *= scale;
        }
        app_gate(LINO_KINEMATICS_END);

        uint64_t encoder = linorobot_encoder_sample(READ_U32(state->round));
        const union { uint32_t bits; float number; } left = { .bits = (uint32_t)encoder };
        const union { uint32_t bits; float number; } right = { .bits = (uint32_t)(encoder >> 32) };
        WRITE_DOUBLE(state->left_pwm,
            linorobot_wheel_pid(&state->left_integral, &state->left_error, forward_rpm - turn_rpm, left.number));
        WRITE_DOUBLE(state->right_pwm,
            linorobot_wheel_pid(&state->right_integral, &state->right_error, forward_rpm + turn_rpm, right.number));
        app_gate(LINO_PID_END);

        float velocity = (left.number + right.number) * wheel_circumference / 120.0f;
        float yaw_rate = (right.number - left.number) * wheel_circumference / (120.0f * half_track);
        float heading = READ_FLOAT(state->heading);
        WRITE_FLOAT(state->x, READ_FLOAT(state->x) + velocity * linorobot_scalar_cos(heading) * step_seconds);
        WRITE_FLOAT(state->y, READ_FLOAT(state->y) + velocity * linorobot_scalar_sin(heading) * step_seconds);
        heading += yaw_rate * step_seconds;
        WRITE_FLOAT(state->heading, heading);
        WRITE_FLOAT(state->orientation_z, linorobot_scalar_sin(heading * 0.5f));
        WRITE_FLOAT(state->orientation_w, linorobot_scalar_cos(heading * 0.5f));
        WRITE_FLOAT(state->velocity, velocity);
        WRITE_FLOAT(state->yaw_rate, yaw_rate);
        app_gate(LINO_DONE);
    }
}
