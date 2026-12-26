"""Scripted provider for tests and key-free local development."""

from app.llm.base import LlmError, LlmRequest, LlmResponse, Usage


class MockProvider:
    """Returns scripted outputs in order. An item may be a JSON string, an
    LlmError to raise, or a callable taking the request and returning either."""

    name = "mock"
    structured_mode = "json_schema_strict"

    def __init__(self, script: list | None = None, model: str = "mock-model") -> None:
        self.model = model
        self.script = list(script or [])
        self.requests: list[LlmRequest] = []

    def generate(self, request: LlmRequest) -> LlmResponse:
        self.requests.append(request)
        if not self.script:
            raise LlmError("provider_error", "The mock provider has no scripted response left.")
        item = self.script.pop(0)
        if callable(item):
            item = item(request)
        if isinstance(item, LlmError):
            raise item
        return LlmResponse(text=item, model=self.model, usage=Usage(100, 50), finish_reason="stop")

    def list_models(self) -> list[str] | None:
        return [self.model]
