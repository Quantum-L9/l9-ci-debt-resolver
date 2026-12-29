from __future__ import annotations

import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)

from .emission import (
    DEFAULT_EMISSION_POLICY,
    FeedbackEmissionPolicy,
    enforce_emission_policy,
)
from .errors import FeedbackError
from .models import (
    DeliveryReceipt,
    FeedbackEvent,
    OutboxRecord,
)
from .privacy import validate_feedback_event

#: The receipt limitation of a record that ran out of attempts against an
#: endpoint that kept answering "try again" (or did not answer). The event was
#: never refused, so a later run may send it again.
RETRY_ATTEMPTS_EXHAUSTED = "retry_attempts_exhausted"


def is_retry_exhausted(record: OutboxRecord) -> bool:
    """A dead letter the endpoint never refused: only its attempts ran out."""
    return (
        record.state == "dead_letter"
        and record.receipt is not None
        and RETRY_ATTEMPTS_EXHAUSTED in record.receipt.limitations
    )


def is_undelivered(record: OutboxRecord) -> bool:
    """Still owed to the endpoint: waiting, interrupted, or out of attempts."""
    return record.state in {"pending", "delivering"} or is_retry_exhausted(record)


class FeedbackOutbox:
    def __init__(
        self,
        *,
        directory: Path,
        emission_policy: FeedbackEmissionPolicy = DEFAULT_EMISSION_POLICY,
    ) -> None:
        self._directory = directory
        self._emission_policy = emission_policy

    def enqueue(
        self,
        event: FeedbackEvent,
        *,
        now: str,
    ) -> OutboxRecord:
        enforce_emission_policy(event.as_dict(), self._emission_policy)
        record = OutboxRecord(
            record_id=namespaced_identity(
                "feedback_outbox_",
                {
                    "event_id": event.event_id,
                    "idempotency_key": (event.idempotency_key),
                },
            ),
            state="pending",
            event=event,
            attempt_count=0,
            next_attempt_at=now,
            last_error_code=None,
            receipt=None,
            created_at=now,
            updated_at=now,
        )
        existing = self.get(record.record_id)
        if existing is not None:
            if existing.event.event_id != event.event_id:
                raise ValueError("outbox identity collision")
            return existing
        self._write(record)
        return record

    def get(
        self,
        record_id: str,
    ) -> OutboxRecord | None:
        path = self._path(record_id)
        if not path.exists():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        return _parse_record(value)

    def save(
        self,
        record: OutboxRecord,
    ) -> None:
        self._write(record)

    def pending(
        self,
    ) -> tuple[OutboxRecord, ...]:
        if not self._directory.exists():
            return ()
        records = []
        for path in sorted(self._directory.glob("feedback_outbox_*.json")):
            record = _parse_record(json.loads(path.read_text(encoding="utf-8")))
            if record.state in {
                "pending",
                "delivering",
            }:
                records.append(record)
        return tuple(records)

    def records(
        self,
    ) -> tuple[OutboxRecord, ...]:
        if not self._directory.exists():
            return ()
        return tuple(
            _parse_record(json.loads(path.read_text(encoding="utf-8")))
            for path in sorted(self._directory.glob("feedback_outbox_*.json"))
        )

    def requeue_exhausted(
        self,
        *,
        now: str,
    ) -> int:
        """Make every retry-exhausted dead letter pending again.

        A record dead-lettered by a permanent refusal is left alone: the
        endpoint answered, and sending the same event again changes nothing.
        The event and its idempotency key are untouched, so an endpoint that
        did receive an earlier attempt answers the resend as a duplicate.
        """
        requeued = 0
        for record in self.records():
            if not is_retry_exhausted(record):
                continue
            self._write(
                replace(
                    record,
                    state="pending",
                    attempt_count=0,
                    next_attempt_at=now,
                    receipt=None,
                    updated_at=now,
                )
            )
            requeued += 1
        return requeued

    def absorb(
        self,
        source: Path,
    ) -> tuple[int, int]:
        """Take another outbox directory's records into this one.

        Returns ``(absorbed, refused)``. A delivered record always wins over an
        undelivered copy of the same record, in either directory, so an event a
        later run delivered is not sent again from an older copy. A permanent
        dead letter is not carried. A file that is not a record this outbox
        would have written itself (unreadable, wrong identity, or an event the
        emission policy or the privacy validator refuses) is refused and left
        where it is: nothing absorbed can fail a later drain.
        """
        absorbed = 0
        refused = 0
        for path in sorted(source.glob("feedback_outbox_*.json")):
            try:
                record = _parse_record(json.loads(path.read_text(encoding="utf-8")))
                expected = namespaced_identity(
                    "feedback_outbox_",
                    {
                        "event_id": record.event.event_id,
                        "idempotency_key": record.event.idempotency_key,
                    },
                )
                if record.record_id != expected or path.stem != expected:
                    raise ValueError("outbox record identity mismatch")
                enforce_emission_policy(record.event.as_dict(), self._emission_policy)
                validate_feedback_event(record.event.as_dict())
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                FeedbackError,
            ):
                refused += 1
                continue
            if record.state != "delivered" and not is_undelivered(record):
                continue
            existing = self.get(record.record_id)
            if existing is None or (
                existing.state != "delivered" and record.state == "delivered"
            ):
                self._write(record)
                absorbed += 1
        return absorbed, refused

    def _path(
        self,
        record_id: str,
    ) -> Path:
        return self._directory / f"{record_id}.json"

    def _write(
        self,
        record: OutboxRecord,
    ) -> None:
        self._directory.mkdir(
            parents=True,
            exist_ok=True,
        )
        destination = self._path(record.record_id)
        encoded = (
            json.dumps(
                record.as_dict(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")
        descriptor, temporary = tempfile.mkstemp(
            dir=self._directory,
            prefix=".feedback-outbox.",
        )
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(
                descriptor,
                "wb",
            ) as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(
                temporary,
                destination,
            )
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def _parse_record(
    value: Any,
) -> OutboxRecord:
    if not isinstance(value, dict):
        raise ValueError("outbox record must be an object")
    event_value = value["event"]
    observed_stage = event_value.get("observed_stage")
    if "observed_stage" in event_value and not isinstance(observed_stage, str):
        # Refused, not dropped: a record never says less than it was stored with.
        raise ValueError("outbox record observed_stage must be a string")
    event = FeedbackEvent(
        event_id=event_value["event_id"],
        idempotency_key=(event_value["idempotency_key"]),
        event_type=event_value["event_type"],
        repository_pseudonym=(event_value["repository_pseudonym"]),
        provider=event_value["provider"],
        resolver_version=(event_value["resolver_version"]),
        occurred_at=event_value["occurred_at"],
        failure=dict(event_value["failure"]),
        resolution=dict(event_value["resolution"]),
        validation=dict(event_value["validation"]),
        correlation=dict(event_value["correlation"]),
        provenance=dict(event_value["provenance"]),
        limitations=tuple(event_value["limitations"]),
        observed_stage=observed_stage,
    )
    receipt_value = value.get("receipt")
    receipt = (
        DeliveryReceipt(
            receipt_id=receipt_value["receipt_id"],
            event_id=receipt_value["event_id"],
            idempotency_key=(receipt_value["idempotency_key"]),
            transport=receipt_value["transport"],
            status=receipt_value["status"],
            attempt_count=int(receipt_value["attempt_count"]),
            provider_status=(
                int(receipt_value["provider_status"])
                if receipt_value.get("provider_status") is not None
                else None
            ),
            delivered_at=receipt_value.get("delivered_at"),
            response_body_sha256=(receipt_value.get("response_body_sha256")),
            limitations=tuple(receipt_value["limitations"]),
        )
        if isinstance(receipt_value, dict)
        else None
    )
    return OutboxRecord(
        record_id=value["record_id"],
        state=value["state"],
        event=event,
        attempt_count=int(value["attempt_count"]),
        next_attempt_at=value.get("next_attempt_at"),
        last_error_code=value.get("last_error_code"),
        receipt=receipt,
        created_at=value["created_at"],
        updated_at=value["updated_at"],
    )
