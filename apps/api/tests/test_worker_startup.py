"""Workers must start even when the parent's __main__ is a host launcher that
serves at import time (as on Vercel Functions)."""

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app import isolation

API = Path(__file__).resolve().parents[1]

# No __name__ == "__main__" guard: re-running this file in a worker would "serve" again.
LAUNCHER = '''
import sys, time
from pathlib import Path
if __name__ == "__mp_main__":
    Path(sys.argv[0]).with_name("rerun.marker").write_text("re-run")
    time.sleep(60)
from app import evaluation_engine as engine
from app.ai_models import PlanRequest
from app.profiling import profile_tables
engine.QUERY_TIMEOUT_SECONDS = 20
result = profile_tables(PlanRequest(question="abc", tables=[{"name": "t", "csv": "a\\n1\\n"}]))
print("OK" if result.profile else result.error.code, flush=True)
'''


@pytest.mark.parametrize("as_module", [False, True], ids=["script", "python -m"])
def test_a_worker_does_not_rerun_the_launcher(tmp_path, as_module) -> None:
    launcher = tmp_path / "host_launcher.py"
    launcher.write_text(LAUNCHER)
    command = [sys.executable, "-m", "host_launcher"] if as_module else [sys.executable, str(launcher)]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(tmp_path), str(API)])}
    done = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "OK", done.stderr[-2000:]
    assert not (tmp_path / "rerun.marker").exists()


def main_attributes() -> tuple:
    main = sys.modules["__main__"].__dict__
    return ("__file__" in main, main.get("__file__"), "__spec__" in main, main.get("__spec__"))


def test_main_is_restored_after_starting_even_when_starting_fails() -> None:
    before = main_attributes()
    with isolation._without_parent_main():
        assert getattr(sys.modules["__main__"], "__file__", None) is None
        assert sys.modules["__main__"].__spec__ is None
    assert main_attributes() == before
    with pytest.raises(RuntimeError), isolation._without_parent_main():
        raise RuntimeError("start failed")
    assert main_attributes() == before


def test_concurrent_starts_leave_main_as_it_was() -> None:
    before = main_attributes()

    def start_many() -> None:
        for _ in range(200):
            with isolation._without_parent_main():
                assert sys.modules["__main__"].__spec__ is None

    threads = [threading.Thread(target=start_many) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert main_attributes() == before
