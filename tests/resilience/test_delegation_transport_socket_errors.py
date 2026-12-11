"""R-RES-DELEG-SOCKET: every PR_Repair transport failure reaches the retry policy.

`urlopen` wraps an `OSError` raised while sending the request in `URLError`,
but not one raised by `getresponse()` (read timeout, peer reset,
`RemoteDisconnected`, `BadStatusLine`) or while reading the body (`TimeoutError`,
`http.client.IncompleteRead`). `HTTPSPRRepairTransport` mapped only `URLError`,
so those errors escaped `PRRepairDelegationService.submit`'s classified
handlers. The delegation was neither retried nor dead-lettered, and its ledger
record was left in its pre-delivery state with no terminal outcome.
"""

from __future__ import annotations

import http.client
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.delegation.errors import DelegationRetryableError
from l9_debt_resolver.delegation.http_transport import HTTPSPRRepairTransport
from l9_debt_resolver.delegation.ledger import DelegationLedger
from l9_debt_resolver.delegation.service import PRRepairDelegationService
from tests.delegation.test_file_transport import request

_URLOPEN = "l9_debt_resolver.delegation.http_transport.urlopen"


def _transport() -> HTTPSPRRepairTransport:
    return HTTPSPRRepairTransport(
        endpoint="https://repair.example/api",
        bearer_token="test-token",
    )


def _urlopen_raising(error: BaseException):
    def fake(request_value: Any, timeout: float | None = None) -> Any:
        del request_value, timeout
        raise error

    return fake


class _BodyRaising:
    """A 202 response whose body read fails, as a read timeout does."""

    status = 202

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
    with pytest.raises(DelegationRetryableError) as info:
        await _transport().deliver(request())
    assert info.value.__cause__ is error


@pytest.mark.asyncio
@pytest.mark.parametrize("error", BODY_ERRORS)
async def test_body_read_error_is_retryable(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    response = _BodyRaising(error)
    monkeypatch.setattr(_URLOPEN, lambda request_value, timeout=None: response)
    with pytest.raises(DelegationRetryableError):
        await _transport().deliver(request())


@pytest.mark.asyncio
@pytest.mark.parametrize("error", UNWRAPPED_RESPONSE_ERRORS)
async def test_persistent_socket_error_dead_letters_instead_of_escaping(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    error: BaseException,
) -> None:
    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("l9_debt_resolver.delegation.service.asyncio.sleep", no_sleep)
    monkeypatch.setattr(_URLOPEN, _urlopen_raising(error))
    service = PRRepairDelegationService(
        ledger=DelegationLedger(directory=tmp_path),
        transport=_transport(),
        maximum_attempts=3,
    )
    record = await service.submit(request())
    assert record.state == "dead_letter"
    assert record.delivery_attempts == 3
    assert record.terminal_state == "delegation_delivery_failed"
    assert "delivery_retries_exhausted" in record.limitations
