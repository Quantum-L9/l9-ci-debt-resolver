"""R-RES-ACQ-SOCKET: every GitHub transport failure reaches the retry policy.

`urlopen` wraps an `OSError` raised while sending the request in `URLError`,
but not one raised by `getresponse()` (read timeout, peer reset,
`RemoteDisconnected`, `BadStatusLine`) or while reading the body (`TimeoutError`,
`http.client.IncompleteRead`). `GitHubTransport._request` mapped only `URLError`
to `RetrySignal`, so those errors bypassed `with_retry`. A single slow or reset
response then aborted failure acquisition, without retrying and without
`RetryExhaustedError`.
"""

from __future__ import annotations

import http.client
from typing import Any

import pytest

from l9_debt_resolver.acquisition.config import AcquisitionConfig, RetryPolicy
from l9_debt_resolver.acquisition.errors import RetryExhaustedError
from l9_debt_resolver.providers.github.transport import GitHubTransport

_URLOPEN = "l9_debt_resolver.providers.github.transport.urlopen"


def _transport(maximum_attempts: int) -> GitHubTransport:
    return GitHubTransport(
        token="secret-token",
        config=AcquisitionConfig(
            retry=RetryPolicy(
                maximum_attempts=maximum_attempts,
                initial_backoff_seconds=0,
                maximum_backoff_seconds=0,
            )
        ),
        base_url="https://api.github.com",
    )


class _Response:
    def __init__(self, *, body: bytes = b"", error: BaseException | None = None):
        self.status = 200
        self.headers = {"Content-Type": "text/plain"}
        self._body = body
        self._error = error

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self, amt: int | None = None) -> bytes:
        del amt
        if self._error is not None:
            raise self._error
        return self._body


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


async def _first_attempt_fails(
    monkeypatch: pytest.MonkeyPatch,
    first: Any,
) -> tuple[bytes, int]:
    calls: list[int] = []

    def fake(request: Any, *, timeout: float) -> _Response:
        del request, timeout
        calls.append(1)
        if len(calls) == 1:
            return first()
        return _Response(body=b"log text")

    monkeypatch.setattr(_URLOPEN, fake)
    response = await _transport(maximum_attempts=3).get_bytes("/logs")
    return response.body, len(calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", UNWRAPPED_RESPONSE_ERRORS)
async def test_transient_response_error_is_retried(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    def first() -> _Response:
        raise error

    assert await _first_attempt_fails(monkeypatch, first) == (b"log text", 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", BODY_ERRORS)
async def test_transient_body_error_is_retried(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    def first() -> _Response:
        return _Response(error=error)

    assert await _first_attempt_fails(monkeypatch, first) == (b"log text", 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", UNWRAPPED_RESPONSE_ERRORS)
async def test_persistent_socket_error_exhausts_retries(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    calls: list[int] = []

    def fake(request: Any, *, timeout: float) -> _Response:
        del request, timeout
        calls.append(1)
        raise error

    monkeypatch.setattr(_URLOPEN, fake)
    with pytest.raises(RetryExhaustedError):
        await _transport(maximum_attempts=3).get_bytes("/logs")
    assert len(calls) == 3
