# CI-MESH: `resolver_revision` input for the feedback workflow

Campaign `cg-drain-12-16`, lane CI-MESH (brief: Cursor-Governance
`docs/campaigns/cg-drain-12-16/lanes/CI-MESH.md`). Step P1 of the lane's Phase 2.

## Problem

Two callers pin `.github/workflows/resolver-feedback.yml` by hand:

- l9-ci-debt-intelligence `.github/workflows/resolver-feedback-listener.yml:41`;
- l9-ci-core `.github/workflows/core-nightly-feedback.yml:48`.

Both pin `@9a45cb66`. But the workflow then checks out its own hard-coded
`RESOLVER_REF` (`dfe813bc`), so the code that runs is not the revision the
caller pinned, and each advance needed hand edits in three places.

Core's binding engine moves this kind of pin itself (class `workflow-ref`,
l9-ci-core `tools/l9_bindings/workflow_ref.py`). It needs the called workflow
to take the revision as an input, and it moves the `uses:` ref and that input
together. Topology's `accept-fed-packets.yml` `topology_revision` is the
reference shape.

## Change

- New required input `resolver_revision`, a string with no default.
- The step `Require the resolver revision` refuses anything that is not a full
  40-hex SHA (exit 2). It runs before any checkout, so an empty or short value
  cannot fall back to a branch default.
- The checkout uses `ref: ${{ inputs.resolver_revision }}` with
  `fetch-depth: 0`.
- `Require the resolver revision to contain the floor` runs
  `git merge-base --is-ancestor "$RESOLVER_FLOOR" "$RESOLVER_REVISION"` before
  install (exit 2 on failure).
- `RESOLVER_FLOOR` is `dfe813bc`, the previous `RESOLVER_REF`. A caller cannot
  run a resolver without the merges of #95, #98, #99, #105 and #113.

## Tests

- `tests/contracts/test_resolver_ref_pin.py` holds the floor to the recorded
  ancestry of #95, #98, #99, #105 and #113. Every existing assertion is
  unchanged and now applies to the floor.
- New tests in the same file cover four things:
  - the input is required, a string, with no default;
  - no `RESOLVER_REF` remains;
  - the validation step comes before the checkout, and the checkout uses the
    input;
  - the floor ancestry check comes after the checkout and before install.

## Callers

The callers are not changed here. They keep working at `@9a45cb66`, which
predates this input. CI-MESH P2 (l9-ci-core) and P3 (intelligence) add their
`workflow-ref` bindings. The engine only moves a pair that already exists, so
each binding PR seeds the pair once by hand: it moves `uses:` to resolver main
after this change and adds `with: resolver_revision` with the same SHA. From
then on the engine advances it.
