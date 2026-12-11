# Changelog

Release notes for `l9-ci-debt-resolver`. Each release has a dated
`## X.Y.Z - YYYY-MM-DD` section, read by Core's release engine
(`Quantum-L9/l9-ci-core` `tools/l9_release`).

## 0.7.0 - 2026-12-11

First tagged release. No `vX.Y.Z` tag existed before this one, so this section
covers the repository history from the consolidated resolver build (2026-07-19)
through the version declared in `pyproject.toml`.

### Added

- Consolidated CI debt resolver (RESOLVER-P0..P6): foundation, live and log
  acquisition, repository correlation, bounded remediation, remote resolution,
  intelligence feedback and PR repair delegation, with acceptance gates under
  `.l9/`.
- Feedback carries real SDK evidence for a failed run, or a named absence (#86),
  and publishes one feedback event per evidence bundle (#85).
- Additive `failure.mechanism` and `code_scanning_ratchet` fields, emission off
  by default (#93); `subject_unbound` absence reason, emission off by default
  (#95); the subject-binding resolver binds each located bundle to its own
  subject (#97).

### Fixed

- Transports: unwrapped socket errors are retried (GitHub acquisition #106,
  PR_Repair delegation #107) or classified as retryable delivery failures
  (feedback #105); `Authorization` is dropped on a cross-host redirect (#52).
- Acquisition binds the scanned subject and pins the run attempt (#92) and
  assesses a real GitHub Actions log as complete (#50).
- Feedback looks for the failed run's own nightly finding bundle first (#94),
  runs both validators on both paths (#48), and `failure.mechanism` never undoes
  the repository pseudonym (#98).
- Correlation: an explicit SDK-evidence absence no longer mismatches an explicit
  subject (#96). Classification: log noise and ties no longer pick a category
  (#91).
- Validation: independent fail-before/pass-after repair validation (#87).
  Remediation rolls back on cancellation, not only on `Exception` (#49).
- Feedback workflow runs from an editable checkout (#77).

### Changed

- Coherent lint and type tooling (#5); PR_Repair delegation documented as
  unsupported in v0.1 (#38); dependency updates (ruff).
