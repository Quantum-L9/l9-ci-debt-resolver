"""The feedback workflow sends earlier undelivered events again.

On 2026-12-24 the Intelligence ingress was down and eight events ran out of
attempts. Nothing sent them again: `drain-feedback` was called by no workflow,
it read only pending records, and the artifact meant to keep the outbox held
`acquisition.json` alone, because upload-artifact leaves out a hidden directory
and the outbox was `.resolver-feedback-outbox`.

These tests execute the workflow's own `Drain earlier undelivered feedback`
script, read from the YAML, in a scratch directory. `curl` (the GitHub API) is
served from routes, and the ingress is a stand-in inside the real
`drain-feedback` command: only its transport is replaced.
"""

from __future__ import annotations

import asyncio
import io
import json
import subprocess
import sys
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from l9_debt_resolver.feedback.delivery import FeedbackDeliveryService
from l9_debt_resolver.feedback.errors import RetryableDeliveryError
from l9_debt_resolver.feedback.models import FeedbackEvent
from l9_debt_resolver.feedback.outbox import FeedbackOutbox, is_undelivered
from tests.feedback.test_feedback_workflow_bundles import (
    REPOSITORY,
    WORKFLOW,
    _Job,
    _steps,
)
from tests.feedback.test_file_transport import event

DRAIN = "Drain earlier undelivered feedback"
HOST_RUN_ID = "51600000000"
LIST_ROUTE = "actions/artifacts?name=resolver-feedback-outbox&per_page=100&page=1"

# The real CLI, with the ingress replaced: up answers 202 (409 for an event it
# holds), down raises the transport's own retryable error. Retry delays are
# zero. SHIM_OLD_RESOLVER answers --help as a resolver before this change.
SHIM = """\
import functools, json, os, sys

args = sys.argv[1:]
with open(os.environ["SHIM_CALLS"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")
if args[:2] == ["drain-feedback", "--help"] and os.environ.get("SHIM_OLD_RESOLVER"):
    print("usage: l9-debt-resolver drain-feedback --outbox OUTBOX")
    sys.exit(0)
if args[:2] != ["drain-feedback", "--help"] and os.environ.get("SHIM_DRAIN_BROKEN"):
    # Exit 2 with no receipts, as argparse does for arguments it refuses.
    print("usage: l9-debt-resolver drain-feedback", file=sys.stderr)
    sys.exit(2)
from l9_debt_resolver import cli
from l9_debt_resolver.feedback.errors import (
    PermanentDeliveryError,
    RetryableDeliveryError,
)
from l9_debt_resolver.feedback.models import DeliveryResponse


class Ingress:
    name = "https"

    async def deliver(self, feedback_event):
        with open(os.environ["SHIM_DELIVERIES"], "a", encoding="utf-8") as fh:
            fh.write(feedback_event.event_id + "\\n")
        if os.environ["SHIM_INGRESS"] == "refuse":
            raise PermanentDeliveryError(
                "non-retryable feedback HTTP response 422", status_code=422
            )
        if os.environ["SHIM_INGRESS"] != "up":
            raise RetryableDeliveryError("feedback endpoint is unavailable")
        return DeliveryResponse(
            transport="https",
            status_code=202,
            duplicate=False,
            response_body_sha256="a" * 64,
        )


def transport(*, transport_name, destination, token_environment):
    assert transport_name == "https", transport_name
    assert destination == "https://feedback.quantumaipartners.com/api/v1/events"
    assert os.environ[token_environment]
    return Ingress()


cli._feedback_transport = transport
cli.FeedbackDeliveryService = functools.partial(
    cli.FeedbackDeliveryService,
    maximum_attempts=2,
    initial_delay_seconds=0,
    maximum_delay_seconds=0,
)
sys.argv = ["l9-debt-resolver", *args]
sys.exit(cli.main())
"""


def _event(digit: str) -> FeedbackEvent:
    return replace(
        event(),
        event_id="feedback_event_" + digit * 64,
        idempotency_key="feedback_idempotency_" + digit * 64,
    )


class _Down:
    name = "https"

    async def deliver(self, feedback_event: FeedbackEvent) -> Any:
        del feedback_event
        raise RetryableDeliveryError("feedback endpoint is unavailable")


def _failed_outbox(directory: Path, digits: str) -> None:
    """What a run leaves when the ingress is down: exhausted dead letters."""
    service = FeedbackDeliveryService(
        outbox=FeedbackOutbox(directory=directory),
        transport=_Down(),
        maximum_attempts=2,
        initial_delay_seconds=0,
        maximum_delay_seconds=0,
    )
    for digit in digits:
        receipt = asyncio.run(service.submit(_event(digit)))
        assert receipt.limitations == ("retry_attempts_exhausted",)


def _artifact(path: Path, outbox: Path | None, *, extra: dict[str, bytes]) -> Path:
    """An artifact as upload-artifact lays it out for this job's two paths."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("acquisition.json", "{}")
        for record in sorted(outbox.glob("*.json")) if outbox else ():
            archive.writestr(
                f"resolver-feedback-outbox/{record.name}", record.read_bytes()
            )
        for name, data in extra.items():
            archive.writestr(name, data)
    path.write_bytes(buffer.getvalue())
    return path


class _DrainJob(_Job):
    def __init__(self, tmp_path: Path) -> None:
        tmp_path.mkdir(exist_ok=True)
        super().__init__(tmp_path, [])
        self.tmp = tmp_path
        shim = tmp_path / "bin" / "l9-debt-resolver"
        shim.write_text(f"#!{sys.executable}\n{SHIM}", encoding="utf-8")
        self.summary = tmp_path / "summary.md"
        self.summary.touch()
        self.deliveries = tmp_path / "deliveries.txt"
        self.deliveries.touch()
        self.env.update(
            REPOSITORY=REPOSITORY,
            GITHUB_STEP_SUMMARY=str(self.summary),
            SHIM_DELIVERIES=str(self.deliveries),
            SHIM_INGRESS="up",
        )
        self.artifacts: list[dict[str, Any]] = []

    def _expression(self, match: Any) -> str:
        known = {"github.repository": REPOSITORY, "github.run_id": HOST_RUN_ID}
        if match.group(1) in known:
            return known[match.group(1)]
        return super()._expression(match)

    def add_artifact(
        self,
        artifact_id: int,
        outbox: Path | None,
        *,
        run_id: str = "51500000000",
        expired: bool = False,
        extra: dict[str, bytes] | None = None,
    ) -> None:
        self.artifacts.append(
            {
                "id": artifact_id,
                "name": "resolver-feedback-outbox",
                "expired": expired,
                "workflow_run": {"id": int(run_id)},
            }
        )
        archive = _artifact(self.tmp / f"{artifact_id}.zip", outbox, extra=extra or {})
        self.routes[f"actions/artifacts/{artifact_id}/zip"] = {"file": str(archive)}

    def drain(self) -> dict[str, str]:
        self.routes[LIST_ROUTE] = {"artifacts": self.artifacts}
        self.routes_file.write_text(json.dumps(self.routes), encoding="utf-8")
        self._step(_steps()[DRAIN])
        return self.outputs()

    def outbox(self) -> FeedbackOutbox:
        return FeedbackOutbox(directory=self.root / "resolver-feedback-outbox")

    def delivered(self) -> list[str]:
        return self.deliveries.read_text(encoding="utf-8").split()


def test_earlier_undelivered_events_are_sent_again(tmp_path: Path) -> None:
    job = _DrainJob(tmp_path)
    night = tmp_path / "night"
    _failed_outbox(night, "12")
    stray = tmp_path / "stray"
    _failed_outbox(stray, "9")
    (stray_record,) = stray.glob("*.json")
    job.add_artifact(
        101,
        night,
        extra={
            # A record's name on a path that climbs out: read by name only.
            f"../../{stray_record.name}": stray_record.read_bytes(),
            "resolver-feedback-outbox/notes.json": b"{}",
        },
    )
    # What the artifacts of 2026-12-24 hold: no outbox at all.
    job.add_artifact(102, None)
    job.add_artifact(103, night, expired=True)
    job.add_artifact(104, night, run_id=HOST_RUN_ID)

    outputs = job.drain()

    assert outputs["attempted"] == "3"
    assert outputs["drained"] == "3"
    assert outputs["remaining"] == "0"
    assert sorted(job.delivered()) == sorted(_event(digit).event_id for digit in "129")
    assert {record.state for record in job.outbox().records()} == {"delivered"}
    # Nothing was written outside the scratch tree's backlog directory.
    assert not list(tmp_path.glob(stray_record.name))
    assert not list(job.root.glob(stray_record.name))
    summary = job.summary.read_text(encoding="utf-8")
    assert "| Sent again | Delivered | Still undelivered |" in summary
    assert "| 3 | 3 | 0 | 0 |" in summary
    # Expired and own-run artifacts are never downloaded.
    curl = (tmp_path / "curl.jsonl").read_text(encoding="utf-8")
    assert "actions/artifacts/103/zip" not in curl
    assert "actions/artifacts/104/zip" not in curl


def test_ingress_still_down_keeps_every_event_and_fails_the_job(
    tmp_path: Path,
) -> None:
    job = _DrainJob(tmp_path)
    job.env["SHIM_INGRESS"] = "down"
    night = tmp_path / "night"
    _failed_outbox(night, "123")
    job.add_artifact(101, night)

    # The step itself succeeds, so this run's own events are still published.
    outputs = job.drain()

    assert outputs["attempted"] == "1"
    assert outputs["drained"] == "0"
    assert outputs["remaining"] == "3"
    # One record spent its two attempts; the drain stopped there.
    assert len(job.delivered()) == 2
    records = job.outbox().records()
    assert len(records) == 3
    assert all(is_undelivered(record) for record in records)
    assert "| 1 | 0 | 3 | 0 |" in job.summary.read_text(encoding="utf-8")

    steps = _steps()
    final = steps["Fail while earlier feedback is still undelivered"]
    assert "steps.drain.outputs.remaining != '0'" in final["if"]
    job.env["REMAINING"] = outputs["remaining"]
    with pytest.raises(subprocess.CalledProcessError):
        subprocess.run(
            ["bash", "-eo", "pipefail", "-c", final["run"]],
            cwd=job.root,
            env=job.env,
            check=True,
        )


def test_event_refused_for_good_is_reported_and_not_owed(tmp_path: Path) -> None:
    job = _DrainJob(tmp_path)
    job.env["SHIM_INGRESS"] = "refuse"
    night = tmp_path / "night"
    _failed_outbox(night, "12")
    job.add_artifact(101, night)

    # drain-feedback exits 2 here; its receipts are still what the step reads.
    outputs = job.drain()

    assert outputs["attempted"] == "2"
    assert outputs["drained"] == "0"
    # Refused for good is never sent again, so it is not owed.
    assert outputs["remaining"] == "0"
    assert "| 2 | 0 | 0 | 0 |" in job.summary.read_text(encoding="utf-8")
    records = job.outbox().records()
    assert {record.state for record in records} == {"dead_letter"}
    for record in records:
        assert record.receipt is not None
        assert record.receipt.provider_status == 422


def test_exit_2_without_receipts_is_a_failed_drain(tmp_path: Path) -> None:
    job = _DrainJob(tmp_path)
    job.env["SHIM_DRAIN_BROKEN"] = "1"
    night = tmp_path / "night"
    _failed_outbox(night, "12")
    job.add_artifact(101, night)

    # Exit 2 with nothing printed is not a partial drain: the step still
    # succeeds, as for any other failure of the command, and counts nothing.
    outputs = job.drain()

    assert outputs["attempted"] == "0"
    assert outputs["drained"] == "0"
    assert job.delivered() == []
    assert json.loads((job.root / "drain-receipts.json").read_text()) == []


def test_event_a_later_run_delivered_is_not_sent_again(tmp_path: Path) -> None:
    # Night two drains night one's outbox and uploads its own, delivered.
    second = _DrainJob(tmp_path / "second")
    night = tmp_path / "night"
    _failed_outbox(night, "12")
    second.add_artifact(101, night)
    assert second.drain()["drained"] == "2"

    # Night three sees both artifacts; the old one still says dead letter.
    third = _DrainJob(tmp_path / "third")
    third.add_artifact(101, night)
    third.add_artifact(
        201, second.root / "resolver-feedback-outbox", run_id="51550000000"
    )
    outputs = third.drain()

    assert outputs["attempted"] == "0"
    assert outputs["remaining"] == "0"
    assert third.delivered() == []


def test_resolver_before_the_backlog_drain_is_left_alone(tmp_path: Path) -> None:
    job = _DrainJob(tmp_path)
    job.env["SHIM_OLD_RESOLVER"] = "1"
    night = tmp_path / "night"
    _failed_outbox(night, "1")
    job.add_artifact(101, night)

    outputs = job.drain()

    assert outputs["attempted"] == "0"
    assert outputs["remaining"] == "0"
    assert not (tmp_path / "curl.jsonl").exists()
    assert job.delivered() == []


def test_unreadable_artifact_listing_does_not_stop_the_run(tmp_path: Path) -> None:
    job = _DrainJob(tmp_path)
    job.routes_file.write_text(json.dumps(job.routes), encoding="utf-8")

    job._step(_steps()[DRAIN])

    outputs = job.outputs()
    assert outputs["attempted"] == "0"
    assert outputs["remaining"] == "0"
    assert "| 0 | 0 | 0 | 1 |" in job.summary.read_text(encoding="utf-8")


def test_outbox_is_preserved_where_upload_artifact_can_see_it() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    steps = _steps()
    upload = steps["Preserve the outbox"]
    paths = upload["with"]["path"].split()
    # upload-artifact leaves hidden files out unless told otherwise.
    assert not any(part.startswith(".") for path in paths for part in path.split("/"))
    assert "resolver-feedback-outbox" in paths
    assert "--outbox .resolver-feedback-outbox" not in text
    assert "--outbox resolver-feedback-outbox" in steps["Publish feedback"]["run"]
    assert "--outbox resolver-feedback-outbox" in steps[DRAIN]["run"]
    condition = " ".join(upload["if"].split())
    assert "always()" in condition and "failure()" in condition
    assert "steps.drain.outputs.attempted != '0'" in condition
    assert "steps.drain.outputs.remaining != '0'" in condition
    # The drain runs before this run's own events, whatever acquisition finds.
    names = list(steps)
    assert names.index(DRAIN) < names.index("Acquire failed run")
    # Only build-only (`publish: false`), which sends nothing, skips it.
    assert steps[DRAIN]["if"] == "inputs.publish"
