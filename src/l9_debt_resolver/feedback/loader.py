from __future__ import annotations

import json
from pathlib import Path

from ..contracts.schema import SchemaValidator, schema_root
from .models import FeedbackEvent, feedback_event_from_document
from .privacy import validate_feedback_event

_SCHEMA_NAME = "intelligence-feedback-event.schema.json"


def load_feedback_event(
    path: Path,
) -> FeedbackEvent:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("feedback event must be an object")
    if value.get("schema_version") != "l9.intelligence-feedback-event/v1":
        raise ValueError("unsupported feedback event version")
    # Privacy conformance is not schema conformance. The publish path used to
    # check privacy alone, so an event whose validation.duration_bucket sat
    # outside the schema's enum was delivered with a "delivered" receipt --
    # while `l9-debt-resolver validate intelligence-feedback-event` refused the
    # same document. Enforce the contract schema at the publish ingress too, so
    # the resolver cannot ship what its own validator rejects.
    SchemaValidator(schema_root() / _SCHEMA_NAME).validate(value)
    validate_feedback_event(value)
    # Every optional property is carried, never dropped: an event built with
    # one is delivered with it or refused by the emission policy
    # (RES-OBSERVED-STAGE; `subject_pseudonym`, FW-D7).
    return feedback_event_from_document(value)
