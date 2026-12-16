# RES-REF-ADVANCE-3: advance `RESOLVER_REF` to dfe813bc

`.github/workflows/resolver-feedback.yml` ran the resolver at `f0992088` (RES-REF-ADVANCE-2),
13 commits behind main. Core's nightly feedback and the Intelligence listener both call
this workflow, so neither ran #105 (R-RES-FEEDBACK-SOCKET) or #113 (CI-B05, Core receipt
owner attribution).

## Change

- `RESOLVER_REF` moves to `dfe813bc3b2ea2ae793a8009abc1d1f05fc8c484`, main's merge of #113.
- `tests/contracts/test_resolver_ref_pin.py` now requires the merges of #95, #98, #99, #105
  and #113, and adds the known-bad witness that the previous pin `f0992088` lacks exactly
  #105 and #113.
- `tests/contracts/fixtures/resolver_ref_ancestry.json` gains the `pulls/105` and
  `pulls/113` merge commits and the `compare/<merge>...<ref>` records for all three refs,
  captured over GitHub REST (`gh api`) with the capture time in the fixture. The
  RES-REF-ADVANCE-2 records are unchanged.

## Callers

The callers' `uses: ...resolver-feedback.yml@<sha>` pins (Core `core-nightly-feedback.yml`,
Intelligence `resolver-feedback-listener.yml`) are moved by Core's scheduler-managed
bindings after this merges, together, never by hand edit.
