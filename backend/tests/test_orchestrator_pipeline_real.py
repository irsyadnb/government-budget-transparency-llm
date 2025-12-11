from pathlib import Path
import time
import re

import pytest

from backend.orchestrator import Orchestrator


def _parse_ftq_entries() -> list[str]:
    base = Path(__file__).resolve().parents[1]  # usually .../backend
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
    pattern = re.compile(r"^FTQ-(\d{2}):\s*\"(.*)\"", re.MULTILINE)
    return [m[1] for m in pattern.findall(text)]


def test_orchestrator_pipeline_real(request):
    """End-to-end pipeline run using real components (LLM, DB).

    This test is skipped by default and only runs when `--run-real-pipeline` is
    provided to pytest to avoid accidental long / costly runs.
    """
    if not request.config.getoption("--run-real-pipeline"):
        pytest.skip("Enable with --run-real-pipeline to run full pipeline tests")

    queries = _parse_ftq_entries()
    assert queries, "No queries found to run integration test against"

    model = request.config.getoption("--llm-model")
    if model:
        orch = Orchestrator(model_name=model, duckdb_path=None, save_debug_files=False)
    else:
        orch = Orchestrator(model_name="gemini-2.5-flash-lite", save_debug_files=False)

    for idx, q in enumerate(queries, start=1):
        print(f"Running real pipeline test for FTQ-{idx:02d}")
        res = orch.run_pipeline(user_query=q)
        assert isinstance(res, dict)
        assert "status" in res
        assert res.get("status") in ("success", "no_data", "rejected")
        if idx < len(queries):
            print("Sleeping for 2 minutes to avoid rate limits...")
            time.sleep(120)
