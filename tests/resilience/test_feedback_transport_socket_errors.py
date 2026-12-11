"""R-RES-FEEDBACK-SOCKET: every transport failure reaches the retry policy.

`urllib.request.urlopen` wraps an `OSError` raised while sending the request in
`URLError`, but not one raised by `getresponse()` (read timeout, peer reset,
`RemoteDisconnected`) or while reading the body (`TimeoutError`,
`http.client.IncompleteRead`). Those reached `HTTPSFeedbackTransport` raw,
escaped `FeedbackDeliveryService`'s classified handlers, and aborted the publish
with a traceback. The outbox record was left in state `delivering`, with no
receipt and no dead letter.

Classifying them as retryable lets the existing retry policy run unchanged, and
a persistent failure ends as `dead_letter` / `retry_attempts_exhausted` with a
null provider status, as for an unreachable endpoint.
"""

from __future__ import annotations

import hashlib
import http.client
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.feedback.delivery import FeedbackDeliveryService
from l9_debt_resolver.feedback.errors import RetryableDeliveryError
from l9_debt_resolver.feedback.http_transport import HTTPSFeedbackTransport
from l9_debt_resolver.feedback.outbox import FeedbackOutbox
from tests.feedback.test_file_transport import event

_URLOPEN = "l9_debt_resolver.feedback.http_transport.urlopen"


def _transport() -> HTTPSFeedbackTransport:
    return HTTPSFeedbackTransport(
        endpoint="https://feedback.example/api",
        bearer_token="test-token",
    )


def _urlopen_raising(error: BaseException):
    def fake(request: Any, timeout: float | None = None) -> Any:
        del request, timeout
        raise error

    return fake


class _BodyRaising:
    """A 201 response whose body read fails, as a read timeout does."""

    status = 201

    def __init__(self, error: BaseException) -> None:
        self._error = error

    def __enter__(self) -> _BodyRaising:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self, amt: int | None = None) -> bytes:
        del amt
        raise self._error


# Raised from getresponse(), which urlopen does not wrap in URLError.
UNWRAPPED_RESPONSE_ERRORS = [
    pytest.param(TimeoutError("timed out"), id="read-timeout"),
    pytest.param(
        http.client.RemoteDisconnected("Remote end closed connection"),
        id="remote-disconnected",
    ),
    pytest.param(ConnectionResetError(104, "Connection reset by peer"), id="reset"),
    pytest.param(http.client.BadStatusLine("garbage"), id="bad-status-line"),
]

# Raised while reading the body of an accepted response.
BODY_ERRORS = [
    pytest.param(TimeoutError("timed out"), id="body-timeout"),
    pytest.param(http.client.IncompleteRead(b"partial", 10), id="incomplete-read"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", UNWRAPPED_RESPONSE_ERRORS)
async def test_unwrapped_response_error_is_retryable(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    monkeypatch.setattr(_URLOPEN, _urlopen_raising(error))
    with pytest.raises(RetryableDeliveryError) as info:
        await _transport().deliver(event())
    assert info.value.status_code is None
    assert info.value.__cause__ is error


@pytest.mark.asyncio
@pytest.mark.parametrize("error", BODY_ERRORS)
async def test_body_read_error_is_retryable(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    response = _BodyRaising(error)
    monkeypatch.setattr(
        _URLOPEN,
        lambda request, timeout=None: response,
    )
    with pytest.raises(RetryableDeliveryError) as info:
        await _transport().deliver(event())
    assert info.value.status_code is None


@pytest.mark.asyncio
@pytest.mark.parametrize("error", UNWRAPPED_RESPONSE_ERRORS)
async def test_persistent_socket_error_dead_letters_instead_of_escaping(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    error: BaseException,
) -> None:
    monkeypatch.setattr(_URLOPEN, _urlopen_raising(error))
    outbox = FeedbackOutbox(directory=tmp_path)
    service = FeedbackDeliveryService(
        outbox=outbox,
        transport=_transport(),
        maximum_attempts=3,
        initial_delay_seconds=0,
        maximum_delay_seconds=0,
    )
    submitted = event()
    receipt = await service.submit(submitted)
    assert receipt.status == "dead_letter"
    assert receipt.attempt_count == 3
    assert receipt.provider_status is None
    assert receipt.limitations == ("retry_attempts_exhausted",)
    # The record is terminal, not stranded in `delivering` for a later drain.
    assert outbox.pending() == ()
    stored = [outbox.get(path.stem) for path in tmp_path.glob("feedback_outbox_*.json")]
    assert [record.state for record in stored if record is not None] == ["dead_letter"]


class _Accepted:
    """A 201 response with a small JSON body."""

    status = 201

    def __enter__(self) -> _Accepted:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self, amt: int | None = None) -> bytes:
        del amt
        return b"{}"


def _capturing_urlopen(first_error: BaseException, sent: list[Any]):
    """Fail the first request with `first_error`, accept every later one."""

    def fake(request: Any, timeout: float | None = None) -> _Accepted:
        del timeout
        sent.append(request)
        if len(sent) == 1:
            raise first_error
        return _Accepted()

    return fake


def _assert_same_delivery(sent: list[Any], expected_event_id: str) -> None:
    # Ingest de-duplicates on the event identity and the Idempotency-Key, so a
    # retry must re-send the same event: same key, byte-identical body (same
    # content hash), same feedback event id (R-24, L24 learning loop).
    assert len(sent) == 2
    first, retry = sent
    assert first.get_header("Idempotency-key") == retry.get_header("Idempotency-key")
    assert first.get_header("Idempotency-key") == event().idempotency_key
    assert first.data == retry.data
    assert (
        hashlib.sha256(first.data).hexdigest() == hashlib.sha256(retry.data).hexdigest()
    )
    assert json.loads(first.data)["event_id"] == expected_event_id
    assert json.loads(retry.data)["event_id"] == expected_event_id


@pytest.mark.asyncio
@pytest.mark.parametrize("error", UNWRAPPED_RESPONSE_ERRORS)
async def test_retry_after_socket_error_resends_identical_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    error: BaseException,
) -> None:
    sent: list[Any] = []
    monkeypatch.setattr(_URLOPEN, _capturing_urlopen(error, sent))
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path),
        transport=_transport(),
        maximum_attempts=3,
        initial_delay_seconds=0,
        maximum_delay_seconds=0,
    )
    submitted = event()
    receipt = await service.submit(submitted)
    assert receipt.status == "delivered"
    assert receipt.attempt_count == 2
    assert receipt.provider_status == 201
    _assert_same_delivery(sent, submitted.event_id)


@pytest.mark.asyncio
async def test_drained_retry_resends_identical_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # drain() reloads the record from the outbox on disk: the event must
    # survive that round trip byte-for-byte.
    sent: list[Any] = []
    monkeypatch.setattr(
        _URLOPEN,
        _capturing_urlopen(ConnectionResetError(104, "reset"), sent),
    )
    outbox = FeedbackOutbox(directory=tmp_path)
    submitted = event()
    outbox.enqueue(submitted, now="2026-12-11T00:00:00Z")
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=tmp_path),
        transport=_transport(),
        maximum_attempts=3,
        initial_delay_seconds=0,
        maximum_delay_seconds=0,
    )
    (receipt,) = await service.drain()
    assert receipt.status == "delivered"
    assert receipt.attempt_count == 2
    _assert_same_delivery(sent, submitted.event_id)
