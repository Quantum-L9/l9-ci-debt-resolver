"""The listener template is a valid caller of the reusable feedback workflow.

The template is what a repository copies. It omitted `resolver_revision`,
which the reusable workflow requires and validates, so a copied listener failed
at the call. This holds the template to the workflow's own declaration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "resolver-feedback.yml"
TEMPLATE = ROOT / "docs" / "templates" / "resolver-feedback-listener.yml"
PLACEHOLDER = "<RESOLVER_MERGE_SHA>"


def _call() -> dict[str, Any]:
    """`on` parses as True under YAML 1.1."""
    declared = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))[True]
    return dict(declared["workflow_call"])


def _job() -> dict[str, Any]:
    template = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
    return dict(template["jobs"]["feedback"])


def test_the_template_passes_every_required_input() -> None:
    required = {
        name for name, spec in _call()["inputs"].items() if spec.get("required")
    }
    assert "resolver_revision" in required
    assert required <= set(_job()["with"])


def test_the_template_passes_no_undeclared_input() -> None:
    assert set(_job()["with"]) <= set(_call()["inputs"])


def test_the_template_passes_every_required_secret_by_name() -> None:
    required = {
        name for name, spec in _call()["secrets"].items() if spec.get("required")
    }
    assert required
    assert set(_job()["secrets"]) == required


def test_the_called_revision_and_the_installed_revision_are_one_placeholder() -> None:
    job = _job()
    prefix = "Quantum-L9/l9-ci-debt-resolver/.github/workflows/resolver-feedback.yml@"
    assert job["uses"] == prefix + PLACEHOLDER
    assert job["with"]["resolver_revision"] == PLACEHOLDER
