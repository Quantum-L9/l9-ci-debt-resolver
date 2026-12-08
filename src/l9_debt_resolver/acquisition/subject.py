"""Which repository and commit a failed job actually analysed.

The gap this closes (D-A, RES-ACQ-WITNESS)
------------------------------------------
A failed run has a *host*: the repository whose workflow ran and the commit
GitHub reports as the run's `head_sha`. For most runs the host is also what was
analysed. A central run is different. Core's "Nightly findings sink" runs in
`Quantum-L9/l9-ci-core` at Core's own commit, and each matrix job scans another
repository at that repository's commit. Real witness: run 47301120016, job
144932703045, host Core `e59d14cb`, scanned subject Cognitive.Engine.Graphs
`7e7911e7`.

Acquisition used to record only the host, and correlation opened the SDK
knowledge at the host commit. So the finding bundle that this very run produced
(snapshot revision `7e7911e7`) could never be correlated with it, and it failed
with a bare `SnapshotMismatchError`.

Where the subject comes from
----------------------------
It comes from evidence the run carries, never from a caller flag alone:

* The failed job's own log. The SDK prints the invocation that produced the
  finding bundle: `Executing SDK command: … --snapshot-id <id> … --repository
  <owner/name> --revision <sha>`. That line names the repository and commit the
  bundle describes. It is read from the redacted log, the same evidence the
  classifier reads.
* The finding bundle itself. `l9.finding-bundle/v1` carries
  `snapshot.revision` and `snapshot.snapshot_id` (l9-ci-sdk
  `l9_ci/schemas/v1/finding-bundle.schema.json` at
  `7de738e9d33193f2ca72bbd6f8de4d1b92f5011c`). It carries no repository
  identity: `snapshot.repository_root` is a local path. The knowledge document
  built from it therefore names its repository from `build-sdk-knowledge
  --repository`, which is a caller flag. That name is accepted for a subject
  only when the log names the same repository.

Two identities stay distinct (operator decision FW-D7):

* *Execution provenance*: the run's repository, run id, attempt, job id,
  workflow path and workflow revision. These come from REST, and the
  evidence bundle's `repository` and `revision` keep them.
* *Evaluated subject*: what was scanned. It is an explicit binding that
  acquisition records in `evidence.artifact_provenance.subject`, with each
  field's source.

Correlation binds the knowledge to the subject only through that explicit
record, and only when the knowledge, the record and the log all agree. The SDK
snapshot must equal the evaluated subject; any mismatch still raises
`SnapshotMismatchError`. Knowledge for another repository with no explicit
subject binding is refused with `subject_evidence_missing`. It is never bound
to the host commit by default.

Why the log and not a structured field: Core's Analyze receipt
(`l9.core-analyze-receipt/v3`, l9-ci-core `2ec62578`) is uploaded by org-ci's
Analyze job only; `nightly-sink.yml` uploads none, and run 47301120016 has no
`l9-core-analyze-receipt-*` artifact. Its `repository` is the GitHub context,
i.e. the host, so it cannot name a central job's subject either. The SDK
finding bundle carries `snapshot.revision` and `snapshot.snapshot_id` but no
repository.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from l9_debt_resolver.sdk.errors import SnapshotMismatchError

#: The run's SDK invocation as the SDK prints it. Only this line counts: a
#: workflow script that merely mentions `--repository "${REPOSITORY}"` is not a
#: declaration of what was analysed.
_INVOCATION = re.compile(r"Executing SDK command:(?P<arguments>[^\n]*)")
_ARGUMENT = re.compile(r"--(?P<name>repository|revision|snapshot-id)[ =](?P<value>\S+)")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_REVISION = re.compile(r"[0-9a-f]{40}")

SUBJECT_SOURCE = "sdk_invocation_log"
_LOG_SOURCE = "log:'Executing SDK command:' {}"

#: Named refusal reasons. They travel in `SubjectBindingError.reason`.
SUBJECT_EVIDENCE_MISSING = "subject_evidence_missing"
SUBJECT_AMBIGUOUS = "subject_ambiguous"
SUBJECT_KNOWLEDGE_MISMATCH = "subject_knowledge_mismatch"
SUBJECT_PROVENANCE_CONFLICT = "subject_provenance_conflict"


class SubjectBindingError(SnapshotMismatchError):
    """SDK knowledge cannot be bound to what the failed job analysed.

    A `SnapshotMismatchError`, so every caller that refuses a mismatch still
    refuses this one. `reason` names which binding rule failed.
    """

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(f"{reason}: {message}")
        self.reason = reason


@dataclass(frozen=True)
class SubjectDeclaration:
    """One repository and commit an SDK invocation in the log says it analysed."""

    repository: str
    revision: str
    snapshot_id: str | None

    def as_dict(self) -> dict[str, Any]:
        """The explicit subject binding acquisition records beside the execution.

        `sources` names where each field came from. No producer-owned
        structured field carries a central job's subject repository (see the
        module docstring), so all three come from the SDK invocation the
        failed log records.
        """
        return {
            "binding": "explicit",
            "source": SUBJECT_SOURCE,
            "repository": self.repository,
            "revision": self.revision,
            "snapshot_id": self.snapshot_id,
            "sources": {
                "repository": _LOG_SOURCE.format("--repository"),
                "revision": _LOG_SOURCE.format("--revision"),
                "snapshot_id": (
                    _LOG_SOURCE.format("--snapshot-id")
                    if self.snapshot_id is not None
                    else None
                ),
            },
        }


@dataclass(frozen=True)
class ExecutionIdentity:
    """Where and as what the failed job ran: the execution provenance.

    Never replaced by the subject. The evidence bundle's own `repository` and
    `revision` stay this identity's repository and workflow revision.
    """

    repository: str
    run_id: str
    run_attempt: int
    job_id: str
    workflow_path: str | None
    workflow_revision: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "repository": self.repository,
            "run_id": self.run_id,
            "run_attempt": self.run_attempt,
            "job_id": self.job_id,
            "workflow_path": self.workflow_path,
            "workflow_revision": self.workflow_revision,
            "sources": dict(EXECUTION_SOURCES),
        }


#: Where each execution field comes from: GitHub's REST documents, which the
#: provider reads at the pinned attempt. Core's Analyze receipt
#: (`l9.core-analyze-receipt/v3`, l9-ci-core `2ec62578`) carries the same
#: fields for org-ci Analyze jobs only; the nightly sink uploads none.
EXECUTION_SOURCES = {
    "repository": "rest:actions/runs/{run_id} repository (request path)",
    "run_id": "rest:actions/runs/{run_id} id",
    "run_attempt": "rest:actions/runs/{run_id}[/attempts/{n}] run_attempt",
    "job_id": "rest:actions/runs/{run_id}/attempts/{n}/jobs id",
    "workflow_path": "rest:actions/runs/{run_id} path",
    "workflow_revision": "rest:actions/runs/{run_id}[/attempts/{n}] head_sha",
}


@dataclass(frozen=True)
class CorrelationTarget:
    """The repository and commit SDK knowledge must describe for one bundle."""

    repository: str
    revision: str
    #: The declaration this target came from, or `None` when it is the host.
    subject: SubjectDeclaration | None
    host_repository: str
    host_revision: str

    @property
    def is_subject(self) -> bool:
        return self.subject is not None

    def limitation(self) -> str | None:
        """How the knowledge was bound, with every identifier hashed.

        The limitation reaches the feedback event, which carries identifiers
        only as hashes.
        """
        if self.subject is None:
            return None
        return (
            "sdk evidence bound to the scanned subject declared by the run's SDK "
            f"invocation: repository sha256:{_hash(self.repository)} at "
            f"sha256:{_hash(self.revision)} (host repository "
            f"sha256:{_hash(self.host_repository)} at "
            f"sha256:{_hash(self.host_revision)})"
        )


def declared_subjects(redacted_log: str) -> tuple[SubjectDeclaration, ...]:
    """Every distinct complete declaration in the log, in a stable order.

    A declaration is complete when the invocation line names both a well-formed
    `owner/name` repository and a full 40-character revision. Lines that name
    neither are other SDK commands, which take no repository.
    """
    found: set[SubjectDeclaration] = set()
    for line in _INVOCATION.finditer(redacted_log):
        values: dict[str, str] = {}
        for argument in _ARGUMENT.finditer(line.group("arguments")):
            values.setdefault(argument.group("name"), argument.group("value"))
        repository = values.get("repository")
        revision = values.get("revision")
        if repository is None or revision is None:
            continue
        if not _REPOSITORY.fullmatch(repository) or not _REVISION.fullmatch(revision):
            continue
        found.add(
            SubjectDeclaration(
                repository=repository,
                revision=revision,
                snapshot_id=values.get("snapshot-id"),
            )
        )
    return tuple(
        sorted(
            found,
            key=lambda item: (item.repository, item.revision, item.snapshot_id or ""),
        )
    )


def declared_subject(redacted_log: str) -> SubjectDeclaration | None:
    """The one declared subject, or `None` when the log declares none.

    Two different declarations mean the job analysed more than one thing, and
    nothing here can say which one the knowledge belongs to.
    """
    found = declared_subjects(redacted_log)
    if len(found) > 1:
        raise SubjectBindingError(
            SUBJECT_AMBIGUOUS,
            f"the failed log declares {len(found)} different analysed subjects",
        )
    return found[0] if found else None


def correlation_target(
    *,
    host_repository: str,
    host_revision: str,
    redacted_log: str,
    recorded_subject: object = None,
) -> CorrelationTarget:
    """The repository and commit correlation must open the SDK knowledge at.

    Only an explicit binding moves the target off the host: the subject record
    acquisition wrote into `evidence.artifact_provenance.subject`. Correlation
    never infers a subject on its own, even when the log declares one.

    * An explicit subject in another repository: the target is that subject.
    * No record, or a record in the host repository: the target is the host.
      A pull-request analysis of the same repository at a merge commit is
      bound by the merge-commit rule instead (`cli.MergeCommitBoundSDKKnowledge`).

    The record must still be what the log declares, so a hand-edited record
    cannot bind knowledge the run never produced.
    """
    host = CorrelationTarget(
        repository=host_repository,
        revision=host_revision,
        subject=None,
        host_repository=host_repository,
        host_revision=host_revision,
    )
    if recorded_subject is None:
        return host
    declared = declared_subject(redacted_log)
    if declared is None or recorded_subject != declared.as_dict():
        raise SubjectBindingError(
            SUBJECT_PROVENANCE_CONFLICT,
            "the subject recorded in the evidence provenance does not match "
            "the subject the failed log declares",
        )
    if declared.repository == host_repository:
        return host
    return CorrelationTarget(
        repository=declared.repository,
        revision=declared.revision,
        subject=declared,
        host_repository=host_repository,
        host_revision=host_revision,
    )


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
