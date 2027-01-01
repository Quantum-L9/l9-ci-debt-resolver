# RES-GATE-RULES — gates that end a job in words of their own (2027-01-01)

Repository: Quantum-L9/l9-ci-debt-resolver. Decision record:
`docs/architecture/ADRs/ADR-RESOLVER-033-gate-rules.md`. No contract changes version.

## Why

Ten of the twelve events in Core's first two pull-request harvest records were
`unsupported`. Three of the ten are recognised since #143 (the credential rule): the first
record was written by the Resolver revision before it. With the two that were recognised at
once, that makes 5 of 12.

**The other 7 were not measured.** Their job logs were not readable for the author of this
change: GitHub serves a log only with access to the repository that this work did not have. So
it is not known what these seven print, nor whether a rule below recognises them. The rules come
from the failed jobs listed under "Measured", which stop at a gate that prints its own closing
line.

## The rules

| Rule | Category | What it reads |
|---|---|---|
| `code_scanning_gate` | `security_failure` | error annotation `<n> result(s) at error / high or above on the changed lines` |
| `secret_scan_gate` | `security_failure` | error annotation `<n> secret(s) in <range>; each is annotated at its file and line` |
| `dependency_audit_gate` | `security_failure` | error annotation `<n> known vulnerability(ies) in the locked dependencies` |
| `action_pin_gate` | `configuration` | error annotation `floating ref '<ref>' on '<action>'; pin it by full …` |
| `test_expense_judge` | `configuration` | the judge's record (`selected_suite=none`, `receipt=static`) when its own step ends with exit 1 |
| `git_access_refused` | `infrastructure` | `fatal: could not read Username for 'https://…'`, or `remote: Write access to repository not granted.`, when the step that printed it fails |
| `service_rate_limit` | `infrastructure` | GitHub's sentence `You have exceeded a secondary rate limit` or `API rate limit already exceeded for …` on an error line, when the step that printed it fails |

- **Only where nothing else matched.** A log with any tool signature is read exactly as before,
  and so is a job to which Core's receipt gives a category: one more signal would change its
  fingerprint and make a known failure look new.
- **The whole message, not its loose words.** A code-scanning finding says of a route that it "is
  not rate-limited". `runner_infrastructure` still reads GitHub's third sentence, "API rate limit
  exceeded", as before.
- **A refusal the job survived is not its cause.** The two `infrastructure` rules count only when
  the same step then ends with its own error annotation, before the runner starts another step. A
  step that tolerates the refusal and fails on something else within the next 80 lines still
  reads as refused. The older rule for "rate limit exceeded" is not tied this way.
- **Only the gate's own line.** An error annotation, or a line that starts with the program's
  prefix. The runner prints every script before it runs it, and test ids quote such messages;
  neither starts that way.
- **The judge prints its record for an accepted repository too.** So the record counts only when
  no new step starts between it and the exit.
- **`git_access_refused` does not say why.** A run without the credential and a credential without
  the right read the same. A plain 403, "not found" or an empty answer is not read at all: it
  would hide a real failure.
- **Eligibility is never raised.** A newly recognised `security_failure` stays `unsupported` for
  remediation, as the same log was before.

## Several causes in one run

An event has one category. What else the log reports is now named in the limitations:

- `the failed log also carries signals for: <categories>; one category is chosen per event`
- `the failed log also says Core stopped a phase at its time limit; that names no category`

A phase that only ran out of time stays `unsupported` with the second sentence. A slow test and a
slow machine print the same line.

## Measured

Same logs before and after, redacted by the Resolver's own redactor.

| Logs | Failed jobs | `unsupported` before | after | Recognised before and changed |
|---|---|---|---|---|
| Read while writing the rules | 68 | 19 | 17 | 0 |
| Not read for it, apart from the ten named below | 45 | 38 | 20 | 0 |

- **With Core's receipt.** 21 of the 113 jobs had one that names them (11 and 10); 79 runs had
  none, and 13 jobs failed beside a job that wrote one. Read with it, as acquisition does, 14 and
  38 jobs were `unsupported` before and 12 and 20 after. In 16 of the 21 the category was known
  before; none changed in category, confidence, signals or fingerprint.
- All 20 newly recognised jobs were checked against the step that failed: no wrong one.
- From the second set, one log each was opened to see the form of `code_scanning_gate`,
  `dependency_audit_gate`, `action_pin_gate` and `git_access_refused`, and six for
  `test_expense_judge`. The other 8 of its 18 new hits were found unseen.
- The sentences of `service_rate_limit` and "Write access … not granted" were not seen in a log.
  The words are GitHub's own.

Still `unsupported`, each without a line that names its cause: an attestation that lists its
checks as `FAIL`, a gate that only repeats another tool's verdict, a nightly ratchet, a release or
a settings run that stops on its own plan, and a phase stopped at its time limit.

## Known, not changed here

`pytest_failure` also matches `<n> failed` in a summary that is not pytest's, such as
"22 legs, 1 failed". Five jobs of the first set are `test_failure` for that reason. Narrowing it
changes the category and the fingerprint of events that count as recognised today, so it needs its
own decision.

Tests: `tests/classification/test_gate_rules.py`.
