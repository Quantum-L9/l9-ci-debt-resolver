"""Where a failure was seen, derived from the failed run's own event.

``observed_stage`` is an optional property of the feedback event
(RES-OBSERVED-STAGE, docs/specs/RES-OBSERVED-STAGE.md). A consumer that counts
one event as one occurrence needs it to keep a failure caught on a pull
request apart from the same failure on the default branch at night.

The stage is never a caller's claim. It comes from the ``event`` of the run
document acquisition read, which the acquisition report carries as
``run_event``. An event outside the table, or one that cannot be read, gives no
stage: the property is then left out, never guessed (L9-UNKNOWN-001).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .emission import OBSERVED_STAGES

#: GitHub run ``event`` -> stage. Closed: a new event is added here, by review.
RUN_EVENT_STAGES: dict[str, str] = {
    "pull_request": "pull_request",
    "pull_request_target": "pull_request",
    "merge_group": "merge_group",
    "push": "push",
    "schedule": "schedule",
    "workflow_dispatch": "manual",
    "repository_dispatch": "manual",
}

ACQUISITION_REPORT_VERSION = "l9.acquisition-report/v1"


def observed_stage_for_run_event(run_event: object) -> str | None:
    """The stage of a run ``event``, or ``None`` when the table has none."""
    if not isinstance(run_event, str):
        return None
    stage = RUN_EVENT_STAGES.get(run_event)
    return stage if stage in OBSERVED_STAGES else None


def observed_stage_from_acquisition_report(
    path: Path,
    *,
    repository: str,
    run_id: str,
) -> str | None:
    """The stage of the run an acquisition report describes.

    The report must be the one for ``repository`` and ``run_id``: a report of
    another run would put that run's stage on this run's event, so it is
    refused with ``ValueError``. A report that names no ``run_event`` (written
    by an earlier resolver), or names one outside the table, gives ``None``.
    """
    try:
        report: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"the acquisition report cannot be read: {path}") from error
    if not isinstance(report, dict):
        raise ValueError("the acquisition report must be an object")
    if report.get("schema_version") != ACQUISITION_REPORT_VERSION:
        raise ValueError("the acquisition report is not l9.acquisition-report/v1")
    reported_repository = report.get("repository")
    if (
        not isinstance(reported_repository, str)
        or reported_repository.lower() != repository.lower()
        or report.get("run_id") != run_id
    ):
        raise ValueError(
            "the acquisition report describes another run than the event's "
            "--repository and --run-id"
        )
    return observed_stage_for_run_event(report.get("run_event"))
