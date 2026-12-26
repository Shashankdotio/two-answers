"""Guards for the files and switches a fresh clone or a deployment relies on."""

import subprocess
import sys
from pathlib import Path

from app.llm_check import load_env_file
from app.protection import DEFAULT_MAX_BODY_BYTES

API = Path(__file__).resolve().parents[1]
EXAMPLE = API.parents[1] / ".env.example"


def test_env_example_loads_cleanly_and_holds_no_secret(monkeypatch) -> None:
    loaded: dict[str, str] = {}
    monkeypatch.setattr("os.environ", loaded)
    load_env_file(EXAMPLE)
    assert loaded["LLM_PROVIDER"] == "groq" and loaded["LLM_MODEL"] == "qwen/qwen3.8-27b"
    assert loaded["LLM_API_KEY"] == ""
    for name, value in loaded.items():
        assert "#" not in value, f"{name} has an inline comment that would become part of the value"


def status_of(path: str, disabled: str) -> str:
    code = ("from fastapi.testclient import TestClient\nfrom app.main import app\n"
            f"print(TestClient(app).get('{path}').status_code)")
    env = {"PATH": "/usr/bin:/bin", "TWOANSWERS_DISABLE_API_DOCS": disabled, "PYTHONPATH": str(API)}
    env.update({k: v for k, v in __import__("os").environ.items() if k in ("HOME", "PYTHONUSERBASE", "VIRTUAL_ENV")})
    return subprocess.run([sys.executable, "-c", code], cwd=API, env=env, capture_output=True, text=True, check=True).stdout.strip()


def test_api_docs_are_on_by_default_and_can_be_switched_off() -> None:
    assert status_of("/openapi.json", "") == "200"
    assert [status_of(path, "true") for path in ("/openapi.json", "/docs", "/health")] == ["404", "404", "200"]


def test_the_web_proxy_allows_as_large_a_body_as_the_api() -> None:
    config = (API.parent / "web" / "next.config.mjs").read_text()
    megabytes = DEFAULT_MAX_BODY_BYTES // (1024 * 1024)
    assert f'middlewareClientMaxBodySize: "{megabytes}mb"' in config
