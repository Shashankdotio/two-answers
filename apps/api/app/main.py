from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.evaluation_engine import evaluate
from app.evaluation_models import EvaluationRequest, EvaluationResponse
from app.protection import EvaluationGuardMiddleware, ProtectionConfig
from app.join_fanout import JoinFanoutResult, run_join_fanout_case

app = FastAPI(title="TwoAnswers API", version="0.1.0")
app.add_middleware(EvaluationGuardMiddleware, config=ProtectionConfig.from_env())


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
