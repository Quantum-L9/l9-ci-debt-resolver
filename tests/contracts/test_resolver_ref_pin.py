"""RES-REF-ADVANCE-3 / CI-MESH: the feedback workflow's resolver floor.

`.github/workflows/resolver-feedback.yml` runs the resolver at the caller's
`inputs.resolver_revision` (CI-MESH: callers pin it through Core's workflow-ref
binding, which moves the `uses:` ref and that input together). The workflow refuses
a revision that does not descend from its `RESOLVER_FLOOR`, and that floor must
contain the merges of #95 (RES-SUBJECT-UNBOUND), #98 (RES-MECH-PSEUDONYM:
the drain-path privacy validation and mechanism pseudonyms), #99 (RES-MYPY-PIN),
#105 (R-RES-FEEDBACK-SOCKET) and #113 (CI-B05, Core receipt owner attribution).

CI checks out with `fetch --depth=1`, so there is no history to ask git. Ancestry comes
from a recorded fixture of GitHub REST `compare/<merge>...<ref>` results, captured with
its date (docs/specs/RES-REF-ADVANCE-2.md). A merge is an ancestor of the ref when the
comparison is `ahead` or `identical`, `behind_by` is 0, and the merge base is the merge
itself. Nothing is fetched at test time.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "resolver-feedback.yml"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "resolver_ref_ancestry.json"

REQUIRED_PULLS = ("95", "98", "99", "105", "113")
PREVIOUS_PIN = "f09920887e5ecd4200d6f91fb86c3846cf57d2db"
OLD_PIN = "858d42f50f9eee8810a5b4a639501ea27fd3c1da"


def _fixture() -> dict[str, Any]:
    value: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return value


def _resolver_ref() -> str:
    """The workflow's resolver floor: the oldest revision it accepts."""
    refs = re.findall(
        r'^\s*RESOLVER_FLOOR:\s*"([0-9a-f]{40})"\s*$',
        WORKFLOW.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    assert len(refs) == 1, f"expected exactly one RESOLVER_FLOOR in {WORKFLOW}: {refs}"
    return refs[0]


def _workflow() -> dict[Any, Any]:
    value: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return value


def _steps() -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = _workflow()["jobs"]["feedback"]["steps"]
    return steps


def _index(name: str) -> int:
    names = [step.get("name") for step in _steps()]
    assert names.count(name) == 1, f"expected one step {name!r}: {names}"
    return names.index(name)


def test_the_revision_is_a_required_caller_input() -> None:
    """`on` parses as True under YAML 1.1; the caller supplies the revision."""
    inputs = _workflow()[True]["workflow_call"]["inputs"]
    assert inputs["resolver_revision"]["required"] is True
    assert inputs["resolver_revision"]["type"] == "string"
    assert "default" not in inputs["resolver_revision"]


def test_no_hard_coded_resolver_ref_remains() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "RESOLVER_REF" not in text
    assert "env.RESOLVER_FLOOR" not in text, "the floor is never checked out"


def test_the_checkout_runs_the_callers_revision_after_it_is_validated() -> None:
    checkout = _steps()[_index("Check out resolver at the caller's revision")]
    assert checkout["with"]["ref"] == "${{ inputs.resolver_revision }}"
    assert checkout["with"]["repository"] == "Quantum-L9/l9-ci-debt-resolver"
    assert checkout["with"]["fetch-depth"] == 0, "ancestry needs history"
    require = _steps()[_index("Require the resolver revision")]
    assert "^[0-9a-f]{40}$" in require["run"]
    assert "exit 2" in require["run"]
    assert _index("Require the resolver revision") < _index(
        "Check out resolver at the caller's revision"
    )


def test_the_floor_is_enforced_against_the_checked_out_revision() -> None:
    floor = _steps()[_index("Require the resolver revision to contain the floor")]
    assert (
        'merge-base --is-ancestor "$RESOLVER_FLOOR" "$RESOLVER_REVISION"'
        in floor["run"]
    )
    assert "exit 2" in floor["run"]
    assert (
        _index("Check out resolver at the caller's revision")
        < _index("Require the resolver revision to contain the floor")
        < _index("Install resolver")
    )


def _is_ancestor(record: dict[str, Any], merge: str) -> bool:
    return (
        record["status"] in {"ahead", "identical"}
        and record["behind_by"] == 0
        and record["merge_base_commit"] == merge
    )


def _missing_merges(ref: str) -> list[str]:
    """The required pulls whose merge commit is not an ancestor of ``ref``."""
    fixture = _fixture()
    records = fixture["compare"].get(ref)
    assert records is not None, f"no recorded ancestry for {ref}; recapture the fixture"
    missing = []
    for number in REQUIRED_PULLS:
        merge = fixture["required_pulls"][number]["merge_commit_sha"]
        record = records[number]
        assert record["base"] == merge and record["head"] == ref, record
        if not _is_ancestor(record, merge):
            missing.append(number)
    return missing


def test_the_fixture_names_the_merge_commits_of_the_required_pulls() -> None:
    pulls = _fixture()["required_pulls"]
    assert set(pulls) == set(REQUIRED_PULLS)
    for number, record in pulls.items():
        assert re.fullmatch(r"[0-9a-f]{40}", record["merge_commit_sha"]), number


def test_resolver_ref_is_a_full_sha_with_recorded_ancestry() -> None:
    ref = _resolver_ref()
    assert ref in _fixture()["compare"], (
        f"RESOLVER_FLOOR {ref} has no recorded ancestry; recapture the fixture"
    )


def test_resolver_ref_contains_the_required_merges() -> None:
    ref = _resolver_ref()
    missing = _missing_merges(ref)
    assert missing == [], f"RESOLVER_FLOOR {ref} lacks the merges of #{missing}"


def test_known_bad_the_old_pin_lacks_98_and_99() -> None:
    missing = _missing_merges(OLD_PIN)
    assert "98" in missing and "99" in missing, missing


def test_known_bad_the_previous_pin_lacks_105_and_113() -> None:
    missing = _missing_merges(PREVIOUS_PIN)
    assert missing == ["105", "113"], missing


@pytest.mark.parametrize("number", REQUIRED_PULLS)
def test_a_record_that_disagrees_with_itself_is_not_an_ancestor(number: str) -> None:
    """The check reads every field, not only the status."""
    fixture = _fixture()
    merge = fixture["required_pulls"][number]["merge_commit_sha"]
    record = dict(fixture["compare"][_resolver_ref()][number])
    assert _is_ancestor(record, merge), "control: the recorded record is an ancestor"
    for tampered in (
        {**record, "behind_by": 1},
        {**record, "status": "diverged"},
        {**record, "merge_base_commit": "0" * 40},
    ):
        assert not _is_ancestor(tampered, merge), tampered
