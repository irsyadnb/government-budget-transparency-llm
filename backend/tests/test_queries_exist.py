import re
from pathlib import Path


def test_ftq_labels_sequential():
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
    matches = pattern.findall(text)

    assert matches, "No FTQ entries found in backend/test.txt"

    labels = [int(m[0]) for m in matches]
    # check starts at 1 and strictly increasing by 1
    assert labels[0] == 1, "First FTQ should be FTQ-01"
    for i, lbl in enumerate(labels, start=1):
        assert lbl == i, f"Expected FTQ-{i:02d}, found FTQ-{lbl:02d}"
