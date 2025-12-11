import sys
from pathlib import Path


def _ensure_test_paths():
    # Ensure project root and backend/ are on sys.path so imports like
    # `import backend.orchestrator` and `import intent_normalizer` resolve
    # correctly when pytest runs from the repository root.
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parents[1]
    project_root = backend_dir.parent

    # Insert project root first so package imports work
    sys.path.insert(0, str(project_root))
    # Also insert backend dir so absolute imports that expect modules at
    # top-level (e.g. `import intent_normalizer`) resolve to backend/*.py
    sys.path.insert(0, str(backend_dir))


_ensure_test_paths()


def pytest_addoption(parser):
    parser.addoption(
        "--run-llm-tests",
        action="store_true",
        default=False,
        help="Enable LLM-backed integration tests (disabled by default).",
    )
    parser.addoption(
        "--llm-model",
        action="store",
        default=None,
        help=("Optional LLM model name to pass to Orchestrator; if omitted, "
              "Orchestrator's default model is used."),
    )
    parser.addoption(
        "--run-real-pipeline",
        action="store_true",
        default=False,
        help="Enable running the full Orchestrator pipeline (real components) in tests.",
    )
