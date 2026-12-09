"""Known-bad witness for the blocking mypy gate (docs/specs/RES-MYPY-PIN.md).

This module deliberately carries exactly one type error, `[return-value]`. It has no
third-party imports, so `--install-types` never needs the network to check it. It is
not under `src`, so the gate's own `mypy src` never sees it.
"""


def total() -> int:
    return "not an int"
