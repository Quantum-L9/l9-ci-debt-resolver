"""Every optional event property survives build -> write -> load -> outbox -> load.

The event loader and the outbox parser used to rebuild a `FeedbackEvent` field
by field and left `subject_pseudonym` (FW-D7) out, so an event read back from
disk said less than the one that was written. Nothing emits that field through
this path today. The optional properties are enumerated from the schema here,
so a property added to the schema and not carried by the readers fails.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.contracts.schema import schema_root
from l9_debt_resolver.feedback.emission import FeedbackEmissionPolicy
from l9_debt_resolver.feedback.loader import load_feedback_event
from l9_debt_resolver.feedback.models import (
    OPTIONAL_EVENT_FIELDS,
    FeedbackEvent,
    feedback_event_from_document,
)
from l9_debt_resolver.feedback.outbox import FeedbackOutbox
from tests.feedback.test_file_transport import event

SCHEMA = json.loads(
    (schema_root() / "intelligence-feedback-event.schema.json").read_text(
        encoding="utf-8"
    )
)
#: `schema_version` is a constant `as_dict` writes, not a field of the event.
SCHEMA_OPTIONAL = sorted(set(SCHEMA["properties"]) - set(SCHEMA["required"]))

#: One valid value for each optional top-level property. A schema property
#: with no entry here fails `test_every_optional_property_has_a_sample`.
SAMPLES: dict[str, Any] = {
    "subject_pseudonym": "repository_" + "9" * 64,
    "observed_stage": "pull_request",
}

#: Every switch on: this test is about what the readers carry, not about what
#: may leave (the emission policy refuses a disabled property elsewhere).
ALLOW_ALL = FeedbackEmissionPolicy(
    **{field.name: True for field in dataclasses.fields(FeedbackEmissionPolicy)}
)


def _dump(document: dict[str, Any]) -> bytes:
    return json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _with(names: list[str]) -> FeedbackEvent:
    return dataclasses.replace(event(), **{name: SAMPLES[name] for name in names})


def test_the_schema_has_optional_properties_to_carry() -> None:
    assert SCHEMA_OPTIONAL, "the schema declares no optional top-level property"


def test_every_optional_property_has_a_sample() -> None:
    assert sorted(SAMPLES) == SCHEMA_OPTIONAL


def test_the_readers_declare_exactly_the_schema_optional_properties() -> None:
    assert sorted(OPTIONAL_EVENT_FIELDS) == SCHEMA_OPTIONAL
    names = {field.name for field in dataclasses.fields(FeedbackEvent)}
    assert set(SCHEMA_OPTIONAL) <= names


@pytest.mark.parametrize(
    "names",
    [[name] for name in SCHEMA_OPTIONAL] + [SCHEMA_OPTIONAL, []],
    ids=lambda names: "+".join(names) or "none",
)
def test_an_event_round_trips_byte_for_byte(names: list[str], tmp_path: Path) -> None:
    built = _with(names)
    written = _dump(built.as_dict())
    for name in names:
        assert name in built.as_dict()
    path = tmp_path / "event.json"
    path.write_bytes(written)

    loaded = load_feedback_event(path)
    assert _dump(loaded.as_dict()) == written

    outbox = FeedbackOutbox(directory=tmp_path / "outbox", emission_policy=ALLOW_ALL)
    record = outbox.enqueue(loaded, now="2026-12-29T00:00:00Z")
    stored = outbox.get(record.record_id)
    assert stored is not None
    assert _dump(stored.event.as_dict()) == written
    assert [_dump(item.event.as_dict()) for item in outbox.records()] == [written]

    second = tmp_path / "again.json"
    second.write_bytes(_dump(stored.event.as_dict()))
    assert _dump(load_feedback_event(second).as_dict()) == written


@pytest.mark.parametrize("name", SCHEMA_OPTIONAL)
def test_the_loader_carries_the_property(name: str, tmp_path: Path) -> None:
    """The regression: `subject_pseudonym` was dropped here."""
    path = tmp_path / "event.json"
    path.write_bytes(_dump(_with([name]).as_dict()))
    assert getattr(load_feedback_event(path), name) == SAMPLES[name]


@pytest.mark.parametrize("name", SCHEMA_OPTIONAL)
@pytest.mark.parametrize("value", [None, 7, ["x"]])
def test_a_property_of_another_type_is_refused_not_dropped(
    name: str, value: object
) -> None:
    document = {**event().as_dict(), name: value}
    with pytest.raises(ValueError, match=f"{name} must be a string"):
        feedback_event_from_document(document)
