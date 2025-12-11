from pathlib import Path
import time

import pytest

from backend.orchestrator import Orchestrator


def _parse_ftq_entries() -> list[str]:
    base = Path(__file__).resolve().parents[1]  # usually .../backend
    # Try common locations where test.txt might live (backend/, backend/tests/, backend/test/)
    candidates = [
        base / "test.txt",
        base / "tests" / "test.txt",
        base / "test" / "test.txt",
    ]

    path = None
    for p in candidates:
        if p.exists():
            path = p
            break
    if path is None:
        tried = ", ".join(str(p) for p in candidates)
        raise FileNotFoundError(f"Could not find test.txt; tried: {tried}")

    text = path.read_text(encoding="utf-8")
    import re

    pattern = re.compile(r"^FTQ-(\d{2}):\s*\"(.*)\"", re.MULTILINE)
    return [m[1] for m in pattern.findall(text)]


def test_orchestrator_with_real_llm_runs_first_queries(request):
    """
    Integration test that calls real LLM-backed components in Orchestrator.

    Usage:
      pytest backend/tests/test_orchestrator_llm_integration.py --run-llm-tests [--llm-model MODEL]

    This test will be skipped unless `--run-llm-tests` is passed on the pytest
    command line. If `--llm-model` is provided, its value will be passed to
    `Orchestrator(model_name=...)`; otherwise Orchestrator's default is used.
    """
    print("Checking if --run-llm-tests was provided...")
    if not request.config.getoption("--run-llm-tests"):
        pytest.skip("Enable with --run-llm-tests to run LLM integration tests")

    # Run fully-functional integration test: call the real pipeline without mocks.
    # This will exercise IntentNormalizer, AccountSelector, SQLPlanner, etc.
    # The test is only executed if --run-llm-tests is provided.
    print("Running Orchestrator LLM integration test...")
    queries = _parse_ftq_entries()
    assert queries, "No queries found to run integration test against"

    model = request.config.getoption("--llm-model")
    if model:
        orch = Orchestrator(model_name=model, duckdb_path=None, save_debug_files=False)
    else:
        orch = Orchestrator(duckdb_path=None, save_debug_files=False)

    # Run ALL queries with a short wait between them to avoid hitting model rate limits.
    for idx, q in enumerate(queries, start=1):
        print(f"Running LLM integration test for FTQ-{idx:02d}")
        res = orch.run_pipeline(user_query=q)
        assert isinstance(res, dict)
        assert "status" in res
        # Accept success variants or no_data (no rows) as valid outcomes
        assert res.get("status") in ("success", "no_data", "rejected")
        if idx < len(queries):
            # wait to reduce risk of quota/rate-limit errors
            time.sleep(10)
