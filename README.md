# Quantum-L9 CI Debt Resolver

`l9-ci-debt-resolver` is the evidence-first failure-diagnosis and bounded
recovery component of the Quantum-L9 CI constellation. It retrieves the actual
failed CI logs, correlates them with SDK-owned repository knowledge, applies
bounded and validated local remediation, drives an authorized remote repair
loop, and emits privacy-safe Intelligence feedback. It is the debt pipeline's
only repair planner and applier.

> **v0.1 status:** PR_Repair delegation (RESOLVER-P6) is **built on both sides
> and still unsupported**. `l9-pr-repair` answers `l9.pr-repair-request/v2` with
> a signed `l9.pr-repair-proposal/v1`, and an isolated round trip is witnessed.
> No round trip on the deployed path is, and no deployed caller connects the
> two, so the delegation sections below describe a protocol that is not live.
> See [`docs/repair-authority-v0.1.md`](docs/repair-authority-v0.1.md).

## Authority model

```text
actual failed CI log
        ↓
failed job metadata
        ↓
SDK repository evidence
        ↓
historical context
```

Historical context may support diagnosis. It cannot override current failed
logs.

## Install and local gate

```bash
make setup                      # .venv from uv.lock; fails if the lock is stale
. .venv/bin/activate
ruff check .
mypy src
pytest
l9-debt-resolver capabilities
```

Ruff is configured in `ruff.toml` (the single source of truth, coherent with
the `target-version` and `line-length` in `pyproject.toml`). CI installs every
dependency at the version `uv.lock` records. After editing a dependency in
`pyproject.toml`, run `uv lock` and commit both files. `requirements-ci.txt`
repeats the mypy pin for the tools that read it there; no workflow installs it.

There is no service to run: the resolver is a library plus a CLI
(`l9-debt-resolver`).

## Success invariant

Local diagnosis, local validation, commit creation, and push do not prove a
failure is resolved. Only a successful CI rerun may produce `clean`.

## Prohibited behavior

The Resolver does not:

* infer root cause from historical memory alone;
* classify from job names alone;
* weaken tests or policy gates;
* broaden patch scope without evidence;
* duplicate SDK semantic identities;
* retry identical strategies indefinitely;
* push protected branches;
* force-push;
* merge automatically.

## RESOLVER-P0: contract foundation

P0 establishes:

* repository ownership boundaries;
* deterministic canonical identities;
* typed CI evidence;
* typed failure classifications;
* the resolver attempt lifecycle;
* deterministic terminal states;
* corpus-safe resolution-event contracts;
* schema validation;
* the package, CLI, tests, and CI foundations.

P0 does not acquire logs, inspect repositories, remediate code, mutate Git,
observe reruns, deliver Intelligence feedback, or delegate to PR_Repair
(delegation being unsupported in v0.1, as noted above).

### Contract validation

```bash
l9-debt-resolver validate ci-run-evidence evidence.json
```

## RESOLVER-P1: failed-log acquisition

The resolver retrieves:

1. workflow-run metadata;
2. all failed jobs using bounded pagination;
3. each failed job log independently;
4. response provenance and content hashes;
5. a completeness assessment;
6. redacted evidence suitable for local persistence.

```text
GitHub Actions
      ↓
run metadata
      ↓
failed jobs
      ↓
per-job logs
      ↓
size and completeness checks
      ↓
secret and path redaction
      ↓
typed CI evidence
      ↓
evidence_ready | insufficient_log_evidence
```

### Authentication

Set one of:

```bash
export GITHUB_TOKEN='...'
export GH_TOKEN='...'
```

Tokens are read from the environment and are never persisted.

### Acquire one run

```bash
l9-debt-resolver acquire-github-run \
  --repository Quantum-L9/example \
  --run-id 123456789
```

Exit codes:

* `0`: evidence is ready or the run is clean;
* `2`: evidence is incomplete and remediation is prohibited;
* nonzero exception: provider or contract failure.

### Privacy

Raw logs are ephemeral. The resolver may persist only redacted logs, SHA-256
hashes, typed evidence, provenance, and completeness limitations. It does not
persist unredacted CI logs.

## RESOLVER-P2: repository correlation and classification

P2 correlates complete failed-log evidence with an SDK-owned repository
snapshot.

```text
complete failed log
       ↓
safe stack-frame extraction
       ↓
SDK repository snapshot
       ↓
canonical repository entities
       ├── related tests
       ├── applicable contracts
       └── canonical findings
       ↓
CI root-cause signals
       ↓
classification trace
       ↓
automatic | approval_required | unsupported
```

### Classification signals

A category needs an explicit signal: a tool signature in the failed log, Core's
Analyze receipt for the failed job (`l9.core-analyze-receipt/v4`, source
`core_receipt`), or the one credential-gate rule. The receipt decides the
candidate categories and the log settles an ambiguous phase. Neither the
receipt nor the credential rule raises remediation eligibility. Mapping and evidence:
`docs/specs/RES-RECEIPT-CLASSIFY.md`, ADR-RESOLVER-032.

Gates that run no tool and end a job in words of their own (Core's code-scanning,
secret, dependency and action-pin checks, its test-expense judge, a refused git access,
a request limit) are recognised by that line, only where neither another rule
nor Core's receipt gives a category, and
without raising eligibility: `docs/specs/RES-GATE-RULES.md`, ADR-RESOLVER-033.

### SDK authority boundary

The resolver does not manufacture SDK snapshot, entity, contract, finding,
validation-plan, or validation-result identities. The included document adapter
consumes a public SDK exchange document. It exists for integration tests,
offline execution, and compatibility while the SDK transport is deployed.

### Correlate and classify

```bash
l9-debt-resolver correlate-classify \
  --evidence-bundle evidence-bundle.json \
  --SDK-knowledge sdk-knowledge.json
```

The command exits with `0` when a supported category is classified, `2` when
the result is unsupported, and another nonzero code for invalid evidence or SDK
failures.

### Classification safety

Automatic eligibility requires complete failed-log evidence, an explicit
failed-log tool or failure signature, confidence of at least 0.90, no
conflicting high-confidence category, and a category permitted for automatic
remediation. Infrastructure failures remain unsupported. Security failures
require approval.

## RESOLVER-P3: bounded remediation and validation

P3 applies only evidence-supported local changes.

```text
classification trace
        ↓
eligibility and approval policy
        ↓
protected-path checks
        ↓
exact file and text preconditions
        ↓
transactional local patch
        ↓
SDK validation plan
        ├── original failure reproduction
        ├── targeted tests
        ├── affected contracts
        ├── graph delta
        └── full gate when required
        ↓
pass → commit local transaction
fail → rollback
```

### Execute an offline remediation

```bash
l9-debt-resolver remediate-offline \
  --workspace /path/to/repository \
  --classification-trace classification-trace.json \
  --remediation-plan remediation-plan.json \
  --SDK-validation sdk-validation.json
```

P3 never creates branches, pushes commits, observes reruns, or merges changes.

### Protected paths

P3 blocks changes under `.git/`, `.github/workflows/`, `.l9/`, `schemas/`,
`security/`, `compliance/`, and `governance/`. These paths have no P3 override.

### Validation behavior

A remediation is retained only when the original failed command or equivalent
passes, targeted tests pass, affected contracts pass, the graph delta matches
the approved plan, and the SDK returns a canonical passing validation result.

## RESOLVER-P4: remote resolution loop

P4 moves a validated local remediation onto an authorized repair branch and
observes the resulting CI run.

```text
validated local remediation
        ↓
exact-revision verification
        ↓
expected-worktree verification
        ↓
deterministic repair branch
        ↓
deterministic commit
        ↓
authorized non-force push
        ↓
CI rerun dispatch
        ↓
bounded observation
        ↓
success             → clean
same fingerprint    → repeated_failure
different failure   → new_failure
timeout             → rerun_timeout
attempt exhaustion  → attempt_limit_reached
```

P4 never force-pushes, pushes protected branches, creates tags, or merges. The
rerun failure must pass through the normal P1 and P2 evidence pipeline to
produce the observed failure fingerprint.

## RESOLVER-P5: Intelligence feedback

P5 emits privacy-safe resolution outcomes to the Intelligence subsystem.

```text
resolution outcome
        ↓
aggregate event construction
        ↓
repository pseudonymization
        ↓
privacy validation
        ↓
deterministic event ID
        ↓
durable outbox
        ↓
bounded delivery retries
        ├── delivered
        ├── duplicate
        └── dead_letter
```

Feedback payloads include the failure fingerprint and category, confidence
bucket, terminal state, repeated-failure indicator, attempt number, remediation
class, changed-file count, changed-line bucket, validation outcome, canonical
SDK finding and contract IDs, capability profile, and hashed provenance.

Feedback payloads exclude raw logs, source code, patches and diffs, file paths,
branch names, commit messages, credentials, developer identity, and raw
repository names.

### JSON-file delivery

```bash
l9-debt-resolver publish-feedback \
  --event feedback-event.json \
  --outbox .resolver-feedback-outbox \
  --transport json-file \
  --destination feedback-export
```

### HTTPS delivery

```bash
export L9_FEEDBACK_TOKEN='...'
l9-debt-resolver publish-feedback \
  --event feedback-event.json \
  --outbox .resolver-feedback-outbox \
  --transport https \
  --destination https://intelligence.example/api/v1/events
```

### Drain pending feedback

```bash
l9-debt-resolver drain-feedback \
  --outbox .resolver-feedback-outbox \
  --transport json-file \
  --destination feedback-export
```

A record that ran out of attempts is a dead letter and a plain drain leaves it.
`--retry-exhausted` sends such records again (a record the endpoint refused for
good is never sent again), `--absorb DIRECTORY` first takes the undelivered
records of another outbox directory, and `--stop-when-unavailable` ends the
drain at the first record that runs out of attempts. `resolver-feedback.yml`
uses all three to send again what earlier runs could not deliver.

A caller can run `resolver-feedback.yml` with `publish: false` to build the
events and send nothing (`docs/specs/RES-BUILD-ONLY.md`, 2026-12-29).

An event can state where the failure was seen, as the optional
`observed_stage`. It is off by default and opt-in per run
(`docs/specs/RES-OBSERVED-STAGE.md`, 2026-12-29).

The receipts are printed as a JSON list. The exit code is 0 when every record
the drain tried was delivered (or nothing was owed) and 2 when any was not, as
for `publish-feedback`. The receipt of a record the endpoint refused for good
carries the endpoint's HTTP status in `provider_status`.

## RESOLVER-P6: constrained PR_Repair delegation

> **Unsupported in v0.1.** The protocol below is implemented and tested on both
> sides (`l9-pr-repair propose`), and `scripts/witness/delegation_round_trip.sh`
> runs one isolated round trip. Nothing deployed calls it.
> `resolver_capabilities()` reports `PR_Repair_delegation: false` until the
> conditions of ADR-RESOLVER-030 Amendment 1 are witnessed. Read this section as
> the shape delegation takes, not as a live integration.

P6 delegates proposal generation only.

```text
unsupported or approval-required classification
        ↓
privacy-safe bounded request
        ↓
repository and path pseudonymization
        ↓
PR_Repair proposal generation
        ↓
signed callback
        ↓
replay, identity, scope, and bounds validation
        ↓
Resolver remediation plan
        ↓
normal P3 validation and rollback
        ↓
normal P4 branch, push, rerun, and terminal states
```

PR_Repair receives the failure fingerprint, classification category and
confidence bucket, normalized failure signatures, canonical SDK entity,
finding, contract, and test IDs, the capability profile, path tokens,
remediation bounds, and a callback nonce.

PR_Repair does not receive raw logs, source files, repository paths, patches or
diffs, credentials, repository owner or name, branch or commit data, or
developer identity.

### Opt-in commands

Neither command is run by a workflow, and neither changes
`PR_Repair_delegation: false`. Keys come from environment variables only.

```bash
# Build a request. Its l9.incident-observation/v1 is off by default (ADR-RESOLVER-031
# note, 2026-12-21) and needs L9_INCIDENT_OBSERVATION_ENABLED=1.
# Reads two environment variables, each at least 32 bytes:
#   L9_FEEDBACK_PSEUDONYM_KEY
#   L9_PR_REPAIR_PATH_TOKEN_KEY
l9-debt-resolver observe-incident \
  --evidence-bundle evidence-bundle.json \
  --SDK-knowledge sdk-knowledge.json \
  --allowed-path src/mod.py \
  --error-signature "AssertionError: legacy default rejected" \
  --request-output request.json

# Verify a signed proposal against that request and write the remediation
# plan it converts to. Needs L9_PR_REPAIR_CALLBACK_KEY and
# L9_PR_REPAIR_PATH_TOKEN_KEY. Applies nothing to the workspace.
l9-debt-resolver accept-proposal \
  --request request.json \
  --proposal proposal.json \
  --evidence-bundle evidence-bundle.json \
  --SDK-knowledge sdk-knowledge.json \
  --allowed-path src/mod.py \
  --workspace /path/to/repository \
  --validation-plan-id validation-plan-1 \
  --ledger delegation-ledger/ \
  --nonce-ledger callback-nonces.json \
  --output remediation-plan.json
```

`accept-proposal` stops at the accepted plan. The plan is unapproved, so
`remediate-offline` refuses it for an `approval_required` classification until
an approval is attached.

### Authority remains with Resolver

PR_Repair cannot mutate a repository, execute validation, push a branch,
trigger CI, merge changes, alter attempt limits, or emit terminal states.
Accepted proposals re-enter the normal RESOLVER-P3 pipeline.
