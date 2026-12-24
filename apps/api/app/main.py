from fastapi import FastAPI

from app.join_fanout import JoinFanoutResult, run_join_fanout_case

app = FastAPI(title="TwoAnswers API", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "twoanswers-api"}


@app.get("/examples/join-fanout/run", response_model=JoinFanoutResult)
def run_join_fanout() -> JoinFanoutResult:
    return run_join_fanout_case()
