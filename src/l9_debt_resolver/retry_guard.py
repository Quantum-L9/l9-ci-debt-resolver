"""One durable claim per effective edit. A crash leaves the claim closed."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def digest(value: object) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def state_root(workspace: Path) -> Path:
    configured = os.environ.get("L9_REPAIR_STATE_DIR")
    root = (
        Path(configured)
        if configured is not None
        else Path.home() / ".local/state/l9-repairs"
    )
    if not root.is_absolute() or root.resolve().is_relative_to(workspace.resolve()):
        raise ValueError("repair state must be an absolute path outside the worktree")
    return root


def claim(directory: Path, scope: object, edits: list[object]) -> bool:
    if not edits:
        raise ValueError("empty repair identity")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    identity = digest(["edit-v1", scope, sorted({digest(edit) for edit in edits})])
    # Exclusive creation is the decision, never a check followed by a write.
    try:
        fd = os.open(directory / identity, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    parent = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)
    return True


@contextmanager
def exclusive(directory: Path, scope: object) -> Iterator[None]:
    import fcntl

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(directory / (digest(scope) + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
