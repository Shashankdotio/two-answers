"""Worker targets for isolation tests.

Spawned workers import their target by module path, so these must live in an
importable top-level module (not inside a test function).
"""

import json
import os
import signal
import time

from app import isolation


def echo(payload: bytes, workdir: str, options: dict) -> bytes:
    return payload


def report_environment(payload: bytes, workdir: str, options: dict) -> bytes:
    import resource

    return json.dumps(
        {
            "cwd": os.getcwd(),
            "workdir": workdir,
            "pid": os.getpid(),
            "applied": isolation.APPLIED_LIMITS,
            "cpu": resource.getrlimit(resource.RLIMIT_CPU),
            "fsize": resource.getrlimit(resource.RLIMIT_FSIZE),
            "nofile": resource.getrlimit(resource.RLIMIT_NOFILE),
            "core": resource.getrlimit(resource.RLIMIT_CORE),
        }
    ).encode()


def record_pid_then_sleep(payload: bytes, workdir: str, options: dict) -> bytes:
    with open(options["pid_file"], "w") as pid_file:
        pid_file.write(str(os.getpid()))
    time.sleep(3600)
    return b""


def ignore_sigterm_then_sleep(payload: bytes, workdir: str, options: dict) -> bytes:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    with open(options["pid_file"], "w") as pid_file:
        pid_file.write(str(os.getpid()))
    while True:
        time.sleep(0.05)


def spin_forever(payload: bytes, workdir: str, options: dict) -> bytes:
    while True:
        pass


def exit_immediately(payload: bytes, workdir: str, options: dict) -> bytes:
    os._exit(int(options.get("code", 3)))


def kill_self(payload: bytes, workdir: str, options: dict) -> bytes:
    os.kill(os.getpid(), signal.SIGKILL)
    return b""


def raise_error(payload: bytes, workdir: str, options: dict) -> bytes:
    raise RuntimeError("secret internal detail")


def return_oversized(payload: bytes, workdir: str, options: dict) -> bytes:
    return b"x" * int(options["size"])


def write_big_file(payload: bytes, workdir: str, options: dict) -> bytes:
    try:
        with open("big.bin", "wb") as big_file:
            big_file.write(b"x" * int(options["size"]))
            big_file.flush()
    except OSError as exc:
        return f"OSError:{exc.errno}".encode()
    return b"written"


def open_many_files(payload: bytes, workdir: str, options: dict) -> bytes:
    handles = []
    try:
        for _ in range(int(options["count"])):
            handles.append(open(os.devnull))
    except OSError as exc:
        return f"OSError:{exc.errno}:{len(handles)}".encode()
    return f"opened:{len(handles)}".encode()


def allocate_memory(payload: bytes, workdir: str, options: dict) -> bytes:
    try:
        block = bytearray(int(options["bytes"]))
        block[::4096] = b"x" * len(block[::4096])
    except MemoryError:
        return b"MemoryError"
    return b"allocated"


def return_garbage(payload: bytes, workdir: str, options: dict) -> bytes:
    return b"this is not json"


def return_wrong_shape(payload: bytes, workdir: str, options: dict) -> bytes:
    return b'{"status": "PASS"}'
