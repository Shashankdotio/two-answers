import os

import pytest

# The real app is shared by the whole suite. Force a high per-IP rate limit so
# unrelated tests can never be throttled, even if the developer's environment
# sets a lower value. The protection tests build their own apps with explicit
# limits. Must be set before app.main is imported.
os.environ["TWOANSWERS_RATE_LIMIT_REQUESTS"] = "100000"


@pytest.fixture(autouse=True)
def _generous_query_timeout(monkeypatch):
    """Make evaluation tests independent of machine load.

    The production query timeout (2 s) covers process spawn, importing DuckDB
    and loading the data, so a busy machine can produce spurious QUERY_TIMEOUT
    errors in tests that are not about timeouts. Tests that exercise the
    timeout set their own tiny value after this fixture runs, so they are
    unaffected.
    """
    import app.evaluation_engine as evaluation_engine

    monkeypatch.setattr(evaluation_engine, "QUERY_TIMEOUT_SECONDS", 30)

# Same for the data-profile and AI planning routes' own limiters.
os.environ["TWOANSWERS_PROFILE_RATE_LIMIT_REQUESTS"] = "100000"
os.environ["TWOANSWERS_AI_RATE_LIMIT_REQUESTS"] = "100000"
