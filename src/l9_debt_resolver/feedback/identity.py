from __future__ import annotations

import hashlib
import hmac
from typing import Any

from l9_debt_resolver.contracts.canonical import (
    namespaced_identity,
)

#: Minimum feedback pseudonym key length, shared by every keyed pseudonym.
PSEUDONYM_KEY_MINIMUM_BYTES = 32

#: Prefixes of the ``failure.mechanism`` pseudonyms (RES-MECH-PSEUDONYM). The
#: privacy validator accepts exactly ``<prefix><64 lowercase hex>`` in those fields.
MECHANISM_OWNER_PREFIX = "mechanism_owner_"
MECHANISM_EVIDENCE_PREFIX = "mechanism_evidence_"

# Domain labels keep each mechanism field's pseudonym distinct from the
# repository pseudonym and from each other: a gate owner that is the subject
# repository does not reproduce ``repository_pseudonym``, and an evidence
# reference cannot be joined to an owner. The repository pseudonym keeps its
# unlabelled material, so every pseudonym already issued is unchanged.
_MECHANISM_OWNER_DOMAIN = "l9.feedback.mechanism.owner\x00"
_MECHANISM_EVIDENCE_DOMAIN = "l9.feedback.mechanism.evidence_ref\x00"


def _keyed_digest(
    material: str,
    pseudonym_key: bytes,
) -> str:
    """HMAC-SHA256 of ``material`` under the feedback pseudonym key."""
    if len(pseudonym_key) < PSEUDONYM_KEY_MINIMUM_BYTES:
        raise ValueError("feedback pseudonym key must be at least 32 bytes")
    return hmac.new(
        pseudonym_key,
        material.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def repository_pseudonym(
    *,
    repository: str,
    pseudonym_key: bytes,
) -> str:
    return f"repository_{_keyed_digest(repository, pseudonym_key)}"


def mechanism_owner_pseudonym(
    *,
    owner: str | None,
    pseudonym_key: bytes,
) -> str | None:
    """Keyed pseudonym of the gate mechanism owner; ``None`` stays unknown."""
    if owner is None:
        return None
    digest = _keyed_digest(_MECHANISM_OWNER_DOMAIN + owner, pseudonym_key)
    return f"{MECHANISM_OWNER_PREFIX}{digest}"


def mechanism_evidence_pseudonym(
    *,
    evidence_ref: str | None,
    pseudonym_key: bytes,
) -> str | None:
    """Keyed pseudonym of the mechanism evidence reference; ``None`` stays absent."""
    if evidence_ref is None:
        return None
    digest = _keyed_digest(_MECHANISM_EVIDENCE_DOMAIN + evidence_ref, pseudonym_key)
    return f"{MECHANISM_EVIDENCE_PREFIX}{digest}"


def stable_hash(
    value: str | None,
) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def feedback_event_id(
    material: dict[str, Any],
) -> str:
    return namespaced_identity(
        "feedback_event_",
        material,
    )


def idempotency_key(
    material: dict[str, Any],
) -> str:
    return namespaced_identity(
        "feedback_idempotency_",
        material,
    )
