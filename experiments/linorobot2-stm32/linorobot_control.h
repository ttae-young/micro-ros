#ifndef LINOROBOT_CONTROL_H
#define LINOROBOT_CONTROL_H

#include <stdint.h>

enum { LINO_WAIT, LINO_KINEMATICS_END, LINO_PID_END, LINO_DONE };
typedef struct {
    double left_integral, left_error, right_integral, right_error;
    volatile double left_pwm, right_pwm;
    float command_forward, command_turn;
    float x, y, heading, orientation_z, orientation_w, velocity, yaw_rate;
    uint32_t round, application_control;
} linorobot_control_t;

void linorobot_worker(void *argument);

#endif
