"""Run one evaluation in a disposable, resource-limited worker process.

Lifecycle of ``run_isolated``:

1. The parent creates a private per-job directory and writes the request
   payload into it (a file, so the parent never blocks writing into a pipe
   while the worker is still starting).
2. It spawns a fresh worker (``spawn`` start method, one worker per job).
3. The worker changes into the job directory, applies OS resource limits, runs
   the target function and sends exactly one bounded ``bytes`` message back
   over a ``multiprocessing`` pipe. No pickle is used for results.
4. The parent waits for that message against ONE monotonic deadline that
   starts before the worker is spawned. On expiry, a crash or an oversized
   message the worker is terminated (SIGTERM), given a grace period, then
   killed (SIGKILL), reaped, and the job directory is removed.

Platform behaviour (see ``apply_limits``):

* CPU time, file size, open-file and core-dump limits use ``setrlimit`` and
  were verified on macOS. They are expected to work on Linux as well.
* An address-space limit is Linux-only and OFF by default. ``setrlimit``
  refuses RLIMIT_AS/RLIMIT_DATA on macOS, and the Linux behaviour with DuckDB
  has not been verified, so it is opt-in via
  ``TWOANSWERS_WORKER_ADDRESS_SPACE_MB``.
* ``PR_SET_PDEATHSIG`` (kill the worker if the API process dies) is Linux-only
  and unverified.

Known limitation, kept on purpose: cancelling the awaiting request releases
the Phase 1 concurrency slot while this function may still be running in its
threadpool thread; the deadline bounds how long that can last. Separately,
FastAPI parses and validates the request body on the event loop before the
endpoint runs; that is outside this module.
"""

import logging
import multiprocessing as mp
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

try:  # POSIX only
    import resource
except ImportError:  # pragma: no cover - Windows
    resource = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# Seconds to wait after SIGTERM before escalating to SIGKILL, and to wait for
# the process to disappear after SIGKILL. Module-level so tests can shorten them.
TERMINATE_GRACE_SECONDS = 0.5
KILL_WAIT_SECONDS = 5.0

IS_LINUX = sys.platform.startswith("linux")


class WorkerError(Exception):
    """Base class; messages never contain user data."""


class WorkerStartError(WorkerError):
    pass


class WorkerTimeout(WorkerError):
    pass


class WorkerCrashed(WorkerError):
    def __init__(self, exitcode: int | None) -> None:
        super().__init__("The worker exited without returning a result.")
        self.exitcode = exitcode

    @property
    def hit_cpu_limit(self) -> bool:
        return self.exitcode == -signal.SIGXCPU


class WorkerOutputError(WorkerError):
    pass


def _env_number(name: str, default: float | None, minimum: float) -> float | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= minimum else default


@dataclass(frozen=True)
class WorkerLimits:
    cpu_seconds: int = 8
    file_size_bytes: int = 64 * 1024 * 1024
    open_files: int = 128
    # Linux only, opt-in. None means "do not set".
    address_space_bytes: int | None = None

    @classmethod
    def from_env(cls) -> "WorkerLimits":
        address_space_mb = _env_number("TWOANSWERS_WORKER_ADDRESS_SPACE_MB", None, 64)
        return cls(
            cpu_seconds=int(_env_number("TWOANSWERS_WORKER_CPU_SECONDS", 8, 1) or 8),
            file_size_bytes=int(
                (_env_number("TWOANSWERS_WORKER_FILE_SIZE_MB", 64, 1) or 64) * 1024 * 1024
            ),
            open_files=int(_env_number("TWOANSWERS_WORKER_OPEN_FILES", 128, 16) or 128),
            address_space_bytes=(
                int(address_space_mb * 1024 * 1024) if address_space_mb else None
            ),
        )


# Filled in inside the worker process; lets tests inspect what was applied.
APPLIED_LIMITS: dict[str, str] = {}


def _set_limit(name: str, value: int, hard_extra: int = 0) -> str:
    if resource is None:
        return "skipped: resource module unavailable"
    which = getattr(resource, name, None)
    if which is None:
        return "skipped: not defined on this platform"
    soft, hard = resource.getrlimit(which)
    infinity = resource.RLIM_INFINITY
    new_soft = value if soft == infinity else min(value, soft)
    new_hard = new_soft + hard_extra
    if hard != infinity:
        new_hard = min(new_hard, hard)
    new_soft = min(new_soft, new_hard)
    try:
        resource.setrlimit(which, (new_soft, new_hard))
    except (ValueError, OSError) as exc:
        return f"skipped: {exc}"
    return f"applied: soft={new_soft} hard={new_hard}"


def apply_limits(limits: WorkerLimits) -> dict[str, str]:
    """Apply resource limits to the current (worker) process."""
    applied = {
        # SIGXCPU at the soft limit, SIGKILL two seconds later at the hard one.
        "cpu": _set_limit("RLIMIT_CPU", limits.cpu_seconds, hard_extra=2),
        # CPython ignores SIGXFSZ, so exceeding this raises OSError(EFBIG).
        "file_size": _set_limit("RLIMIT_FSIZE", limits.file_size_bytes),
        "open_files": _set_limit("RLIMIT_NOFILE", limits.open_files),
        "core_dump": _set_limit("RLIMIT_CORE", 0),
    }
    if limits.address_space_bytes is None:
        applied["address_space"] = "skipped: not configured"
    elif not IS_LINUX:
        applied["address_space"] = "skipped: only supported on Linux"
    else:
        applied["address_space"] = _set_limit("RLIMIT_AS", limits.address_space_bytes)
    return applied


def _set_parent_death_signal(parent_pid: int) -> str:
    """Linux only (unverified): SIGKILL this worker if the API process dies.

    The kernel delivers it when the *thread* that spawned the worker exits.
    That thread is the one blocked in run_isolated, so it outlives the worker.
    """
    if not IS_LINUX:
        return "skipped: only supported on Linux"
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        pr_set_pdeathsig = 1
        if libc.prctl(pr_set_pdeathsig, int(signal.SIGKILL), 0, 0, 0) != 0:
            return "skipped: prctl failed"
        if os.getppid() != parent_pid:  # parent already gone
            os._exit(1)
    except Exception as exc:  # noqa: BLE001
        return f"skipped: {type(exc).__name__}"
    return "applied"


def _child_main(
    conn: Any,
    target: Callable[[bytes, str, dict], bytes],
    workdir: str,
    options: dict,
    limits: WorkerLimits,
    parent_pid: int,
) -> None:
    status = 1
    try:
        with open(os.path.join(workdir, "request.bin"), "rb") as request_file:
            payload = request_file.read()
        os.chdir(workdir)
        APPLIED_LIMITS["parent_death_signal"] = _set_parent_death_signal(parent_pid)
        APPLIED_LIMITS.update(apply_limits(limits))
        result = target(payload, workdir, options)
        conn.send_bytes(result)
        status = 0
    except BaseException as exc:  # noqa: BLE001 - details stay in this process
        logger.error("Worker failed: %s", type(exc).__name__)
    finally:
        try:
            conn.close()
        except OSError:
            pass
    sys.exit(status)


def _stop_process(process: Any) -> None:
    """Terminate, wait a grace period, kill, and always reap."""
    if process is None:
        return
    try:
        if process.is_alive():
            process.terminate()
            process.join(TERMINATE_GRACE_SECONDS)
            if process.is_alive():
                logger.warning("Worker ignored SIGTERM; sending SIGKILL")
                process.kill()
                process.join(KILL_WAIT_SECONDS)
        else:
            process.join(0)
        if process.is_alive():
            logger.error("Worker could not be reaped")
            return
        process.close()
    except (ValueError, OSError) as exc:
        logger.error("Worker cleanup failed: %s", type(exc).__name__)


_start_lock = threading.Lock()


@contextmanager
def _without_parent_main() -> Iterator[None]:
    """Stop ``spawn`` from re-running the parent's ``__main__`` in the worker.

    By default a spawned child first imports whatever script or module started
    the parent. Under a host's own launcher (Vercel Functions) that starts the
    web server a second time, and the worker never reaches its job. Workers only
    need their target, which is imported by module path, so the two attributes
    ``multiprocessing`` reads are hidden while the child is being started and
    restored immediately afterwards. A target defined in ``__main__`` itself
    therefore cannot be used.
    """
    main = sys.modules.get("__main__")
    if main is None:
        yield
        return
    missing = object()
    with _start_lock:      # module attributes are shared by every request thread
        saved = {name: main.__dict__.get(name, missing) for name in ("__file__", "__spec__")}
        try:
            main.__dict__.pop("__file__", None)
            main.__spec__ = None
            yield
        finally:
            for name, value in saved.items():
                if value is missing:
                    main.__dict__.pop(name, None)
                else:
                    main.__dict__[name] = value


def run_isolated(
    target: Callable[[bytes, str, dict], bytes],
    payload: bytes,
    *,
    deadline_seconds: float,
    max_output_bytes: int,
    limits: WorkerLimits | None = None,
    options: dict | None = None,
    temp_root: str | None = None,
) -> bytes:
    """Run ``target(payload, workdir, options)`` in a disposable worker.

    ``target`` must be importable by module path (a top-level function). It
    returns the bytes to send back, which must be at most ``max_output_bytes``.
    Raises a ``WorkerError`` subclass on timeout, crash, bad output or failure
    to start. The deadline covers worker startup and everything after it.
    """
    deadline = time.monotonic() + deadline_seconds
    limits = limits or WorkerLimits()
    workdir = tempfile.mkdtemp(prefix="twoanswers-job-", dir=temp_root)
    process = None
    parent_conn = None
    child_conn = None
    try:
        with open(os.path.join(workdir, "request.bin"), "wb") as request_file:
            request_file.write(payload)

        context = mp.get_context("spawn")
        parent_conn, child_conn = context.Pipe(duplex=False)
        process = context.Process(
            target=_child_main,
            args=(child_conn, target, workdir, options or {}, limits, os.getpid()),
            daemon=True,
        )
        try:
            with _without_parent_main():
                process.start()
        except Exception as exc:
            raise WorkerStartError("The worker could not be started.") from exc
        # Drop the parent's copy of the write end so a dead worker shows up
        # as EOF instead of an eternal wait.
        child_conn.close()
        child_conn = None

        remaining = deadline - time.monotonic()
        if remaining <= 0 or not parent_conn.poll(remaining):
            raise WorkerTimeout("The evaluation exceeded its deadline.")
        try:
            return parent_conn.recv_bytes(max_output_bytes)
        except EOFError as exc:
            process.join(1)
            raise WorkerCrashed(process.exitcode) from exc
        except OSError as exc:
            raise WorkerOutputError("The worker returned an oversized or invalid message.") from exc
    finally:
        for connection in (parent_conn, child_conn):
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
        _stop_process(process)
        shutil.rmtree(workdir, ignore_errors=True)
