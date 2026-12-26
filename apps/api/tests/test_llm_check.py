"""The provider check command, against a throw-away local OpenAI-compatible server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import llm_check
from app.demo_example import CANNED_PLAN

KEY = "check-test-key-123"


def make_server(models=("good-model",), key=KEY, ping_ok=True):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("authorization") != f"Bearer {key}":
                return self._send(401, {"error": {"message": "bad key"}})
            self._send(200, {"data": [{"id": m} for m in models]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if self.headers.get("authorization") != f"Bearer {key}":
                return self._send(401, {"error": {"message": "bad key"}})
            if body["response_format"]["json_schema"]["name"] == "ping":
                content = '{"ok": true, "word": "pong"}' if ping_ok else "I refuse to use JSON"
            else:
                content = CANNED_PLAN.model_dump_json()
            self._send(200, {"model": body["model"], "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                             "choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def configure(monkeypatch):
    servers = []

    def setup(model="good-model", key=KEY, **server_kwargs):
        server = make_server(**server_kwargs)
        servers.append(server)
        for name, value in {
            "LLM_PROVIDER": "openai_compatible", "LLM_MODEL": model, "LLM_API_KEY": key,
            "LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1", "LLM_STRUCTURED_MODE": "json_schema_strict",
        }.items():
            monkeypatch.setenv(name, value)

    yield setup
    for server in servers:
        server.shutdown()


def test_all_checks_pass_including_the_full_plan(configure, capsys) -> None:
    configure()
    assert llm_check.run(full=True) == 0
    out = capsys.readouterr().out
    assert "ALL CHECKS PASSED" in out and "READY_FOR_REVIEW" in out
    assert "api key         : set" in out and KEY not in out


def test_unlisted_model_is_reported(configure, capsys) -> None:
    configure(model="retired-model")
    assert llm_check.run(full=False) == 1
    out = capsys.readouterr().out
    assert "NOT listed" in out and "retired-model" in out


def test_rejected_key_stops_early_and_never_prints_it(configure, capsys, monkeypatch) -> None:
    configure()
    monkeypatch.setenv("LLM_API_KEY", "wrong-key-999")
    assert llm_check.run(full=False) == 1
    out = capsys.readouterr().out
    assert "auth" in out and "wrong-key-999" not in out and KEY not in out


def test_non_json_reply_suggests_another_structured_mode(configure, capsys) -> None:
    configure(ping_ok=False)
    assert llm_check.run(full=False) == 1
    assert "LLM_STRUCTURED_MODE" in capsys.readouterr().out


def test_missing_configuration_is_reported(monkeypatch, capsys) -> None:
    for name in ("LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert llm_check.run(full=False) == 1
    out = capsys.readouterr().out
    assert "NOT SET" in out and "LLM_PROVIDER is empty" in out


def test_env_file_loader_does_not_override_existing_variables(tmp_path, monkeypatch) -> None:
    import os

    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nLLM_MODEL='from-file'\nLLM_PROVIDER=\"groq\"\nBAD LINE\nLLM_TIMEOUT_SECONDS=7\n")
    monkeypatch.setenv("LLM_MODEL", "from-env")
    for name in ("LLM_PROVIDER", "LLM_TIMEOUT_SECONDS"):
        os.environ.pop(name, None)
    try:
        llm_check.load_env_file(env_file)
        assert (os.environ["LLM_MODEL"], os.environ["LLM_PROVIDER"], os.environ["LLM_TIMEOUT_SECONDS"]) == ("from-env", "groq", "7")
        llm_check.load_env_file(tmp_path / "missing.env")      # a missing file is fine
    finally:  # the loader writes os.environ directly, so clean up by hand
        for name in ("LLM_PROVIDER", "LLM_TIMEOUT_SECONDS"):
            os.environ.pop(name, None)
