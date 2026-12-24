"""An event the ingress did not take is sent again by a later drain.

Before this, a record that ran out of attempts was a dead letter for good:
`drain` read only pending records, and `submit` on such a record raised. With
the ingress down for a night, every event of that night was lost.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from l9_debt_resolver.feedback.delivery import FeedbackDeliveryService
from l9_debt_resolver.feedback.errors import (
    PermanentDeliveryError,
    RetryableDeliveryError,
)
from l9_debt_resolver.feedback.models import DeliveryResponse, FeedbackEvent
from l9_debt_resolver.feedback.outbox import (
    FeedbackOutbox,
    is_retry_exhausted,
    is_undelivered,
)
from tests.feedback.test_file_transport import event


def _event(digit: str) -> FeedbackEvent:
    return replace(
        event(),
        event_id="feedback_event_" + digit * 64,
        idempotency_key="feedback_idempotency_" + digit * 64,
    )


class Ingress:
    """Down until `up` is set; answers a known event as a duplicate."""

    name = "https"

    def __init__(self, *, up: bool = False, refuse: bool = False) -> None:
        self.up = up
        self.refuse = refuse
        self.calls: list[str] = []
        self.held: set[str] = set()

    async def deliver(self, feedback_event: FeedbackEvent) -> DeliveryResponse:
        self.calls.append(feedback_event.event_id)
        if self.refuse:
            raise PermanentDeliveryError("non-retryable feedback HTTP response 422")
        if not self.up:
            raise RetryableDeliveryError("feedback endpoint is unavailable")
        duplicate = feedback_event.event_id in self.held
        self.held.add(feedback_event.event_id)
        return DeliveryResponse(
            transport="https",
            status_code=409 if duplicate else 202,
            duplicate=duplicate,
            response_body_sha256="a" * 64,
        )


def _service(directory: Path, ingress: Ingress) -> FeedbackDeliveryService:
    return FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=directory),
        transport=ingress,
        maximum_attempts=2,
        initial_delay_seconds=0,
        maximum_delay_seconds=0,
    )


@pytest.mark.asyncio
async def test_exhausted_dead_letter_is_delivered_by_a_later_drain(
    tmp_path: Path,
) -> None:
    ingress = Ingress()
    service = _service(tmp_path, ingress)
    receipt = await service.submit(_event("1"))
    assert receipt.status == "dead_letter"
    assert receipt.limitations == ("retry_attempts_exhausted",)

    # The plain drain keeps its meaning: a dead letter is not pending.
    assert await service.drain() == ()

    ingress.up = True
    receipts = await service.drain(retry_exhausted=True)
    assert [r.status for r in receipts] == ["delivered"]
    assert receipts[0].event_id == receipt.event_id
    assert receipts[0].idempotency_key == receipt.idempotency_key
    (record,) = FeedbackOutbox(directory=tmp_path).records()
    assert record.state == "delivered"
    # Nothing left to send: a second drain delivers nothing.
    assert await service.drain(retry_exhausted=True) == ()


@pytest.mark.asyncio
async def test_drain_while_still_down_loses_nothing_and_stops_early(
    tmp_path: Path,
) -> None:
    ingress = Ingress()
    service = _service(tmp_path, ingress)
    for digit in "123":
        await service.submit(_event(digit))
    ingress.calls.clear()

    receipts = await service.drain(retry_exhausted=True, stop_when_unavailable=True)

    # One record spends its attempts; the other two are not tried.
    assert [r.status for r in receipts] == ["dead_letter"]
    assert len(ingress.calls) == 2
    records = FeedbackOutbox(directory=tmp_path).records()
    assert len(records) == 3
    assert all(is_undelivered(record) for record in records)
    assert sorted(record.state for record in records) == [
        "dead_letter",
        "pending",
        "pending",
    ]

    ingress.up = True
    receipts = await service.drain(retry_exhausted=True, stop_when_unavailable=True)
    assert sorted(r.status for r in receipts) == ["delivered"] * 3


@pytest.mark.asyncio
async def test_event_the_ingress_already_holds_is_a_duplicate_not_a_second_event(
    tmp_path: Path,
) -> None:
    ingress = Ingress()
    service = _service(tmp_path, ingress)
    await service.submit(_event("1"))
    # The ingress did take it; only the answer was lost.
    ingress.held.add(_event("1").event_id)
    ingress.up = True

    (receipt,) = await service.drain(retry_exhausted=True)

    assert receipt.status == "duplicate"
    assert receipt.provider_status == 409
    (record,) = FeedbackOutbox(directory=tmp_path).records()
    assert record.state == "delivered"


@pytest.mark.asyncio
async def test_permanent_refusal_is_not_sent_again(tmp_path: Path) -> None:
    ingress = Ingress(refuse=True)
    service = _service(tmp_path, ingress)
    receipt = await service.submit(_event("1"))
    assert receipt.status == "dead_letter"
    ingress.calls.clear()

    assert await service.drain(retry_exhausted=True) == ()
    assert ingress.calls == []
    (record,) = FeedbackOutbox(directory=tmp_path).records()
    assert not is_retry_exhausted(record)
    assert not is_undelivered(record)


class _Refusing:
    """Refuses every event for good, with the HTTP status the provider gave."""

    name = "https"

    def __init__(self, status_code: int | None) -> None:
        self.status_code = status_code

    async def deliver(self, feedback_event: FeedbackEvent) -> DeliveryResponse:
        del feedback_event
        raise PermanentDeliveryError(
            "non-retryable feedback HTTP response", status_code=self.status_code
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [401, 422, None])
async def test_permanent_refusal_receipt_records_the_provider_status(
    tmp_path: Path, status_code: int | None
) -> None:
    # A 401 (the token) and a 422 (the event) need different repairs; the
    # receipt of a permanent refusal used to record neither.
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path),
        transport=_Refusing(status_code),
        maximum_attempts=2,
        initial_delay_seconds=0,
        maximum_delay_seconds=0,
    )
    receipt = await service.submit(_event("1"))

    assert receipt.status == "dead_letter"
    assert receipt.provider_status == status_code
    assert receipt.limitations == ("PermanentDeliveryError",)
    # The status is all that is kept of the response: no body, no digest.
    assert receipt.response_body_sha256 is None
    (record,) = FeedbackOutbox(directory=tmp_path).records()
    assert record.receipt is not None
    assert record.receipt.provider_status == status_code
    assert not is_undelivered(record)


@pytest.mark.asyncio
async def test_absorb_carries_undelivered_records_and_delivered_wins(
    tmp_path: Path,
) -> None:
    earlier = tmp_path / "earlier"
    later = tmp_path / "later"
    current = tmp_path / "current"
    down = Ingress()
    # Night one: two events fail. Night two: the same two are drained and one
    # more is refused for good.
    await _service(earlier, down).submit(_event("1"))
    await _service(earlier, down).submit(_event("2"))
    up = Ingress(up=True)
    outbox = FeedbackOutbox(directory=later)
    assert outbox.absorb(earlier) == (2, 0)
    await _service(later, up).drain(retry_exhausted=True)
    await _service(later, Ingress(refuse=True)).submit(_event("3"))

    # Night three reads both artifacts, in either order.
    for order in ([earlier, later], [later, earlier]):
        target = current / str(order[0].name)
        outbox = FeedbackOutbox(directory=target)
        for source in order:
            outbox.absorb(source)
        records = outbox.records()
        assert sorted(r.event.event_id[-1] for r in records) == ["1", "2"]
        assert {r.state for r in records} == {"delivered"}
        up.calls.clear()
        assert await _service(target, up).drain(retry_exhausted=True) == ()
        assert up.calls == []


def test_absorb_refuses_what_the_outbox_would_not_have_written(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    good = FeedbackOutbox(directory=source).enqueue(
        _event("1"), now="2026-12-24T00:00:00Z"
    )
    document = good.as_dict()
    # Not JSON.
    (source / ("feedback_outbox_" + "0" * 64 + ".json")).write_text("{", "utf-8")
    # A record filed under another record's name.
    (source / ("feedback_outbox_" + "1" * 64 + ".json")).write_text(
        json.dumps(document), "utf-8"
    )
    # An event the privacy validator refuses, under its own true identity.
    leaking = FeedbackOutbox(directory=tmp_path / "leak").enqueue(
        replace(_event("2"), provenance={"note": "/home/runner/work/repo/src/app.py"}),
        now="2026-12-24T00:00:00Z",
    )
    (source / f"{leaking.record_id}.json").write_text(
        json.dumps(leaking.as_dict()), "utf-8"
    )

    target = FeedbackOutbox(directory=tmp_path / "target")
    assert target.absorb(source) == (1, 3)
    assert [record.record_id for record in target.records()] == [good.record_id]
