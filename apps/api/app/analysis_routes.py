"""HTTP surface of the AI workflow. Provider details stay in app.llm."""

import logging
from dataclasses import dataclass

from fastapi import APIRouter, Depends

from app.ai_budget import DailyBudget
from app.ai_models import AiStatus, ExampleResponse, ExecuteRequest, PlanRequest, PlanResponse, VerificationResponse
from app.analysis_engine import execute_plan
from app.demo_example import build_example
from app.evaluation_models import EvaluationError
from app.llm import LlmConfig, LlmError, LlmProvider, create_provider
from app.plan_workflow import generate_plan, unavailable_for
from app.profiling import profile_tables

logger = logging.getLogger(__name__)

PLAN_PATH = "/api/v1/analysis/plan"
EXECUTE_PATH = "/api/v1/analysis/execute"

router = APIRouter(prefix="/api/v1/analysis")


@dataclass
class AiRuntime:
    provider: LlmProvider | None
    error: LlmError | None
    max_output_tokens: int = 1200


_cache: dict = {"config": None, "runtime": None}
_budget = DailyBudget.from_env()


def get_runtime() -> AiRuntime:
    """Builds (and caches, per configuration) the configured provider."""
    config = LlmConfig.from_env()
    if _cache["config"] == config and _cache["runtime"] is not None:
        return _cache["runtime"]
    try:
        runtime = AiRuntime(create_provider(config), None, config.max_output_tokens)
    except LlmError as exc:
        runtime = AiRuntime(None, exc, config.max_output_tokens)
    _cache["config"], _cache["runtime"] = config, runtime
    return runtime


def get_budget() -> DailyBudget:
    return _budget


@router.get("/status", response_model=AiStatus)
def status(runtime: AiRuntime = Depends(get_runtime)) -> AiStatus:
    if runtime.provider is None:
        return AiStatus(ai_enabled=False, message="AI planning is not configured on this server.")
    return AiStatus(ai_enabled=True, provider=runtime.provider.name, model=runtime.provider.model)


@router.get("/example", response_model=ExampleResponse)
def example() -> ExampleResponse:
    return build_example()


@router.post("/plan", response_model=PlanResponse)
def plan(
    request: PlanRequest,
    runtime: AiRuntime = Depends(get_runtime),
    budget: DailyBudget = Depends(get_budget),
) -> PlanResponse:
    if runtime.provider is None:
        kind = runtime.error.kind if runtime.error else "not_configured"
        return unavailable_for(kind, 0, None)  # type: ignore[arg-type]
    profiled = profile_tables(request)
    if profiled.profile is None:
        error = profiled.error or EvaluationError(code="EXECUTION_ERROR", message="Profiling failed.", field=None)
        return PlanResponse(status="ERROR", message=error.message, error=error)
    return generate_plan(
        request, profiled.profile, runtime.provider, budget, max_output_tokens=runtime.max_output_tokens,
        local_values=profiled.local_values,
    )


@router.post("/execute", response_model=VerificationResponse)
def execute(request: ExecuteRequest) -> VerificationResponse:
    return execute_plan(request)
