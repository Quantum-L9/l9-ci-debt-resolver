"""Check every resolver JSON Schema is a valid Draft 2020-12 schema.

Run by Repo.mk ``repo-validate`` (L6, 2026-12-21): Core's required check runs
it once per pull request; before, the seven RESOLVER-P0..P6 workflows each ran
the same inline script.
"""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator


def main() -> int:
    for path in sorted(Path("schemas/resolver").glob("*.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
