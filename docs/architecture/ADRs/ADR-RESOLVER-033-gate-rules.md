# ADR-RESOLVER-033: gates that end a job in words of their own are recognised
- Status: Accepted
- Phase: RES-GATE-RULES (2027-01-01)
## Decision
`classification/rules.py` `GATE_RULES` recognises seven gates and services by the
line they print themselves: Core's code-scanning, secret, dependency and
action-pin checks, Core's judge of a pull request's test command, a refused git
access and a request limit. Each has weight 0.70, source `failed_log`, and one of
the existing categories.
They are read only when no rule of `RULES` matches the log, the credential rule
does not fire and Core's receipt gives no category. Each reads the gate's whole
message; a refused access or a request limit counts only when its own step fails. A failed log that names further causes says so in the trace's
limitations; an event still has one category. Forms, measurement and what stays
`unsupported`: `docs/specs/RES-GATE-RULES.md`.
## Rationale
These jobs run no test, linter or type checker that failed, so the tool
signatures of `RULES` cannot see them, and most carry no Core receipt because the
receipt describes another step. Their closing line is the gate's own statement.
## Consequences
- Nothing that was recognised changes: same category, signals, confidence,
  eligibility and failure fingerprint. An event that was `unsupported` and is
  recognised now gets a new fingerprint once, because the category is part of it.
- ADR-RESOLVER-012 and ADR-RESOLVER-032 stand: a gate rule never raises
  remediation eligibility. It is capped at what the log gets without it.
- ADR-RESOLVER-005 stands: the added limitations are fixed sentences, with
  category names from the closed vocabulary as their only variable part.
- A rule is added for a message form that several runs or repositories share,
  never for one run.
