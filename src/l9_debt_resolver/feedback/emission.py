"""Emission switch for additive feedback fields the consumer has not accepted yet.

The producer schema ``l9://resolver/intelligence-feedback-event/v1`` accepts an
optional ``failure.mechanism`` object, an optional
``correlation.canonical_rule_ids`` list and an optional ``subject_pseudonym``,
and the classification category enums accept ``code_scanning_ratchet``. The CLI
accepts the absence reason
``subject_unbound``, which reaches the event as the free-text limitation
``no SDK evidence: subject_unbound``. Accepting a shape is not the same as
sending it. All five stay off the wire (built event, outbox record, delivery) until
Intelligence has qualified the old and new representation, deployed a
compatible consumer and proved ingress compatibility. The switch that turns
them on is an explicit constructor argument, never an environment variable, so
enabling it is a reviewed code change bound to that confirmation.

The gate refuses rather than strips: dropping the field, rewriting the
category or swapping the reason would silently change what the event says
(L9-UNKNOWN-001).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .errors import FeedbackEmissionError

MECHANISM_FIELD = "mechanism"
CANONICAL_RULE_IDS_FIELD = "canonical_rule_ids"
SUBJECT_PSEUDONYM_FIELD = "subject_pseudonym"
CODE_SCANNING_RATCHET = "code_scanning_ratchet"
SUBJECT_UNBOUND = "subject_unbound"
SUBJECT_UNBOUND_LIMITATION = f"no SDK evidence: {SUBJECT_UNBOUND}"
#: The only ``failure.mechanism.class`` values the resolver emits (RES-MECH-PSEUDONYM).
#: ``class`` is the one mechanism value kept in cleartext, so it is a closed set of
#: gate-mechanism names: none can name or encode a repository, run, job, attempt,
#: SHA or path. A new class is added here, by review, never taken from input.
MECHANISM_CLASSES = frozenset({CODE_SCANNING_RATCHET})


@dataclass(frozen=True)
class FeedbackEmissionPolicy:
    """Which consumer-unconfirmed additions may leave the resolver.

    All default to ``False``. Turn one on only once the consumer's acceptance
    is confirmed at a named revision.
    """

    failure_mechanism: bool = False
    code_scanning_ratchet_category: bool = False
    subject_unbound_absence_reason: bool = False
    #: ``correlation.canonical_rule_ids``: the rule identities a consumer needs
    #: to attribute a verification outcome to a rule.
    canonical_rule_ids: bool = False
    #: ``subject_pseudonym``: the repository a central run's job evaluated. A
    #: consumer that does not read it files the failure under the run's own
    #: repository, for good: it keeps no payload to correct that from.
    subject_pseudonym: bool = False


DEFAULT_EMISSION_POLICY = FeedbackEmissionPolicy()


def gated_absence_reasons(
    policy: FeedbackEmissionPolicy = DEFAULT_EMISSION_POLICY,
) -> frozenset[str]:
    """The ``--no-sdk-evidence`` reasons this policy refuses to emit."""
    gated: set[str] = set()
    if not policy.subject_unbound_absence_reason:
        gated.add(SUBJECT_UNBOUND)
    return frozenset(gated)


def enforce_emission_policy(
    document: Mapping[str, Any],
    policy: FeedbackEmissionPolicy = DEFAULT_EMISSION_POLICY,
) -> None:
    """Raise ``FeedbackEmissionError`` if the document carries a disabled field."""
    limitations = document.get("limitations")
    if (
        isinstance(limitations, (list, tuple))
        and SUBJECT_UNBOUND_LIMITATION in limitations
        and not policy.subject_unbound_absence_reason
    ):
        raise FeedbackEmissionError(
            "subject_unbound absence reason emission is disabled: the feedback "
            "consumer has not confirmed it accepts the limitation "
            f"'{SUBJECT_UNBOUND_LIMITATION}'"
        )
    if SUBJECT_PSEUDONYM_FIELD in document and not policy.subject_pseudonym:
        raise FeedbackEmissionError(
            "subject_pseudonym emission is disabled: the feedback consumer has "
            "not confirmed it reads the field"
        )
    correlation = document.get("correlation")
    if (
        isinstance(correlation, Mapping)
        and CANONICAL_RULE_IDS_FIELD in correlation
        and not policy.canonical_rule_ids
    ):
        raise FeedbackEmissionError(
            "correlation.canonical_rule_ids emission is disabled: the feedback "
            "consumer has not confirmed it accepts the field"
        )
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
