"""RES-REF-ADVANCE-3: the feedback workflow pins a resolver with #95, #98, #99, #105, #113.

`.github/workflows/resolver-feedback.yml` runs the resolver at `RESOLVER_REF`. That
commit must contain the merges of #95 (RES-SUBJECT-UNBOUND), #98 (RES-MECH-PSEUDONYM:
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
    refs = re.findall(
        r'^\s*RESOLVER_REF:\s*"([0-9a-f]{40})"\s*$',
        WORKFLOW.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    assert len(refs) == 1, f"expected exactly one RESOLVER_REF in {WORKFLOW}: {refs}"
    return refs[0]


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
        f"RESOLVER_REF {ref} has no recorded ancestry; recapture the fixture"
    )


def test_resolver_ref_contains_the_required_merges() -> None:
    ref = _resolver_ref()
    missing = _missing_merges(ref)
    assert missing == [], f"RESOLVER_REF {ref} lacks the merges of #{missing}"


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
