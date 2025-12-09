import re
from pathlib import Path

from backend import orchestrator as orch_mod


class FakeIntentNormalizer:
    def __init__(self, model_name: str = "test"):
        pass

    def normalize(self, user_query: str):
        return {
            "feasible": True,
            "query_normalized": user_query,
            "retrieval_embedding_text": user_query,
            "time": {},
            "regions": {},
            "constraints": {},
            "operations": [],
            "visualization_hint": {},
            "top_n": {},
        }


def fake_retrieve_accounts(intent, top_k=8):
    return [
        {
            "base_id": "mock-A",
            "distance": 0.0,
            "kategori": "pendapatan",
            "kode_unik": "MOCK01",
            "level": "provinsi",
            "versi": "v1",
            "jalur": "/mock/path",
        }
    ]


class FakeAccountSelector:
    def __init__(self, model_name: str = "test"):
        pass

    def select_accounts(self, intent, retrieval_results):
        return {
            "selection_strategy": "mock",
            "selected_accounts": [
                {
                    "base_id": "mock-A",
                    "kategori": "pendapatan",
                    "kode_unik": "MOCK01",
                    "level": "provinsi",
                    "role": "target",
                    "reason": "mocked",
                }
            ],
            "notes_for_sql_planner": "",
        }


class FakeSQLPlanner:
    def __init__(self, model_name: str = "test"):
        pass

    def create_query(self, selection_for_planner):
        return {
            "sql_queries": ["SELECT 1 AS one"],
            "notes_for_visualizer": "",
            "notes_for_evaluator": "",
        }


def fake_execute_with_llm_repair(con, queries, selection, planner_output):
    # No repair necessary for simple SELECT 1
    return {"llm_repair": None, "fixed_results": {}}


class FakeVegaSchemaPlanner:
    def __init__(self, model_name: str = "test"):
        pass

    def create_vega_schema(self, intent, sql_plan, execution_results):
        return {"spec": {}}


class FakeVegaSchemaExecutor:
    def execute(self, vega_schema):
        return {"validated": True}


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


def test_orchestrator_pipeline_runs_for_all_queries(monkeypatch):
    # Patch orchestrator dependencies with fakes
    monkeypatch.setattr(orch_mod, "IntentNormalizer", FakeIntentNormalizer)
    monkeypatch.setattr(orch_mod, "retrieve_accounts", fake_retrieve_accounts)
    monkeypatch.setattr(orch_mod, "AccountSelector", FakeAccountSelector)
    monkeypatch.setattr(orch_mod, "SQLPlanner", FakeSQLPlanner)
    monkeypatch.setattr(orch_mod, "execute_with_llm_repair", fake_execute_with_llm_repair)
    monkeypatch.setattr(orch_mod, "VegaSchemaPlanner", FakeVegaSchemaPlanner)
    monkeypatch.setattr(orch_mod, "VegaSchemaExecutor", FakeVegaSchemaExecutor)

    queries = _parse_ftq_entries()
    assert queries, "No queries parsed from backend/test.txt"

    # Use in-memory duckdb so tests don't rely on on-disk DB
    orch = orch_mod.Orchestrator(model_name="test", duckdb_path=":memory:", save_debug_files=False)

    for q in queries:
        res = orch.run_pipeline(user_query=q, skip_visualization=False)
        assert isinstance(res, dict)
        assert "status" in res
        # For our mocked components + SELECT 1, pipeline should succeed
        assert res["status"] == "success"
