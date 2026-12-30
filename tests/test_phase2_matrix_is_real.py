"""The acceptance matrix must point at tests that exist.

The matrix is the one table a reader is meant to trust, so it cannot be allowed
to drift into a list of test names that were renamed or never written. This file
reads the document, resolves every test it names, and checks that each id in each
set appears exactly once.
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "docs" / "phase2-acceptance-matrix.md"

REFERENCE = re.compile(r"`(tests/[A-Za-z0-9_/]+\.py)::([A-Za-z0-9_]+)`")
ROW = re.compile(r"^\| (S[0-9]+|SC[0-9]+|N[0-9]+) \|", re.MULTILINE)


def _document() -> str:
    assert MATRIX.exists(), f"the acceptance matrix is missing: {MATRIX}"
    return MATRIX.read_text(encoding="utf-8")


def _resolve(reference: str) -> None:
    module_path, _, name = reference.partition("::")
    dotted = module_path[: -len(".py")].replace("/", ".")
    module = importlib.import_module(dotted)
    assert hasattr(module, name), f"{reference} is named in the matrix but does not exist"


def test_every_test_named_in_the_matrix_exists():
    references = sorted({match.group(0)[1:-1] for match in REFERENCE.finditer(_document())})
    assert references, "the matrix names no tests at all"
    for reference in references:
        _resolve(reference)


def test_each_set_is_complete_and_named_once():
    rows = [match.group(1) for match in ROW.finditer(_document())]
    scenarios = [row for row in rows if row.startswith("S") and not row.startswith("SC")]
    criteria = [row for row in rows if row.startswith("SC")]
    negatives = [row for row in rows if row.startswith("N")]
    assert scenarios == [f"S{n}" for n in range(1, 21)], scenarios
    assert criteria == [f"SC{n}" for n in range(1, 16)], criteria
    assert negatives == [f"N{n}" for n in range(1, 23)], negatives


def test_every_row_names_a_test_and_an_evidence_class():
    for line in _document().splitlines():
        if not ROW.match(line):
            continue
        identifier = line.split("|")[1].strip()
        assert REFERENCE.search(line), f"{identifier} names no test"
        assert re.search(r"\| (PASS|FAIL|SKIPPED|NOT RUN)", line), f"{identifier} has no outcome"
        assert re.search(r"E1|E2|E3", line), f"{identifier} has no evidence class"
