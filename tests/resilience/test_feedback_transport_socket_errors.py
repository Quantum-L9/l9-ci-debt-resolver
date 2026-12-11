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

import http.client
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
