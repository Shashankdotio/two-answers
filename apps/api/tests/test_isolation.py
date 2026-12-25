import json
import multiprocessing
import os
import signal
import subprocess
import sys
import time

import pytest

import app.isolation as isolation
from app.isolation import (
    IS_LINUX,
    WorkerCrashed,
    WorkerLimits,
    WorkerOutputError,
    WorkerTimeout,
    run_isolated,
)

import isolation_targets as targets

MAX_OUT = 1024 * 1024
IS_MAC = sys.platform == "darwin"


def run(target, payload=b"", *, deadline=30, max_out=MAX_OUT, limits=None, tmp_path=None, **options):
    return run_isolated(
        target,
        payload,
        deadline_seconds=deadline,
        max_output_bytes=max_out,
        limits=limits or WorkerLimits(),
        options=options,
        temp_root=str(tmp_path) if tmp_path else None,
    )


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_dead(pid: int, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not pid_alive(pid):
            return True
        time.sleep(0.05)
    return not pid_alive(pid)


def assert_clean(tmp_path) -> None:
    assert os.listdir(tmp_path) == [], "job directory was not removed"
    assert multiprocessing.active_children() == [], "worker was not reaped"


# ---------- happy path ----------

def test_roundtrip_runs_in_private_job_directory(tmp_path) -> None:
    data = run(targets.report_environment, b"payload", tmp_path=tmp_path)
    report = json.loads(data)
    assert os.path.realpath(report["cwd"]) == os.path.realpath(report["workdir"])
    assert os.path.realpath(report["workdir"]).startswith(os.path.realpath(tmp_path))
    assert report["pid"] != os.getpid()
    assert_clean(tmp_path)


def test_payload_is_delivered_and_result_returned(tmp_path) -> None:
    assert run(targets.echo, b"\x00\x01hello" * 1000, tmp_path=tmp_path) == b"\x00\x01hello" * 1000
    assert_clean(tmp_path)


def test_output_exactly_at_cap_is_accepted(tmp_path) -> None:
    data = run(targets.return_oversized, max_out=5000, size=5000, tmp_path=tmp_path)
    assert len(data) == 5000
    assert_clean(tmp_path)


# ---------- deadline, termination, kill fallback ----------

def test_deadline_kills_sleeping_worker_and_cleans_up(tmp_path) -> None:
    pid_file = tmp_path.parent / (tmp_path.name + ".pid")
    started = time.monotonic()
    with pytest.raises(WorkerTimeout):
        run(targets.record_pid_then_sleep, deadline=3, tmp_path=tmp_path, pid_file=str(pid_file))
    assert time.monotonic() - started < 3 + isolation.TERMINATE_GRACE_SECONDS + 3
    if pid_file.exists():  # the worker may not have started on a very slow machine
        assert wait_dead(int(pid_file.read_text()))
    assert_clean(tmp_path)


def test_startup_time_counts_against_the_deadline(tmp_path) -> None:
    started = time.monotonic()
    with pytest.raises(WorkerTimeout):
        run(targets.echo, deadline=0.05, tmp_path=tmp_path)
    assert time.monotonic() - started < 5
    assert_clean(tmp_path)


def test_worker_ignoring_sigterm_is_killed(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setattr(isolation, "TERMINATE_GRACE_SECONDS", 0.2)
    pid_file = tmp_path.parent / (tmp_path.name + ".pid")
    with caplog.at_level("WARNING", logger="app.isolation"):
        with pytest.raises(WorkerTimeout):
            run(targets.ignore_sigterm_then_sleep, deadline=4, tmp_path=tmp_path, pid_file=str(pid_file))
    if pid_file.exists():  # SIGTERM handler was installed before the deadline
        assert any("ignored SIGTERM" in r.message for r in caplog.records)
        assert wait_dead(int(pid_file.read_text()))
    assert_clean(tmp_path)


# ---------- crashes and bad output ----------

@pytest.mark.parametrize(
    "target, options, exitcode",
    [
        (targets.exit_immediately, {"code": 3}, 3),
        (targets.kill_self, {}, -signal.SIGKILL),
        (targets.raise_error, {}, 1),
    ],
)
def test_worker_crash_is_reported_without_internal_details(tmp_path, target, options, exitcode) -> None:
    with pytest.raises(WorkerCrashed) as excinfo:
        run(target, tmp_path=tmp_path, **options)
    assert excinfo.value.exitcode == exitcode
    assert "secret" not in str(excinfo.value)
    assert_clean(tmp_path)


def test_oversized_output_is_rejected_and_worker_stopped(tmp_path) -> None:
    with pytest.raises(WorkerOutputError):
        run(targets.return_oversized, max_out=1000, size=5000, tmp_path=tmp_path)
    assert_clean(tmp_path)


def test_many_mixed_runs_leave_no_orphans_or_leaked_descriptors(tmp_path) -> None:
    def open_fds() -> int:
        return len(os.listdir("/dev/fd"))

    run(targets.echo, tmp_path=tmp_path)  # warm up lazily created descriptors
    before = open_fds()
    for _ in range(3):
        run(targets.echo, tmp_path=tmp_path)
        with pytest.raises(WorkerCrashed):
            run(targets.exit_immediately, tmp_path=tmp_path)
        with pytest.raises(WorkerOutputError):
            run(targets.return_oversized, max_out=10, size=100, tmp_path=tmp_path)
        with pytest.raises(WorkerTimeout):
            run(targets.spin_forever, deadline=1.0, tmp_path=tmp_path)
    assert_clean(tmp_path)
    assert open_fds() <= before + 2


# ---------- resource limits ----------

def test_cpu_limit_stops_a_busy_worker_before_the_deadline(tmp_path) -> None:
    started = time.monotonic()
    with pytest.raises(WorkerCrashed) as excinfo:
        run(targets.spin_forever, deadline=20, limits=WorkerLimits(cpu_seconds=1), tmp_path=tmp_path)
    assert excinfo.value.hit_cpu_limit
    assert time.monotonic() - started < 10
    assert_clean(tmp_path)


def test_file_size_limit_blocks_large_writes(tmp_path) -> None:
    limits = WorkerLimits(file_size_bytes=1024 * 1024)
    assert run(targets.write_big_file, limits=limits, tmp_path=tmp_path, size=512 * 1024) == b"written"
    blocked = run(targets.write_big_file, limits=limits, tmp_path=tmp_path, size=3 * 1024 * 1024)
    assert blocked == b"OSError:27"  # EFBIG
    assert_clean(tmp_path)


def test_open_file_limit_is_enforced(tmp_path) -> None:
    result = run(targets.open_many_files, limits=WorkerLimits(open_files=64), tmp_path=tmp_path, count=500)
    assert result.startswith(b"OSError:24:")  # EMFILE
    assert int(result.split(b":")[2]) < 64
    assert_clean(tmp_path)


def test_limits_report_core_dumps_disabled_and_values_applied(tmp_path) -> None:
    limits = WorkerLimits(cpu_seconds=5, file_size_bytes=8 * 1024 * 1024, open_files=100)
    report = json.loads(run(targets.report_environment, limits=limits, tmp_path=tmp_path))
    assert report["cpu"][0] == 5
    assert report["fsize"][0] == 8 * 1024 * 1024
    assert report["nofile"][0] == 100
    assert report["core"] == [0, 0]
    for name in ("cpu", "file_size", "open_files", "core_dump"):
        assert report["applied"][name].startswith("applied"), report["applied"]
    assert report["applied"]["address_space"] == "skipped: not configured"


def test_default_limits_do_not_include_an_address_space_limit() -> None:
    assert WorkerLimits().address_space_bytes is None


def test_limits_from_env(monkeypatch) -> None:
    monkeypatch.setenv("TWOANSWERS_WORKER_CPU_SECONDS", "3")
    monkeypatch.setenv("TWOANSWERS_WORKER_FILE_SIZE_MB", "2")
    monkeypatch.setenv("TWOANSWERS_WORKER_OPEN_FILES", "garbage")
    monkeypatch.setenv("TWOANSWERS_WORKER_ADDRESS_SPACE_MB", "1024")
    limits = WorkerLimits.from_env()
    assert limits.cpu_seconds == 3
    assert limits.file_size_bytes == 2 * 1024 * 1024
    assert limits.open_files == 128  # invalid value falls back to the default
    assert limits.address_space_bytes == 1024 * 1024 * 1024


# ---------- platform-specific behaviour ----------

@pytest.mark.skipif(IS_LINUX, reason="address-space limits are applied on Linux")
def test_address_space_limit_is_skipped_on_non_linux(tmp_path) -> None:
    limits = WorkerLimits(address_space_bytes=512 * 1024 * 1024)
    report = json.loads(run(targets.report_environment, limits=limits, tmp_path=tmp_path))
    assert report["applied"]["address_space"] == "skipped: only supported on Linux"
    assert report["applied"]["parent_death_signal"] == "skipped: only supported on Linux"
    # Everything else is still enforced.
    assert report["applied"]["cpu"].startswith("applied")


@pytest.mark.skipif(not IS_MAC, reason="documents macOS refusing RLIMIT_AS")
def test_macos_setrlimit_refuses_address_space() -> None:
    """Why the address-space limit is Linux-only: macOS rejects it."""
    import resource

    with pytest.raises((ValueError, OSError)):
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))


# These two run only on Linux and have NOT been executed by the author, who
# had only macOS available. They are the checks to run before enabling the
# opt-in address-space limit in production.

@pytest.mark.skipif(not IS_LINUX, reason="Linux-only")
def test_linux_address_space_limit_stops_large_allocations(tmp_path) -> None:
    limits = WorkerLimits(address_space_bytes=1024 * 1024 * 1024)
    assert run(targets.allocate_memory, limits=limits, tmp_path=tmp_path, bytes=64 * 1024 * 1024) == b"allocated"
    assert run(targets.allocate_memory, limits=limits, tmp_path=tmp_path, bytes=3 * 1024 * 1024 * 1024) == b"MemoryError"


@pytest.mark.skipif(not IS_LINUX, reason="Linux-only")
def test_linux_worker_dies_when_parent_is_killed(tmp_path) -> None:
    pid_file = tmp_path / "worker.pid"
    script = (
        "import sys; sys.path.insert(0, %r); sys.path.insert(0, %r)\n"
        "import isolation_targets as t\n"
        "from app.isolation import run_isolated, WorkerLimits\n"
        "if __name__ == '__main__':\n"
        "    run_isolated(t.record_pid_then_sleep, b'', deadline_seconds=60, max_output_bytes=10,\n"
        "                 limits=WorkerLimits(), options={'pid_file': %r})\n"
    ) % (os.path.dirname(os.path.dirname(os.path.abspath(isolation.__file__))), os.path.dirname(os.path.abspath(__file__)), str(pid_file))
    parent = subprocess.Popen([sys.executable, "-c", script])
    try:
        for _ in range(100):
            if pid_file.exists() and pid_file.read_text():
                break
            time.sleep(0.1)
        worker_pid = int(pid_file.read_text())
        parent.kill()
        parent.wait()
        assert wait_dead(worker_pid, timeout=10)
    finally:
        parent.kill()
