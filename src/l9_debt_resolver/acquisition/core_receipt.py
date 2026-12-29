"""Reduce Core's Analyze receipt to the closed-vocabulary facts classification reads.

Adapter (RES-RECEIPT-CLASSIFY, ADR-RESOLVER-032): reads one
``l9.core-analyze-receipt/v4`` (Quantum-L9/l9-ci-core ``tools/analyze_receipt.py``
and ``.l9/core-analyze-receipt.schema.json``; Core owns the contract, this
module reads only the fields named below and never extends it). Every job of
Core's required check uploads one as the artifact
``l9-core-analyze-receipt-<run_id>-<run_attempt>-<matrix_id>``, member
``l9-core-analyze-receipt.json``.

What is read, and what is kept
------------------------------
* ``schema``, ``repository``, ``run_id``, ``run_attempt``: identity. A receipt
  for another schema, repository, run or attempt is refused whole.
* ``verdict.job_status``, ``verdict.failure_kind``,
  ``verdict.repository_verification``, ``verdict.omission_gate``: kept only as
  members of the closed sets below; any other value becomes ``unknown``.
* ``phases[].phase`` and ``phases[].status``: the phase name is kept only when
  it is one of Core's facade phases (``PHASES``), else ``other``.
* ``phases[].counts.failed`` and ``.errored`` (from the phase's pytest
  sessions): reduced to the boolean ``tests_failed``.
* ``phases[].counts.reason``: free text. Only whether it begins with Core's
  ceiling sentence is kept, as the boolean ``stopped_at_ceiling``.
* ``selected_suite.action``: only whether it is ``nightly`` (the event left the
  test phase to the nightly), as ``test_phase_deferred``.

Nothing else leaves the receipt: no reason text, no test identities, no
revision, no path. The receipt names no failed command, so none is carried.
The reduced block is recorded in ``evidence.artifact_provenance.core_receipt``,
an open object of ``l9.ci-run-evidence/v1``, so no contract changes.

A receipt that cannot be read, or whose identity does not match the acquired
run and attempt, yields ``None``: it contributes nothing and is never guessed.

Which job wrote it
------------------
Beside the receipt, Core writes ``l9-core-analyze-receipt-job.json``
(``l9.core-analyze-receipt-job/v1``): the run's repository, run and attempt,
the ``check_run_id`` of the job, which is the job's REST id, and the receipt's
sha256. ``bind_core_receipts`` binds each receipt to the failed job it names.
A receipt written before Core named the job has no such member; it is bound
only when the run leaves no choice: one failed job and one receipt.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

RECEIPT_SCHEMA = "l9.core-analyze-receipt/v4"
RECEIPT_MEMBER = "l9-core-analyze-receipt.json"
JOB_SCHEMA = "l9.core-analyze-receipt-job/v1"
JOB_MEMBER = "l9-core-analyze-receipt-job.json"
PROVENANCE_KEY = "core_receipt"
FACTS_VERSION = 1

#: Core's facade phases (l9-ci-core ``run-repository-verification/run.py``:
#: ``setup validate check`` and the test phase, ``test`` or ``test-fast``).
PHASES = frozenset({"setup", "validate", "check", "test", "test-fast"})
TEST_PHASES = frozenset({"test", "test-fast"})
OTHER_PHASE = "other"
PHASE_STATUSES = frozenset({"pass", "fail", "not_run", "unknown"})
JOB_STATUSES = frozenset({"success", "failure", "cancelled"})
FAILURE_KINDS = frozenset({"none", "contract", "command", "infrastructure"})
VERIFICATION_STATUSES = frozenset({"pass", "fail", "not_applicable"})
OMISSION_GATES = frozenset({"fails", "reported"})
UNKNOWN = "unknown"

#: How Core begins the counts reason of a phase it stopped at its ceiling
#: (``tools/analyze_receipt.py`` ``STOPPED_AT_CEILING``).
_STOPPED_AT_CEILING = "the phase ran and was stopped at its ceiling"
_DEFERRED_ACTION = "nightly"

#: Bounds on what is read. A receipt is a few kilobytes and plans a handful of
#: phases; anything far beyond that is not a receipt this adapter reads.
MAX_RECEIPT_BYTES = 4 * 1024 * 1024
MAX_PHASES = 32


@dataclass(frozen=True)
class CoreReceipt:
    """One downloaded receipt artifact: the receipt and, when Core wrote one,
    the document naming the job that wrote it. Both are raw bytes, unread."""

    receipt: bytes
    job: bytes | None = None


def artifact_prefix(*, run_id: str, run_attempt: int) -> str:
    """The name every receipt artifact of one run attempt begins with."""
    return f"l9-core-analyze-receipt-{run_id}-{run_attempt}-"


def receipt_from_archive(archive: bytes) -> CoreReceipt | None:
    """The receipt of a downloaded artifact, or ``None``.

    An archive with a job document this cannot read, or more than one, gives
    an empty one: the receipt names a job, but not one anything can bind to.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            members = _members(bundle, RECEIPT_MEMBER)
            if len(members) != 1 or members[0].file_size > MAX_RECEIPT_BYTES:
                return None
            receipt = bundle.read(members[0])
            jobs = _members(bundle, JOB_MEMBER)
            if not jobs:
                return CoreReceipt(receipt)
            if len(jobs) != 1 or jobs[0].file_size > MAX_RECEIPT_BYTES:
                return CoreReceipt(receipt, b"")
            return CoreReceipt(receipt, bundle.read(jobs[0]))
    except (zipfile.BadZipFile, OSError, RuntimeError, ValueError):
        return None


def _members(bundle: zipfile.ZipFile, name: str) -> list[zipfile.ZipInfo]:
    return [
        info
        for info in bundle.infolist()
        if info.filename.rsplit("/", 1)[-1] == name and not info.is_dir()
    ]


def bind_core_receipts(
    receipts: Sequence[CoreReceipt],
    *,
    repository: str,
    run_id: str,
    run_attempt: int,
    failed_job_ids: Iterable[str],
) -> dict[str, dict[str, Any]]:
    """The reduced facts of each receipt, by the failed job that wrote it.

    A receipt with a job document is bound to exactly the job it names. One
    that names no job, another run, or a job that is not among the failed ones
    contributes nothing, and neither do two receipts that name the same job.
    A receipt without the document is bound only when it is the one receipt of
    a run with one failed job. A receipt that does not record its own job as
    failed is never bound.
    """
    failed = set(failed_job_ids)
    bound: dict[str, dict[str, Any] | None] = {}
    for item in receipts:
        if item.job is None:
            if len(receipts) != 1 or len(failed) != 1:
                continue
            (job_id,) = failed
            receipt_repository: str | None = repository
        else:
            named = _named_job(
                item, repository=repository, run_id=run_id, run_attempt=run_attempt
            )
            if named is None or named not in failed:
                continue
            job_id = named
            # The document names the run. The receipt names the repository the
            # job tested, which on a nightly or canary leg is another one.
            receipt_repository = None
        if job_id in bound:
            bound[job_id] = None
            continue
        facts = reduce_core_receipt(
            item.receipt,
            repository=receipt_repository,
            run_id=run_id,
            run_attempt=run_attempt,
        )
        bound[job_id] = (
            facts if facts is not None and facts["job_status"] == "failure" else None
        )
    return {job_id: facts for job_id, facts in bound.items() if facts is not None}


def _named_job(
    item: CoreReceipt, *, repository: str, run_id: str, run_attempt: int
) -> str | None:
    """The REST id of the job the document names, or ``None``."""
    try:
        document = json.loads(item.job or b"")
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(document, Mapping) or document.get("schema") != JOB_SCHEMA:
        return None
    job_id = document.get("check_run_id")
    if (
        document.get("run_repository") != repository
        or not _is_integer(document.get("run_id"))
        or str(document["run_id"]) != run_id
        or not _is_integer(document.get("run_attempt"))
        or document["run_attempt"] != run_attempt
        or document.get("receipt_sha256") != hashlib.sha256(item.receipt).hexdigest()
        or not _is_integer(job_id)
    ):
        return None
    return str(job_id)


def reduce_core_receipt(
    receipt_bytes: bytes,
    *,
    repository: str | None,
    run_id: str,
    run_attempt: int,
) -> dict[str, Any] | None:
    """The closed-vocabulary facts of one receipt, or ``None``.

    ``None`` for anything that is not a v4 receipt of exactly this repository,
    run and attempt, or whose ``verdict`` or ``phases`` cannot be read.
    ``repository`` is ``None`` only when the receipt's job document already
    names the run's repository (``bind_core_receipts``).
    """
    if len(receipt_bytes) > MAX_RECEIPT_BYTES:
        return None
    try:
        receipt = json.loads(receipt_bytes)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(receipt, Mapping):
        return None
    if receipt.get("schema") != RECEIPT_SCHEMA:
        return None
    if repository is not None and receipt.get("repository") != repository:
        return None
    if not _is_integer(receipt.get("run_id")) or str(receipt["run_id"]) != run_id:
        return None
    if (
        not _is_integer(receipt.get("run_attempt"))
        or receipt["run_attempt"] != run_attempt
    ):
        return None
    verdict = receipt.get("verdict")
    phases = receipt.get("phases")
    suite = receipt.get("selected_suite")
    if (
        not isinstance(verdict, Mapping)
        or not isinstance(phases, list)
        or not isinstance(suite, Mapping)
        or len(phases) > MAX_PHASES
    ):
        return None
    reduced_phases: list[dict[str, Any]] = []
    for entry in phases:
        reduced = _reduce_phase(entry)
        if reduced is None:
            return None
        reduced_phases.append(reduced)
    gate = verdict.get("omission_gate")
    return {
        "facts_version": FACTS_VERSION,
        "schema": RECEIPT_SCHEMA,
        "sha256": hashlib.sha256(receipt_bytes).hexdigest(),
        "job_status": _member(verdict.get("job_status"), JOB_STATUSES),
        "failure_kind": _member(verdict.get("failure_kind"), FAILURE_KINDS),
        "repository_verification": _member(
            verdict.get("repository_verification"), VERIFICATION_STATUSES
        ),
        "omission_gate": gate if gate in OMISSION_GATES else None,
        "test_phase_deferred": suite.get("action") == _DEFERRED_ACTION,
        "phases": reduced_phases,
    }


def parse_core_receipt_facts(value: object) -> dict[str, Any] | None:
    """A recorded facts block, accepted only in exactly the reduced shape.

    The classifier reads the block from an evidence bundle on disk. A block
    with an unknown key, an out-of-vocabulary value or another shape is not
    what ``reduce_core_receipt`` writes, so it is ignored whole.
    """
    if not isinstance(value, Mapping):
        return None
    if set(value) != _FACT_KEYS:
        return None
    phases = value["phases"]
    if (
        value["facts_version"] != FACTS_VERSION
        or value["schema"] != RECEIPT_SCHEMA
        or not _is_sha256(value["sha256"])
        or value["job_status"] not in JOB_STATUSES | {UNKNOWN}
        or value["failure_kind"] not in FAILURE_KINDS | {UNKNOWN}
        or value["repository_verification"] not in VERIFICATION_STATUSES | {UNKNOWN}
        or not (
            value["omission_gate"] is None or value["omission_gate"] in OMISSION_GATES
        )
        or not isinstance(value["test_phase_deferred"], bool)
        or not isinstance(phases, list)
        or len(phases) > MAX_PHASES
    ):
        return None
    for phase in phases:
        if (
            not isinstance(phase, Mapping)
            or set(phase) != _PHASE_KEYS
            or phase["phase"] not in PHASES | {OTHER_PHASE}
            or phase["status"] not in PHASE_STATUSES
            or not isinstance(phase["tests_failed"], bool)
            or not isinstance(phase["stopped_at_ceiling"], bool)
        ):
            return None
    return {
        **{key: value[key] for key in _FACT_KEYS if key != "phases"},
        "phases": [dict(phase) for phase in phases],
    }


_FACT_KEYS = frozenset(
    {
        "facts_version",
        "schema",
        "sha256",
        "job_status",
        "failure_kind",
        "repository_verification",
        "omission_gate",
        "test_phase_deferred",
        "phases",
    }
)
_PHASE_KEYS = frozenset({"phase", "status", "tests_failed", "stopped_at_ceiling"})


def _reduce_phase(entry: object) -> dict[str, Any] | None:
    if not isinstance(entry, Mapping):
        return None
    name = entry.get("phase")
    status = entry.get("status")
    if not isinstance(name, str) or status not in PHASE_STATUSES:
        return None
    counts = entry.get("counts")
    counts = counts if isinstance(counts, Mapping) else {}
    failures = 0
    for key in ("failed", "errored"):
        value = counts.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            failures += value
    reason = counts.get("reason")
    return {
        "phase": name if name in PHASES else OTHER_PHASE,
        "status": status,
        "tests_failed": failures > 0,
        "stopped_at_ceiling": isinstance(reason, str)
        and reason.startswith(_STOPPED_AT_CEILING),
    }


def _member(value: object, allowed: frozenset[str]) -> str:
    return value if isinstance(value, str) and value in allowed else UNKNOWN


def _is_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )
