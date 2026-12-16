"""Drive the on-board micro-ROS node from ROS 2 Humble and verify its replies."""
import argparse
from array import array
import csv
import math
from pathlib import Path
import statistics
from struct import Struct
import time

import rclpy
from geometry_msgs.msg import Twist
from nav_msgs.msg import Odometry
from std_msgs.msg import UInt8MultiArray

WARMUP = 10
SAMPLES = 100
PAYLOAD_SIZES = (64, 96, 128, 256, 512, 1024, 2048, 4096)
COMMAND = Struct("<Idd")
RESPONSE = Struct("<Iddddd")
ENCODER_RPM = [(0, 0), (30, 30), (42, 66), (68, 40), (70, 70),
               (-32, -32), (-30, 30), (12, -18)]


def wait_until(node, predicate, deadline, error):
    while not predicate():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(error)
        rclpy.spin_once(node, timeout_sec=min(remaining, 0.1))


def padding(sequence, first, end):
    return bytes((sequence + index) & 255 for index in range(first, end))


def payload_request(sequence, forward, turn, size):
    msg = UInt8MultiArray()
    msg.data = array("B", COMMAND.pack(sequence, forward, turn) + padding(sequence, COMMAND.size, size))
    return msg


def payload_response(msg, size):
    data = bytes(msg.data)
    if len(data) != size or msg.layout.dim or msg.layout.data_offset:
        raise ValueError(f"Invalid Odometry payload layout or size, expected {size} data bytes")
    sequence, *values = RESPONSE.unpack_from(data)
    if not 1 <= sequence <= WARMUP + SAMPLES or data[RESPONSE.size:] != padding(sequence, RESPONSE.size, size):
        raise ValueError(f"Odometry payload verification failed at round {sequence}")
    return sequence, values


def legacy_request(_sequence, forward, turn):
    msg = Twist()
    msg.linear.x = forward
    msg.angular.z = turn
    return msg


def legacy_response(msg):
    stamp = msg.header.stamp
    sequence = stamp.sec * 50 + stamp.nanosec // 20_000_000
    if msg.header.frame_id != "odom" or msg.child_frame_id != "base_footprint":
        raise ValueError(f"Unexpected Odometry frames at round {sequence}")
    position = msg.pose.pose.position
    orientation = msg.pose.pose.orientation
    yaw = 2 * math.atan2(orientation.z, orientation.w)
    return sequence, (position.x, position.y, yaw, msg.twist.twist.linear.x, msg.twist.twist.angular.z)


def run(node, writer, size=None):
    reply = {}
    if size is None:
        command_type, response_type = Twist, Odometry
        command_topic, response_topic = "/linorobot2_bench/cmd_vel", "/linorobot2_bench/odom"
        request = legacy_request
        validate = legacy_response
    else:
        command_type = response_type = UInt8MultiArray
        command_topic, response_topic = "/linorobot2_bench/cmd_payload", "/linorobot2_bench/odom_payload"

        def request(sequence, forward, turn):
            return payload_request(sequence, forward, turn, size)

        def validate(msg):
            return payload_response(msg, size)

    def receive(msg):
        received = time.perf_counter_ns()
        sequence, values = validate(msg)
        reply[sequence] = (values, received)

    node.create_subscription(response_type, response_topic, receive, 10)
    pub = node.create_publisher(command_type, command_topic, 10)
    wait_until(node, lambda: pub.get_subscription_count() and node.count_publishers(response_topic),
               time.monotonic() + 40, "Board endpoints not discovered")

    x = y = heading = 0.0
    measured = []
    writer.writerow(["round", "phase", "host_round_trip_us", "x_m", "y_m", "yaw_rad", "payload_bytes"])
    for i in range(1, WARMUP + SAMPLES + 1):
        forward = (0.15, 0.25, 0.30, 0.10, 0.35, -0.15, 0.0, 0.0)[(i - 1) % 8]
        turn = (0.0, 0.0, 0.6, -0.6, 0.0, 0.0, 0.9, -0.5)[(i - 1) % 8]
        command = request(i, forward, turn)
        start = time.perf_counter_ns()
        pub.publish(command)
        wait_until(node, lambda: i in reply, time.monotonic() + 12,
                   f"No Odometry response for round {i}")
        actual_values, received = reply.pop(i)

        left, right = ENCODER_RPM[(i - 1) % len(ENCODER_RPM)]
        velocity = (left + right) * (0.065 * math.pi) / 120
        yaw_rate = (right - left) * (0.065 * math.pi) / (120 * 0.095)
        x += 0.02 * velocity * math.cos(heading)
        y += 0.02 * velocity * math.sin(heading)
        heading += 0.02 * yaw_rate
        pairs = tuple(zip(actual_values, (x, y, heading, velocity, yaw_rate), strict=True))
        if any(not math.isclose(actual, expected, rel_tol=1e-5, abs_tol=2e-5) for actual, expected in pairs):
            raise ValueError(f"Odometry verification failed at round {i}: {pairs}")
        elapsed = (received - start) / 1_000
        phase = "warmup" if i <= WARMUP else "measured"
        writer.writerow([i, phase, f"{elapsed:.3f}", *actual_values[:3], size])
        if i > WARMUP:
            measured.append(elapsed)
    return measured


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--payload-bytes", type=int, choices=PAYLOAD_SIZES)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = rclpy.create_node("linorobot2_replay")
    try:
        with args.output.open("x", newline="", encoding="utf-8") as output:
            elapsed = run(node, csv.writer(output), args.payload_bytes)
        print(f"PASS verified={len(elapsed)} mean_host_round_trip_us={statistics.mean(elapsed):.3f}")
        print(args.output)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
