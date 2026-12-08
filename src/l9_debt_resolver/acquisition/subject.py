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

Correlation binds the knowledge to the subject only when both agree. If the
knowledge names a repository other than the host and the log declares nothing,
the knowledge is refused with `subject_evidence_missing`. It is never bound to
the host commit by default.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from l9_debt_resolver.sdk.errors import SnapshotMismatchError

#: The run's SDK invocation as the SDK prints it. Only this line counts: a
#: workflow script that merely mentions `--repository "${REPOSITORY}"` is not a
#: declaration of what was analysed.
_INVOCATION = re.compile(r"Executing SDK command:(?P<arguments>[^\n]*)")
_ARGUMENT = re.compile(r"--(?P<name>repository|revision|snapshot-id)[ =](?P<value>\S+)")
_REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_REVISION = re.compile(r"[0-9a-f]{40}")

SUBJECT_SOURCE = "sdk_invocation_log"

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

    def as_dict(self) -> dict[str, str | None]:
        return {
            "source": SUBJECT_SOURCE,
            "repository": self.repository,
            "revision": self.revision,
            "snapshot_id": self.snapshot_id,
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

    * The log declares a subject in another repository: the target is that
      subject.
    * The log declares a subject in the host repository, or declares nothing:
      the target is the host. The host case is deliberately unchanged, because
      a pull-request analysis of the same repository at a merge commit is bound
      by the merge-commit rule instead (`cli.MergeCommitBoundSDKKnowledge`).

    `recorded_subject` is the subject acquisition wrote into the evidence
    provenance. When it is present it must agree with the log.
    """
    subject = declared_subject(redacted_log)
    if recorded_subject is not None:
        recorded = subject.as_dict() if subject is not None else None
        if recorded_subject != recorded:
            raise SubjectBindingError(
                SUBJECT_PROVENANCE_CONFLICT,
                "the subject recorded in the evidence provenance does not match "
                "the subject the failed log declares",
            )
    if subject is None or subject.repository == host_repository:
        return CorrelationTarget(
            repository=host_repository,
            revision=host_revision,
            subject=None,
            host_repository=host_repository,
            host_revision=host_revision,
        )
    return CorrelationTarget(
        repository=subject.repository,
        revision=subject.revision,
        subject=subject,
        host_repository=host_repository,
        host_revision=host_revision,
    )


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
