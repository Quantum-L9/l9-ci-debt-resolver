"""RES-OBSERVED-STAGE: the optional `observed_stage` of the feedback event.

The event may state where the failure was seen (pull_request, merge_group,
push, schedule, manual), derived from the failed run's own GitHub event. The
deployed ingress validates strictly, so the property leaves only on explicit
opt-in and every path of today builds the event it built before
(docs/specs/RES-OBSERVED-STAGE.md, 2026-12-29).

The workflow tests run the workflow's own scripts, read from the YAML, through
the harness of `tests/feedback/test_feedback_workflow_bundles.py`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from l9_debt_resolver import cli
from l9_debt_resolver.acquisition.service import FailedLogAcquisitionService
from l9_debt_resolver.contracts.errors import SchemaValidationError
from l9_debt_resolver.contracts.schema import SchemaValidator, schema_root
from l9_debt_resolver.feedback.emission import (
    DEFAULT_EMISSION_POLICY,
    OBSERVED_STAGE_FIELD,
    OBSERVED_STAGES,
    FeedbackEmissionPolicy,
    enforce_emission_policy,
)
from l9_debt_resolver.feedback.errors import FeedbackEmissionError
from l9_debt_resolver.feedback.loader import load_feedback_event
from l9_debt_resolver.feedback.observed_stage import (
    RUN_EVENT_STAGES,
    observed_stage_for_run_event,
    observed_stage_from_acquisition_report,
)
from l9_debt_resolver.feedback.outbox import FeedbackOutbox
from tests.acquisition.test_service import Provider
from tests.feedback.test_event_occurrence_identity import _build
from tests.feedback.test_feedback_workflow_bundles import (
    ASSERTION_LOG,
    IMPORT_LOG,
    OBSERVED_STAGE_BUILD_FLAG,
    REPOSITORY,
    RUN_ID,
    WORKFLOW,
    _bundle,
    _Job,
    _steps,
)
from tests.feedback.test_file_transport import event

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "contracts"
FEEDBACK_SCHEMA = schema_root() / "intelligence-feedback-event.schema.json"
REPORT_SCHEMA = schema_root() / "acquisition-report.schema.json"
GOLDEN = FIXTURES / "feedback-event-before-observed-stage.golden.json"
FROZEN = "2026-12-29T00:00:00Z"
STAGES = ("pull_request", "merge_group", "push", "schedule", "manual")
STAGE_ON = FeedbackEmissionPolicy(observed_stage=True)
BUILD = "Build feedback event"
PUBLISH = "Publish feedback"
DRAIN = "Drain earlier undelivered feedback"
RECORD = "Record what was built"
ALLOW_FLAG = "--allow-observed-stage"
GATE = '[ "${INCLUDE_OBSERVED_STAGE}" = "true" ]'
DESTINATION = "https://feedback.quantumaipartners.com/api/v1/events"


def _load(name: str) -> dict[str, Any]:
    value: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return value


def _dump(document: dict[str, Any]) -> str:
    """The bytes `build-feedback-event --output` writes."""
    return json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n"


# --- the schema -------------------------------------------------------------


def test_the_stage_set_is_the_schema_enum() -> None:
    schema = json.loads(FEEDBACK_SCHEMA.read_text(encoding="utf-8"))
    declared = schema["properties"][OBSERVED_STAGE_FIELD]
    assert tuple(declared["enum"]) == STAGES
    assert frozenset(STAGES) == OBSERVED_STAGES
    assert OBSERVED_STAGE_FIELD not in schema["required"]
    assert schema["properties"]["schema_version"] == {
        "const": "l9.intelligence-feedback-event/v1"
    }


@pytest.mark.parametrize("stage", STAGES)
def test_an_event_with_each_stage_validates(stage: str) -> None:
    document = _load(
        f"feedback-event-observed-stage-{stage.replace('_', '-')}.valid.json"
    )
    assert document[OBSERVED_STAGE_FIELD] == stage
    SchemaValidator(FEEDBACK_SCHEMA).validate(document)


@pytest.mark.parametrize(
    "name",
    [
        "feedback-event-observed-stage-unknown.invalid.json",
        # A raw run event is not a stage: `workflow_dispatch` is `manual`.
        "feedback-event-observed-stage-raw-run-event.invalid.json",
        "feedback-event-observed-stage-wrong-type.invalid.json",
        "feedback-event-observed-stage-null.invalid.json",
    ],
)
def test_an_event_with_anything_else_is_refused(name: str) -> None:
    document = _load(name)
    assert OBSERVED_STAGE_FIELD in document
    with pytest.raises(SchemaValidationError):
        SchemaValidator(FEEDBACK_SCHEMA).validate(document)
    del document[OBSERVED_STAGE_FIELD]
    # The stage is the only defect of the fixture.
    SchemaValidator(FEEDBACK_SCHEMA).validate(document)


@pytest.mark.parametrize(
    "name",
    [
        "feedback-event-mechanism-pseudonymised.valid.json",
        "feedback-event-mechanism-unknown-owner.valid.json",
        "feedback-event-before-observed-stage.golden.json",
    ],
)
def test_events_without_the_stage_still_validate(name: str) -> None:
    document = _load(name)
    assert OBSERVED_STAGE_FIELD not in document
    SchemaValidator(FEEDBACK_SCHEMA).validate(document)


def test_the_v1_event_of_the_tests_still_validates_without_it() -> None:
    document = json.loads(json.dumps(event().as_dict()))
    assert OBSERVED_STAGE_FIELD not in document
    SchemaValidator(FEEDBACK_SCHEMA).validate(document)


# --- the derivation ---------------------------------------------------------


@pytest.mark.parametrize(
    ("run_event", "stage"),
    [
        ("pull_request", "pull_request"),
        ("pull_request_target", "pull_request"),
        ("merge_group", "merge_group"),
        ("push", "push"),
        ("schedule", "schedule"),
        ("workflow_dispatch", "manual"),
        ("repository_dispatch", "manual"),
    ],
)
def test_a_known_run_event_gives_its_stage(run_event: str, stage: str) -> None:
    assert observed_stage_for_run_event(run_event) == stage


def test_the_table_is_exactly_those_events_and_only_gives_stages() -> None:
    assert set(RUN_EVENT_STAGES) == {
        "pull_request",
        "pull_request_target",
        "merge_group",
        "push",
        "schedule",
        "workflow_dispatch",
        "repository_dispatch",
    }
    assert set(RUN_EVENT_STAGES.values()) == set(OBSERVED_STAGES)


@pytest.mark.parametrize(
    "run_event",
    [
        "workflow_run",
        "workflow_call",
        "release",
        "dynamic",
        "manual",
        "PULL_REQUEST",
        " pull_request",
        "",
        None,
        7,
        True,
        ["pull_request"],
    ],
)
def test_any_other_run_event_gives_no_stage(run_event: object) -> None:
    assert observed_stage_for_run_event(run_event) is None


def _report(tmp_path: Path, **fields: Any) -> Path:
    report: dict[str, Any] = {
        "schema_version": "l9.acquisition-report/v1",
        "repository": REPOSITORY,
        "run_id": RUN_ID,
        "run_event": "pull_request",
    }
    report.update(fields)
    path = tmp_path / "acquisition.json"
    path.write_text(
        json.dumps({k: v for k, v in report.items() if v is not None}),
        encoding="utf-8",
    )
    return path


def test_the_stage_is_read_from_the_runs_own_acquisition_report(
    tmp_path: Path,
) -> None:
    def read(**fields: Any) -> str | None:
        return observed_stage_from_acquisition_report(
            _report(tmp_path, **fields), repository=REPOSITORY, run_id=RUN_ID
        )

    assert read() == "pull_request"
    assert read(run_event="schedule") == "schedule"
    assert read(repository=REPOSITORY.upper()) == "pull_request"
    # No event, or one outside the table: not stated, never guessed.
    assert read(run_event=None) is None
    assert read(run_event="release") is None


@pytest.mark.parametrize(
    "fields",
    [
        {"repository": "Quantum-L9/another"},
        {"run_id": "1"},
        {"run_id": int(RUN_ID)},
        {"schema_version": "l9.acquisition-report/v2"},
    ],
)
def test_a_report_of_another_run_is_refused(
    tmp_path: Path, fields: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        observed_stage_from_acquisition_report(
            _report(tmp_path, **fields), repository=REPOSITORY, run_id=RUN_ID
        )


def test_an_unreadable_report_is_refused(tmp_path: Path) -> None:
    for text in ("not json", "[]"):
        path = tmp_path / "acquisition.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            observed_stage_from_acquisition_report(
                path, repository=REPOSITORY, run_id=RUN_ID
            )
    with pytest.raises(ValueError):
        observed_stage_from_acquisition_report(
            tmp_path / "absent.json", repository=REPOSITORY, run_id=RUN_ID
        )


# --- acquisition records the run's event ------------------------------------


def test_the_acquisition_report_carries_the_runs_event() -> None:
    service = FailedLogAcquisitionService(
        Provider("complete"), clock=lambda: "2026-07-18T00:00:00Z"
    )
    report = asyncio.run(service.acquire(repository=REPOSITORY, run_id="100"))

    document = report.as_dict()
    assert document["run_event"] == "pull_request"
    SchemaValidator(REPORT_SCHEMA).validate(document)
    # A report written before the field existed is still a valid report.
    del document["run_event"]
    SchemaValidator(REPORT_SCHEMA).validate(document)
    assert "run_event" not in dataclasses.replace(report, run_event=None).as_dict()


# --- the builder: byte identity without, the property with -------------------


def _frozen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("l9_debt_resolver.feedback.builder.utc_now", lambda: FROZEN)


def test_an_event_built_without_the_stage_is_the_event_of_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The golden file was written by the builder at 4d89599, before this change."""
    _frozen(monkeypatch)
    built = _build(run_id="51017257432")

    assert _dump(built.as_dict()).encode("utf-8") == GOLDEN.read_bytes()
    assert built.event_id == _load(GOLDEN.name)["event_id"]
    assert built.observed_stage is None


@pytest.mark.parametrize("stage", STAGES)
def test_the_stage_adds_one_property_and_changes_no_identity(
    monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    _frozen(monkeypatch)
    golden = _load(GOLDEN.name)
    built = _build(
        run_id="51017257432", observed_stage=stage, emission_policy=STAGE_ON
    ).as_dict()

    SchemaValidator(FEEDBACK_SCHEMA).validate(built)
    assert built[OBSERVED_STAGE_FIELD] == stage
    assert built["event_id"] == golden["event_id"]
    assert built["idempotency_key"] == golden["idempotency_key"]
    assert {**golden, OBSERVED_STAGE_FIELD: stage} == built


def test_a_stage_without_the_switch_is_refused_not_dropped() -> None:
    with pytest.raises(FeedbackEmissionError, match="observed_stage"):
        _build(run_id="51017257432", observed_stage="pull_request")


def test_a_stage_outside_the_set_is_refused_with_the_switch_on() -> None:
    for value in ("nightly", "workflow_dispatch", ""):
        with pytest.raises(FeedbackEmissionError, match="observed_stage"):
            _build(run_id="51017257432", observed_stage=value, emission_policy=STAGE_ON)


def test_the_default_policy_keeps_the_stage_off() -> None:
    assert DEFAULT_EMISSION_POLICY.observed_stage is False
    document = _load("feedback-event-observed-stage-pull-request.valid.json")
    with pytest.raises(FeedbackEmissionError, match="observed_stage"):
        enforce_emission_policy(document)
    enforce_emission_policy(document, STAGE_ON)
    # The switch admits the stage and nothing else that is off.
    assert dataclasses.replace(STAGE_ON, observed_stage=False) == (
        DEFAULT_EMISSION_POLICY
    )


# --- the CLI ----------------------------------------------------------------


def _cli_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *extra: str
) -> dict[str, Any]:
    _frozen(monkeypatch)
    bundle = tmp_path / "evidence.json"
    bundle.write_text(
        json.dumps(_bundle(log=ASSERTION_LOG, job_id="200")), encoding="utf-8"
    )
    output = tmp_path / "event.json"
    monkeypatch.setenv("L9_FEEDBACK_PSEUDONYM_KEY", "k" * 32)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "l9-debt-resolver",
            "build-feedback-event",
            "--evidence-bundle",
            str(bundle),
            "--no-sdk-evidence",
            "no_analysis_run",
            "--repository",
            REPOSITORY,
            "--run-id",
            RUN_ID,
            *extra,
            "--output",
            str(output),
        ],
    )
    assert cli.main() == 0
    document: dict[str, Any] = json.loads(output.read_text(encoding="utf-8"))
    assert output.read_text(encoding="utf-8") == _dump(document)
    return document


def test_the_cli_states_the_stage_only_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = _cli_build(tmp_path, monkeypatch)
    staged = _cli_build(
        tmp_path,
        monkeypatch,
        OBSERVED_STAGE_BUILD_FLAG,
        str(_report(tmp_path, run_event="merge_group")),
    )

    assert OBSERVED_STAGE_FIELD not in plain
    assert staged == {**plain, OBSERVED_STAGE_FIELD: "merge_group"}
    assert staged["event_id"] == plain["event_id"]
    SchemaValidator(FEEDBACK_SCHEMA).validate(staged)


@pytest.mark.parametrize("run_event", ["release", None])
def test_the_cli_leaves_the_stage_out_when_the_run_event_gives_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_event: str | None
) -> None:
    plain = _cli_build(tmp_path, monkeypatch)
    asked = _cli_build(
        tmp_path,
        monkeypatch,
        OBSERVED_STAGE_BUILD_FLAG,
        str(_report(tmp_path, run_event=run_event)),
    )

    assert asked == plain


def test_the_cli_refuses_a_report_of_another_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(SystemExit, match="another run"):
        _cli_build(
            tmp_path,
            monkeypatch,
            OBSERVED_STAGE_BUILD_FLAG,
            str(_report(tmp_path, run_id="1")),
        )
    assert not (tmp_path / "event.json").exists()


def test_the_cli_takes_no_stage_value_from_the_caller() -> None:
    """The one option names a report. A word given to it is a path, not a stage."""
    arguments = cli.build_parser().parse_args(
        [
            "build-feedback-event",
            "--evidence-bundle",
            "e.json",
            "--no-sdk-evidence",
            "no_analysis_run",
            "--repository",
            REPOSITORY,
            "--run-id",
            RUN_ID,
            OBSERVED_STAGE_BUILD_FLAG,
            "pull_request",
        ]
    )
    assert arguments.observed_stage_from_acquisition == Path("pull_request")
    assert [name for name in vars(arguments) if "stage" in name] == [
        "observed_stage_from_acquisition"
    ]


# --- publish and drain ------------------------------------------------------


def _staged_event_file(tmp_path: Path) -> Path:
    path = tmp_path / "event.json"
    path.write_text(
        (FIXTURES / "feedback-event-observed-stage-pull-request.valid.json").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    return path


def _publish(tmp_path: Path, *, allow: bool) -> dict[str, Any]:
    return asyncio.run(
        cli.publish_feedback(
            event_path=_staged_event_file(tmp_path),
            outbox_path=tmp_path / "outbox",
            transport_name="json-file",
            destination=str(tmp_path / "delivered"),
            token_environment="L9_FEEDBACK_TOKEN",
            allow_observed_stage=allow,
        )
    )


def test_the_loader_carries_the_stage(tmp_path: Path) -> None:
    loaded = load_feedback_event(_staged_event_file(tmp_path))
    assert loaded.observed_stage == "pull_request"
    assert loaded.as_dict()[OBSERVED_STAGE_FIELD] == "pull_request"


def test_publish_refuses_a_staged_event_unless_allowed(tmp_path: Path) -> None:
    with pytest.raises(FeedbackEmissionError, match="observed_stage"):
        _publish(tmp_path, allow=False)
    # Nothing was written and nothing was delivered.
    assert not list(tmp_path.rglob("feedback_outbox_*.json"))
    assert not (tmp_path / "delivered").exists()


def test_publish_delivers_the_stage_when_allowed(tmp_path: Path) -> None:
    receipt = _publish(tmp_path, allow=True)

    assert receipt["status"] == "delivered"
    (delivered,) = (
        path
        for path in (tmp_path / "delivered").rglob("*.json")
        if OBSERVED_STAGE_FIELD in path.read_text(encoding="utf-8")
    )
    assert '"observed_stage"' in delivered.read_text(encoding="utf-8")
    (record,) = (tmp_path / "outbox").glob("feedback_outbox_*.json")
    stored = json.loads(record.read_text(encoding="utf-8"))
    assert stored["event"][OBSERVED_STAGE_FIELD] == "pull_request"


def test_a_stored_staged_record_is_absorbed_only_by_an_allowing_drain(
    tmp_path: Path,
) -> None:
    earlier = tmp_path / "earlier"
    staged = dataclasses.replace(event(), observed_stage="schedule")
    FeedbackOutbox(directory=earlier, emission_policy=STAGE_ON).enqueue(
        staged, now=FROZEN
    )

    refusing = FeedbackOutbox(directory=tmp_path / "plain")
    refusing.absorb(earlier)
    assert refusing.pending() == ()
    # Left where it was, for a drain that allows it.
    assert len(list(earlier.glob("feedback_outbox_*.json"))) == 1
    allowing = FeedbackOutbox(directory=tmp_path / "allowed", emission_policy=STAGE_ON)
    allowing.absorb(earlier)
    pending = allowing.pending()
    assert len(pending) == 1
    record = pending[0]
    assert record.event.observed_stage == "schedule"


@pytest.mark.parametrize("command", ["publish-feedback", "drain-feedback"])
def test_the_send_commands_allow_the_stage_only_by_option(command: str) -> None:
    base = [command, "--outbox", "o", "--destination", "d"]
    if command == "publish-feedback":
        base += ["--event", "e.json"]
    parser = cli.build_parser()
    assert parser.parse_args(base).allow_observed_stage is False
    assert parser.parse_args([*base, ALLOW_FLAG]).allow_observed_stage is True


# --- the workflow: the caller interface -------------------------------------


def _call() -> dict[str, Any]:
    """`on` parses as True under YAML 1.1."""
    document: dict[Any, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return dict(document[True]["workflow_call"])


def test_include_observed_stage_is_an_optional_boolean_that_defaults_to_false() -> None:
    declared = _call()["inputs"]["include-observed-stage"]
    assert declared["type"] == "boolean"
    assert declared["default"] is False
    assert not declared.get("required")


def test_only_the_send_and_build_steps_read_the_input() -> None:
    readers = [
        name
        for name, step in _steps().items()
        if "inputs.include-observed-stage" in json.dumps(step)
    ]
    assert readers == [DRAIN, BUILD, PUBLISH]
    for name in readers:
        step = _steps()[name]
        assert step["env"]["INCLUDE_OBSERVED_STAGE"] == (
            "${{ inputs.include-observed-stage }}"
        )
        # No step condition changed: the input gates options, not steps.
        assert "include-observed-stage" not in str(step.get("if", ""))


def test_every_stage_option_sits_behind_the_input() -> None:
    steps = _steps()
    for name, flag in ((BUILD, OBSERVED_STAGE_BUILD_FLAG), (PUBLISH, ALLOW_FLAG)):
        script = steps[name]["run"]
        assert script.count("STAGE=(--") == 1, name
        before, _, after = script.partition("STAGE=(--")
        assert after.startswith(flag.removeprefix("--")), name
        # The assignment is inside the gate's `if`, after an empty default.
        assert "STAGE=()" in before and GATE in before.split("STAGE=()")[-1], name
    drain = steps[DRAIN]["run"]
    before, _, after = drain.partition("STAGE=(--")
    assert after.startswith(ALLOW_FLAG.removeprefix("--"))
    assert GATE in before.split("STAGE=()")[-1]
    for name, step in steps.items():
        if name not in (DRAIN, BUILD, PUBLISH):
            assert "observed-stage" not in str(step.get("run", "")), name


# --- the workflow: the scripts, run -----------------------------------------


def _job(
    tmp_path: Path, *, include: bool, run_event: str | None = "pull_request"
) -> _Job:
    job = _Job(
        tmp_path,
        [
            _bundle(log=ASSERTION_LOG, job_id="200"),
            _bundle(log=IMPORT_LOG, job_id="201"),
        ],
    )
    job.include_observed_stage = include
    if run_event is not None:
        job.env["SHIM_RUN_EVENT"] = run_event
    return job


def _expected_default_calls() -> list[list[str]]:
    """The command lines of a publishing run before this change, in order."""
    build = [
        [
            "build-feedback-event",
            "--evidence-bundle",
            f"evidence/evidence_{index}.json",
            "--no-sdk-evidence",
            "no_analysis_run",
            "--repository",
            REPOSITORY,
            "--run-id",
            RUN_ID,
            "--branch",
            "main",
            "--attempt-number",
            "1",
            "--output",
            f"feedback-events/event_{index}.json",
        ]
        for index in ("001", "002")
    ]
    publish = [
        [
            "publish-feedback",
            "--event",
            f"feedback-events/event_{index}.json",
            "--outbox",
            "resolver-feedback-outbox",
            "--transport",
            "https",
            "--destination",
            DESTINATION,
        ]
        for index in ("001", "002")
    ]
    acquire = [
        "acquire-github-run",
        "--repository",
        REPOSITORY,
        "--run-id",
        RUN_ID,
        "--run-attempt",
        "1",
        "--emit-bundles",
        "evidence",
    ]
    return [acquire, *build, *publish]


@pytest.mark.parametrize("run_event", ["pull_request", None])
def test_with_the_default_every_command_line_is_the_one_of_before(
    tmp_path: Path, run_event: str | None
) -> None:
    job = _job(tmp_path, include=False, run_event=run_event)
    job.run()

    # No probe, no new option, whatever acquisition recorded of the run.
    assert job.calls_made() == _expected_default_calls()
    for built in job.published_events():
        assert OBSERVED_STAGE_FIELD not in built


def test_with_the_default_the_events_are_byte_for_byte_the_same(
    tmp_path: Path,
) -> None:
    """Default run against opted-in run: only the stage differs."""

    def events(directory: Path, *, include: bool) -> dict[str, dict[str, Any]]:
        directory.mkdir()
        job = _job(directory, include=include)
        job.run(until=BUILD)
        return {
            path.name: json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((job.root / "feedback-events").glob("event_*.json"))
        }

    plain = events(tmp_path / "plain", include=False)
    staged = events(tmp_path / "staged", include=True)
    assert set(plain) == set(staged) and len(plain) == 2
    for name, built in plain.items():
        assert OBSERVED_STAGE_FIELD not in built
        opted = dict(staged[name])
        observed_stage = opted.pop(OBSERVED_STAGE_FIELD)
        assert observed_stage == "pull_request"
        # `occurred_at` is the build time of each run.
        opted.pop("occurred_at")
        assert opted == {k: v for k, v in built.items() if k != "occurred_at"}


def test_opted_in_every_event_states_the_stage_and_is_sent_with_it(
    tmp_path: Path,
) -> None:
    job = _job(tmp_path, include=True, run_event="schedule")
    job.run()

    built = job.invocations("build-feedback-event")
    assert len(built) == 2
    for args in built:
        assert job.flag(args, OBSERVED_STAGE_BUILD_FLAG) == "acquisition.json"
    published = job.invocations("publish-feedback")
    assert len(published) == 2
    assert all(args[-1] == ALLOW_FLAG for args in published)
    for sent in job.published_events():
        assert sent[OBSERVED_STAGE_FIELD] == "schedule"
        SchemaValidator(FEEDBACK_SCHEMA).validate(sent)


@pytest.mark.parametrize("run_event", ["release", None])
def test_opted_in_an_unknown_run_event_leaves_the_stage_out(
    tmp_path: Path, run_event: str | None
) -> None:
    job = _job(tmp_path, include=True, run_event=run_event)
    if run_event is None:
        # A report that names the run and no event.
        job.env["SHIM_RUN_EVENT"] = ""
    job.run()

    events = job.published_events()
    assert len(events) == 2
    for sent in events:
        assert OBSERVED_STAGE_FIELD not in sent


def test_opted_in_a_resolver_that_predates_the_option_leaves_the_stage_out(
    tmp_path: Path,
) -> None:
    job = _job(tmp_path, include=True)
    job.env["SHIM_OLD_RESOLVER"] = "1"
    job.run()

    for args in job.invocations("build-feedback-event"):
        assert OBSERVED_STAGE_BUILD_FLAG not in args
    for args in job.invocations("publish-feedback"):
        assert ALLOW_FLAG not in args
    assert len(job.published_events()) == 2
    for sent in job.published_events():
        assert OBSERVED_STAGE_FIELD not in sent


# --- the build-only record --------------------------------------------------


def _record(job: _Job) -> dict[str, Any]:
    job._step(_steps()[RECORD])
    record: dict[str, Any] = json.loads(
        (job.root / "feedback-built" / "record.json").read_text("utf-8")
    )
    return record


@pytest.mark.parametrize(
    ("run_event", "stage"),
    [
        ("pull_request", "pull_request"),
        ("pull_request_target", "pull_request"),
        ("merge_group", "merge_group"),
        ("push", "push"),
        ("schedule", "schedule"),
        ("workflow_dispatch", "manual"),
        ("release", None),
        (None, None),
    ],
)
def test_the_build_only_record_names_the_stage_and_the_events_do_not(
    tmp_path: Path, run_event: str | None, stage: str | None
) -> None:
    job = _job(tmp_path, include=False, run_event=run_event)
    job.publish = False
    job.run()

    record = _record(job)
    assert OBSERVED_STAGE_FIELD in record
    assert record[OBSERVED_STAGE_FIELD] == stage
    assert record["event_count"] == 2
    for item in record["events"]:
        assert OBSERVED_STAGE_FIELD not in item
    for path in (job.root / "feedback-events").glob("event_*.json"):
        assert OBSERVED_STAGE_FIELD not in json.loads(path.read_text("utf-8"))
    for args in job.invocations("build-feedback-event"):
        assert OBSERVED_STAGE_BUILD_FLAG not in args


def test_a_record_without_an_acquisition_report_has_no_stage(tmp_path: Path) -> None:
    job = _Job(tmp_path, [])
    job.publish = False
    record = _record(job)

    assert record[OBSERVED_STAGE_FIELD] is None
    assert record["acquisition"] == {"terminal_state": None, "bundle_count": None}


def test_the_record_still_fails_closed_on_a_value_outside_its_shape(
    tmp_path: Path,
) -> None:
    import subprocess

    job = _job(tmp_path, include=False)
    job.publish = False
    job.run()
    (path, _) = sorted((job.root / "feedback-events").glob("event_*.json"))
    built = json.loads(path.read_text("utf-8"))
    built["failure"]["category"] = "src/private/module.py failed"
    path.write_text(json.dumps(built), encoding="utf-8")

    with pytest.raises(subprocess.CalledProcessError):
        job._step(_steps()[RECORD])
    assert not (job.root / "feedback-built" / "record.json").exists()
