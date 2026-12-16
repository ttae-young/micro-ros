/* Adapted from Linorobot2 Humble (077cfee58d6f7b9fd376857b104158c1b3b696e3).
 * Copyright (c) 2021 Juan Miguel Jimeno. SPDX-License-Identifier: Apache-2.0
 */
#include "linorobot_control.h"
#include "main.h"
#include <math.h>

extern uint32_t app_gate(uint32_t op);

static const float wheel_circumference = 0.065f * 3.14159265358979323846f;
static const float half_track = 0.095f;
static const float step_seconds = 0.02f;
static const float rpm_limit = 180.0f;
static const float encoder_rpm[][2] = {
    {0, 0}, {30, 30}, {42, 66}, {68, 40}, {70, 70}, {-32, -32}, {-30, 30}, {12, -18}
};

static double wheel_pid(double *integral, double *previous_error, float target, float actual)
{
    double error = target - actual;
    double derivative = error - *previous_error;
    *integral += error;
    if (target == 0.0f && error == 0.0f) {
        *integral = 0.0;
        derivative = 0.0;
    }
    *previous_error = error;
    double output = 0.6 * error + 0.08 * *integral + 0.02 * derivative;
    return fmax(-255.0, fmin(255.0, output));
}

void linorobot_worker(void *argument)
{
    linorobot_control_t *state = argument;
    state->application_control = __get_CONTROL();
    app_gate(LINO_WAIT);
    for (;;) {
        float forward_rpm = state->command_forward * 60.0f / wheel_circumference;
        float turn_rpm = state->command_turn * half_track * 60.0f / wheel_circumference;
        float peak = fabsf(forward_rpm) + fabsf(turn_rpm);
        if (peak > rpm_limit) {
            float scale = rpm_limit / peak;
            forward_rpm *= scale;
            turn_rpm *= scale;
        }
        app_gate(LINO_KINEMATICS_END);

        const float *actual = encoder_rpm[(state->round - 1U) % (sizeof encoder_rpm / sizeof encoder_rpm[0])];
        state->left_pwm = wheel_pid(&state->left_integral, &state->left_error, forward_rpm - turn_rpm, actual[0]);
        state->right_pwm = wheel_pid(&state->right_integral, &state->right_error, forward_rpm + turn_rpm, actual[1]);
        app_gate(LINO_PID_END);

        float velocity = (actual[0] + actual[1]) * wheel_circumference / 120.0f;
        float yaw_rate = (actual[1] - actual[0]) * wheel_circumference / (120.0f * half_track);
        float heading = state->heading;
        state->x += velocity * cosf(heading) * step_seconds;
        state->y += velocity * sinf(heading) * step_seconds;
        heading += yaw_rate * step_seconds;
        state->heading = heading;
        state->orientation_z = sinf(heading * 0.5f);
        state->orientation_w = cosf(heading * 0.5f);
        state->velocity = velocity;
        state->yaw_rate = yaw_rate;
        app_gate(LINO_DONE);
    }
}
