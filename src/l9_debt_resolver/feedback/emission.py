"""Emission switch for additive feedback fields the consumer has not accepted yet.

The producer schema ``l9://resolver/intelligence-feedback-event/v1`` accepts an
optional ``failure.mechanism`` object, and the classification category enums
accept ``code_scanning_ratchet``. Accepting a shape is not the same as sending
it. Both stay off the wire (built event, outbox record, delivery) until
Intelligence has qualified the old and new representation, deployed a
compatible consumer and proved ingress compatibility. The switch that turns
them on is an explicit constructor argument, never an environment variable, so
enabling it is a reviewed code change bound to that confirmation.

The gate refuses rather than strips: dropping the field or rewriting the
category would silently change what the event says (L9-UNKNOWN-001).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import FeedbackEmissionError

MECHANISM_FIELD = "mechanism"
CODE_SCANNING_RATCHET = "code_scanning_ratchet"


@dataclass(frozen=True)
class FeedbackEmissionPolicy:
    """Which consumer-unconfirmed additions may leave the resolver.

    Both default to ``False``. Turn one on only once the consumer's acceptance
    is confirmed at a named revision.
    """

    failure_mechanism: bool = False
    code_scanning_ratchet_category: bool = False


DEFAULT_EMISSION_POLICY = FeedbackEmissionPolicy()


def enforce_emission_policy(
    document: Mapping[str, Any],
    policy: FeedbackEmissionPolicy = DEFAULT_EMISSION_POLICY,
) -> None:
    """Raise ``FeedbackEmissionError`` if the document carries a disabled field."""
    failure = document.get("failure")
    if not isinstance(failure, Mapping):
        return
    if MECHANISM_FIELD in failure and not policy.failure_mechanism:
        raise FeedbackEmissionError(
            "failure.mechanism emission is disabled: the feedback consumer has "
            "not confirmed it accepts the field"
        )
    if (
        failure.get("category") == CODE_SCANNING_RATCHET
        and not policy.code_scanning_ratchet_category
    ):
        raise FeedbackEmissionError(
            "code_scanning_ratchet emission is disabled: the feedback consumer "
            "has not confirmed it accepts the category"
        )
