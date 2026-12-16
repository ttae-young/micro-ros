"""Post-link verifier for the closed Linorobot2 control worker."""

import argparse
from pathlib import Path
import struct
import sys

from sfi_verify import audit, decode
from verify_worker import ELF, branch_target


APPLICATION = ("linorobot_worker", "linorobot_wheel_pid")
STATE_HOOKS = (
    "linorobot_sfi_read_float", "linorobot_sfi_read_double", "linorobot_sfi_read_u32",
    "linorobot_sfi_write_float", "linorobot_sfi_write_double", "linorobot_sfi_write_u32",
)
SCALAR_HOOKS = (
    "app_gate", "linorobot_encoder_sample", "linorobot_scalar_sin", "linorobot_scalar_cos",
    "linorobot_clamp_pwm", "__aeabi_f2d", "__aeabi_dadd", "__aeabi_dsub", "__aeabi_dmul",
)


def verify(path, expected_mode=None):
    elf = ELF(path.read_bytes())
    mode = struct.unpack("<I", elf.read(elf.addr("bench_policy_mode"), 4))[0]
    if mode not in (1, 2, 3) or expected_mode is not None and mode != expected_mode:
        raise ValueError(f"Unexpected firmware mode {mode}")
    for name in (*APPLICATION, "app_gate_impl", "app_gate"):
        start, size = elf.span(name)
        if not size:
            raise ValueError(f"Empty function: {name}")
        elf.read(start, size)
    start, size = elf.span("app_gate")
    gate = elf.read(start, size)
    if mode == 2:
        syscall_low = elf.addr("__syscalls_flash_start__")
        syscall_high = elf.addr("__syscalls_flash_end__")
        priv_low = elf.addr("__privileged_functions_start__")
        priv_high = elf.addr("__privileged_functions_end__")
        if gate != bytes.fromhex("47df7047") or not syscall_low <= start < syscall_high:
            raise ValueError("MPU gate must use SVC 71 from the syscall section")
        if not priv_low <= elf.addr("app_gate_impl") < priv_high:
            raise ValueError("MPU gate implementation is outside the privileged section")
    elif size != 4 or branch_target(gate, start, False) != elf.addr("app_gate_impl"):
        raise ValueError("Incorrect direct gate")
    if mode != 3:
        return mode

    # The only permitted calls out of the closed worker are checked memory
    # accessors, the authenticated task gate and scalar-only services.
    names = (*APPLICATION, *STATE_HOOKS, *SCALAR_HOOKS, "linorobot_sfi_register")
    for name in names:
        addr, size = elf.span(name)
        if not size:
            raise ValueError(f"Empty trusted or audited function: {name}")
        elf.read(addr, size)
    allowed = {elf.addr(name): name for name in (*APPLICATION, *STATE_HOOKS, *SCALAR_HOOKS)}
    if len(allowed) != len(APPLICATION + STATE_HOOKS + SCALAR_HOOKS):
        raise ValueError("Aliased gate or audited entry")
    graph, frames = {}, {}
    for name in APPLICATION:
        graph[name], frames[name] = audit(name, decode(elf, path, name), elf.addr(name),
                                         allowed, floating_point=True)
    if not set(STATE_HOOKS).issubset(set().union(*graph.values())):
        raise ValueError("Closed worker does not use all expected checked state accessors")

    def stack_bound(name, seen):
        if name in seen:
            raise ValueError("Recursive application call graph")
        calls = (stack_bound(target, {*seen, name}) for target in graph[name] if target in graph)
        return frames[name] + max(calls, default=0)

    if stack_bound(APPLICATION[0], set()) > 512:
        raise ValueError("Audited application call stack exceeds the reviewed bound")
    return mode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--mode", type=int, choices=(1, 2, 3))
    args = parser.parse_args()
    try:
        mode = verify(args.elf, args.mode)
    except (ValueError, KeyError, OSError, RuntimeError, struct.error) as error:
        sys.exit(f"[LINO VERIFY] FAIL: {error}")
    print(f"[LINO VERIFY] PASS mode={mode} closed_worker_sfi={int(mode == 3)}")


if __name__ == "__main__":
    main()
