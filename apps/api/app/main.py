import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse

from app.evaluation_engine import evaluate
from app.evaluation_models import EvaluationRequest, EvaluationResponse
from app.analysis_routes import router as analysis_router
from app.data_routes import router as data_router
from app.security_headers import SECURITY_HEADERS, SecurityHeadersMiddleware
from app.protection import (
    EVALUATIONS_PATH,
    EXECUTE_PATH,
    PLAN_PATH,
    PROFILE_PATH,
    EvaluationGuardMiddleware,
    ProtectionConfig,
)
from app.join_fanout import JoinFanoutResult, run_join_fanout_case

# Public deployments can switch the interactive docs and schema off.
_hide_docs = os.environ.get("TWOANSWERS_DISABLE_API_DOCS", "").strip().lower() in ("1", "true", "yes")
app = FastAPI(
    title="TwoAnswers API",
    version="0.1.0",
    **({"docs_url": None, "redoc_url": None, "openapi_url": None} if _hide_docs else {}),
)
# Evaluation-style routes share one limiter; the LLM-backed plan route has its own, tighter one.
app.add_middleware(
    EvaluationGuardMiddleware,
    config=ProtectionConfig.from_env(),
    paths=(EVALUATIONS_PATH, EXECUTE_PATH),
)
app.add_middleware(EvaluationGuardMiddleware, config=ProtectionConfig.from_env_ai(), paths=(PLAN_PATH,))
app.add_middleware(EvaluationGuardMiddleware, config=ProtectionConfig.from_env_profile(), paths=(PROFILE_PATH,))
# Added last so it is outermost and also covers the guards' rejections.
app.add_middleware(SecurityHeadersMiddleware)
app.include_router(analysis_router)
app.include_router(data_router)


@app.exception_handler(RequestValidationError)
async def request_validation_error(
    _request: Request, _exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "status": "ERROR",
            "title": "Evaluation request is invalid",
            "summary": "The request body did not match the evaluation schema.",
            "detail": "Correct the request fields and try again.",
            "assertions": [],
            "counterexamples": {
                "columns": [],
                "rows": [],
                "truncated": False,
                "total_affected": 0,
            },
            "error": {
                "code": "INVALID_REQUEST",
                "message": "The request body is invalid.",
                "field": "request",
            },
        },
    )


# An unhandled error is answered outside all middleware, so it needs the headers
# set here. The body and status are the framework's defaults.
@app.exception_handler(Exception)
async def unhandled_error(_request: Request, _exc: Exception) -> PlainTextResponse:
    return PlainTextResponse(
        "Internal Server Error", status_code=500, headers=dict(SECURITY_HEADERS)
    )


# async so it runs on the event loop and never waits for the threadpool that
# evaluations occupy.
@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "twoanswers-api"}


@app.get("/examples/join-fanout/run", response_model=JoinFanoutResult)
def run_join_fanout() -> JoinFanoutResult:
    return run_join_fanout_case()


@app.post("/api/v1/evaluations", response_model=EvaluationResponse)
def create_evaluation(request: EvaluationRequest) -> EvaluationResponse:
    return evaluate(request)
