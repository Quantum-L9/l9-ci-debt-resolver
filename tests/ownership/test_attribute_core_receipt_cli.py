"""`l9-debt-resolver attribute-core-receipt` over the genuine Core receipts (CI-B05).

The command is the entry point a consumer (Core's PR-path receipt listener, M130 seam 2)
calls. It must emit exactly the record ``attribute_core_receipt`` produces, validated
against the resolver's own schema, write nothing when the receipt supports no
attribution, and fail closed on a receipt the adapter cannot read.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver import cli
from l9_debt_resolver.contracts.schema import SchemaValidator
from l9_debt_resolver.ownership import CORE_REPOSITORY, attribute_core_receipt

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "core_analyze_receipt"
SCHEMA = ROOT / "schemas" / "resolver" / "owner-attribution.schema.json"
OMITTED = FIXTURES / "omitted.cursor-governance-49619495557-1.json"
UNSCOPED = FIXTURES / "unscoped.cursor-governance-49634596707-1.json"
EMPTY = FIXTURES / "empty.cursor-governance-49626344945-1.json"


def _run(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> int:
    monkeypatch.setattr(sys, "argv", ["l9-debt-resolver", *argv])
    return cli.main()


def test_attributed_receipt_emits_the_adapter_record(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(monkeypatch, ["attribute-core-receipt", str(OMITTED)]) == 0
    record: dict[str, Any] = json.loads(capsys.readouterr().out)
    expected = attribute_core_receipt(OMITTED.read_bytes())
    assert expected is not None
    assert record == expected.as_dict()
    assert record["owner"]["repository"] == CORE_REPOSITORY
    SchemaValidator(SCHEMA).validate(record)


def test_output_file_holds_the_same_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    target = tmp_path / "nested" / "attribution.json"
    assert (
        _run(
            monkeypatch,
            ["attribute-core-receipt", str(OMITTED), "--output", str(target)],
        )
        == 0
    )
    expected = attribute_core_receipt(OMITTED.read_bytes())
    assert expected is not None
    assert json.loads(target.read_text("utf-8")) == expected.as_dict()


@pytest.mark.parametrize(
    "receipt", [UNSCOPED, EMPTY], ids=["unscoped", "empty-selection"]
)
def test_unattributed_receipt_writes_nothing_and_says_so(
    receipt: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    target = tmp_path / "attribution.json"
    assert (
        _run(
            monkeypatch,
            ["attribute-core-receipt", str(receipt), "--output", str(target)],
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "no attribution" in captured.err
    assert not target.exists()


def test_unreadable_receipt_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Derived: a genuine receipt with its schema changed is refused, not skipped."""
    receipt = json.loads(OMITTED.read_bytes())
    receipt["schema"] = "l9.core-analyze-receipt/v3"
    path = tmp_path / "v3.json"
    path.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(SystemExit) as raised:
        _run(monkeypatch, ["attribute-core-receipt", str(path)])
    assert "unsupported receipt schema" in str(raised.value)
