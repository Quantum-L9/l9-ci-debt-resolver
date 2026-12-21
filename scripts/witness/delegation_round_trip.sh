#!/usr/bin/env bash
# ADR-RESOLVER-030 / l9-pr-repair ADR-002, stage 2: one proven round trip.
#
# A request this resolver builds is answered by l9-pr-repair's own `propose`
# command with a signed l9.pr-repair-proposal/v1, which this resolver verifies
# (`accept-proposal`) and re-enters through P3 (`remediate-offline`). Every
# refusal the protocol promises is exercised against the same request first.
#
# Isolated and offline: a synthetic workspace in a temporary directory, the
# committed incident fixtures, and fresh random keys generated for this run and
# discarded with it. No repository, branch, pull request, CI run or Intelligence
# endpoint is touched. The remediation approval is a labelled witness fixture
# for the synthetic workspace; it is not, and does not stand in for, a human
# approval of a real repair.
#
# Inputs (environment):
#   RESOLVER_CLI        command for this resolver's CLI   (default: l9-debt-resolver)
#   PR_REPAIR_CLI       command for l9-pr-repair's CLI    (required)
#   RESOLVER_REVISION   exact resolver revision under test (recorded only)
#   PR_REPAIR_REVISION  exact l9-pr-repair revision under test (recorded only)
#   INTELLIGENCE_CLI    optional: l9-ci-debt-intelligence CLI for the U3 grouping step
#   WITNESS_OUT         directory for the evidence files  (default: a new temp dir)
#
# Exit 0 only when every positive step succeeds and every negative is refused
# without leaving an accepted plan or a spent nonce behind.
set -euo pipefail

RESOLVER_CLI=${RESOLVER_CLI:-l9-debt-resolver}
: "${PR_REPAIR_CLI:?PR_REPAIR_CLI must name the l9-pr-repair CLI}"
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
FIXTURES="$ROOT/tests/fixtures/incident"
read -r -a RESOLVER <<<"$RESOLVER_CLI"
read -r -a PR_REPAIR <<<"$PR_REPAIR_CLI"
OUT=${WITNESS_OUT:-$(mktemp -d)}
WORK=$(mktemp -d)
[ -n "${WITNESS_KEEP_WORK:-}" ] || trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT"
# Repeat-suppression claims for this run only, outside the workspace.
export L9_REPAIR_STATE_DIR="$WORK/repair-state"

ALLOWED_PATH=src/mod.py
SIGNATURE='AssertionError: legacy default rejected'
FRAGMENT='    return 1'
REPLACEMENT='    return 42'

fail() { echo "WITNESS FAIL: $*" >&2; exit 1; }
pass() { echo "ok  $*"; }

# Fresh keys for this run only. The callback key is the one secret the two
# sides share; the resolver alone holds the pseudonym, observation and
# path-token keys.
key() { openssl rand -hex 32; }
export L9_FEEDBACK_PSEUDONYM_KEY; L9_FEEDBACK_PSEUDONYM_KEY=$(key)
export L9_INCIDENT_OBSERVATION_KEY; L9_INCIDENT_OBSERVATION_KEY=$(key)
export L9_PR_REPAIR_PATH_TOKEN_KEY; L9_PR_REPAIR_PATH_TOKEN_KEY=$(key)
export L9_PR_REPAIR_CALLBACK_KEY; L9_PR_REPAIR_CALLBACK_KEY=$(key)
FOREIGN_CALLBACK_KEY=$(key)

make_workspace() {
  rm -rf "$WORK/workspace"
  mkdir -p "$WORK/workspace/src" "$WORK/workspace/tests"
  printf 'def compute():\n%s\n\n\ndef helper():\n    return 2\n' "$FRAGMENT" \
    >"$WORK/workspace/$ALLOWED_PATH"
  # The failing test the evidence fixture reports ("legacy default rejected").
  : >"$WORK/workspace/tests/__init__.py"
  cat >"$WORK/workspace/tests/test_mod.py" <<'PY'
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mod import compute, helper  # noqa: E402


class TestCompute(unittest.TestCase):
    def test_accepted_default(self) -> None:
        self.assertEqual(compute(), 42, "legacy default rejected")

    def test_helper_unchanged(self) -> None:
        self.assertEqual(helper(), 2)
PY
}
make_workspace
FILE_SHA=$(sha256sum "$WORK/workspace/$ALLOWED_PATH" | cut -d' ' -f1)
FRAGMENT_SHA=$(printf '%s\n' "$FRAGMENT" | sha256sum | cut -d' ' -f1)

evidence_args=(
  --evidence-bundle "$FIXTURES/evidence-bundle.json"
  --SDK-knowledge "$FIXTURES/sdk-knowledge.json"
  --allowed-path "$ALLOWED_PATH"
)

# 1. Resolver builds the request (and its incident observation).
"${RESOLVER[@]}" observe-incident "${evidence_args[@]}" \
  --error-signature "$SIGNATURE" \
  --request-output "$OUT/request.json" --output "$OUT/observation.json"
pass "resolver built l9.pr-repair-request/v1 $(jq -r .request_id "$OUT/request.json")"

# 2. l9-pr-repair answers it. The operation names the request's path token and
#    the exact bytes it expects; it never sees the path itself.
#    Known gap (REPAIR-LOOP finding F-1): the converter accepts an operation only
#    when it cites the SHA-256 of a local evidence id, and l9.pr-repair-request/v1
#    carries no evidence identity. The caller supplies it here from the local
#    evidence bundle, exactly as the resolver's own acceptance tests do.
jq -n --arg token "$(jq -r '.repository_context.allowed_path_tokens[0]' "$OUT/request.json")" \
  --arg file "$FILE_SHA" --arg text "$FRAGMENT_SHA" --arg replacement "$REPLACEMENT"$'\n' \
  --arg evidence "$(jq -j '.evidence.evidence_id' "$FIXTURES/evidence-bundle.json" | sha256sum | cut -d' ' -f1)" \
  '[{path_token: $token, expected_file_sha256: $file, expected_text_sha256: $text,
     replacement_text: $replacement,
     evidence_id_hashes: [$evidence],
     justification: "replace the rejected legacy default with the accepted value"}]' \
  >"$WORK/operations.json"

propose() { # $1 output, $2 callback key
  PR_REPAIR_CALLBACK_KEY=$2 "${PR_REPAIR[@]}" propose --request "$OUT/request.json" \
    --rationale "bounded source fix for the reproduced assertion" \
    --operations "$WORK/operations.json" --remediation-class bounded_source \
    --validation-class original_failure --validation-class targeted_test \
    --validation-class affected_contract --validation-class graph_delta \
    --output "$1"
}
propose "$OUT/proposal.json" "$L9_PR_REPAIR_CALLBACK_KEY"
[ "$(jq -r .status "$OUT/proposal.json")" = proposed ] || fail "proposal is not 'proposed'"
pass "l9-pr-repair signed l9.pr-repair-proposal/v1 $(jq -r .proposal_id "$OUT/proposal.json")"

accept() { # $1 proposal, then extra arguments
  local proposal=$1; shift
  "${RESOLVER[@]}" accept-proposal --request "$OUT/request.json" --proposal "$proposal" \
    "${evidence_args[@]}" --workspace "$WORK/workspace" \
    --validation-plan-id "$VALIDATION_PLAN_ID" --ledger "$WORK/ledger" \
    --nonce-ledger "$WORK/nonces.json" "$@"
}
VALIDATION_PLAN_ID=witness-validation-plan

refused() { # $1 label, then the command; the command must fail and write no plan
  local label=$1; shift
  rm -f "$WORK/refused-plan.json"
  if "$@" --output "$WORK/refused-plan.json" >"$WORK/refusal.out" 2>&1; then
    fail "$label was accepted"
  fi
  [ ! -e "$WORK/refused-plan.json" ] || fail "$label left a plan behind"
  if [ -e "$WORK/nonces.json" ] && jq -e '.consumed | length > 0' "$WORK/nonces.json" >/dev/null; then
    fail "$label spent the callback nonce"
  fi
  pass "refused: $label ($(tail -n1 "$WORK/refusal.out"))"
}

# 3. Negatives, before the valid proposal can spend the nonce.
propose "$WORK/foreign.json" "$FOREIGN_CALLBACK_KEY"
refused "proposal signed with a foreign callback key" accept "$WORK/foreign.json"

jq '.operations[0].replacement_text = "    return 0\n"' "$OUT/proposal.json" >"$WORK/edited.json"
refused "proposal edited after signing" accept "$WORK/edited.json"

refused "wrong scope (path outside the request)" \
  "${RESOLVER[@]}" accept-proposal --request "$OUT/request.json" --proposal "$OUT/proposal.json" \
  --evidence-bundle "$FIXTURES/evidence-bundle.json" --SDK-knowledge "$FIXTURES/sdk-knowledge.json" \
  --allowed-path src/other.py --workspace "$WORK/workspace" \
  --validation-plan-id "$VALIDATION_PLAN_ID" --ledger "$WORK/ledger" --nonce-ledger "$WORK/nonces.json"

jq '.revision = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"' "$FIXTURES/evidence-bundle.json" >"$WORK/other-head.json"
refused "wrong head (evidence for another revision)" \
  "${RESOLVER[@]}" accept-proposal --request "$OUT/request.json" --proposal "$OUT/proposal.json" \
  --evidence-bundle "$WORK/other-head.json" --SDK-knowledge "$FIXTURES/sdk-knowledge.json" \
  --allowed-path "$ALLOWED_PATH" --workspace "$WORK/workspace" \
  --validation-plan-id "$VALIDATION_PLAN_ID" --ledger "$WORK/ledger" --nonce-ledger "$WORK/nonces.json"

# 4. The valid proposal is verified and converted; acceptance applies nothing.
accept "$OUT/proposal.json" --output "$OUT/plan.json" >"$OUT/delegation-record.json"
[ "$(jq -r .terminal_state "$OUT/delegation-record.json")" = proposal_accepted ] \
  || fail "delegation record is not proposal_accepted"
[ "$(sha256sum <"$WORK/workspace/$ALLOWED_PATH" | cut -d' ' -f1)" = "$FILE_SHA" ] \
  || fail "accept-proposal changed the workspace"
pass "resolver accepted the proposal; l9.remediation-plan/v1 written, workspace untouched"

# 5. Replay: the same signed proposal cannot be accepted twice.
cp "$WORK/nonces.json" "$WORK/nonces.after-accept.json"
if accept "$OUT/proposal.json" --output "$WORK/replay-plan.json" >"$WORK/refusal.out" 2>&1; then
  fail "replayed proposal was accepted"
fi
[ ! -e "$WORK/replay-plan.json" ] || fail "replay left a plan behind"
pass "refused: replayed proposal ($(tail -n1 "$WORK/refusal.out"))"

# 5b. Workspace moved since the request. An authentic proposal that no longer
#     fits the checkout is refused at conversion and, by the resolver's pinned
#     design, spends its nonce: a refused callback is single use. Run on a
#     second request so the main proposal above is unaffected.
mkdir -p "$WORK/second"
"${RESOLVER[@]}" observe-incident "${evidence_args[@]}" --error-signature "$SIGNATURE" \
  --request-output "$WORK/second/request.json" --output "$WORK/second/observation.json"
PR_REPAIR_CALLBACK_KEY=$L9_PR_REPAIR_CALLBACK_KEY "${PR_REPAIR[@]}" propose \
  --request "$WORK/second/request.json" --rationale "bounded source fix" \
  --operations "$WORK/operations.json" --remediation-class bounded_source \
  --validation-class original_failure --validation-class targeted_test \
  --validation-class affected_contract --validation-class graph_delta \
  --output "$WORK/second/proposal.json"
printf 'def compute():\n    return 7\n' >"$WORK/workspace/$ALLOWED_PATH"
if "${RESOLVER[@]}" accept-proposal --request "$WORK/second/request.json" \
  --proposal "$WORK/second/proposal.json" "${evidence_args[@]}" --workspace "$WORK/workspace" \
  --validation-plan-id "$VALIDATION_PLAN_ID" --ledger "$WORK/second/ledger" \
  --nonce-ledger "$WORK/second/nonces.json" --output "$WORK/second/plan.json" \
  >"$WORK/refusal.out" 2>&1; then
  fail "proposal for a moved workspace was accepted"
fi
[ ! -e "$WORK/second/plan.json" ] || fail "moved-workspace refusal left a plan behind"
jq -e '.consumed | length == 1' "$WORK/second/nonces.json" >/dev/null \
  || fail "moved-workspace refusal did not spend its nonce"
pass "refused: workspace moved since the request, nonce spent ($(tail -n1 "$WORK/refusal.out"))"
make_workspace

# 6. Re-entry through P3. The approval is a labelled fixture for this synthetic
#    workspace only (see header).
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
LATER=$(date -u -d '+1 hour' +%Y-%m-%dT%H:%M:%SZ)
jq --arg now "$NOW" --arg later "$LATER" --arg path "$ALLOWED_PATH" \
  '.approval = {approval_id: "witness-fixture-synthetic-workspace", approved_paths: [$path],
                approved_at: $now, expires_at: $later}' "$OUT/plan.json" >"$WORK/approved-plan.json"
"${RESOLVER[@]}" correlate-classify --evidence-bundle "$FIXTURES/evidence-bundle.json" \
  --SDK-knowledge "$FIXTURES/sdk-knowledge.json" >"$WORK/correlation.json" || true
jq '.classification' "$WORK/correlation.json" >"$WORK/trace.json"
jq --arg plan "$VALIDATION_PLAN_ID" --slurpfile p "$WORK/approved-plan.json" --slurpfile t "$WORK/trace.json" \
  -n '{schema_version: "l9.sdk-validation-document/v1",
       validation_plan: {validation_plan_id: $plan,
         repository_snapshot_id: $p[0].repository_snapshot_id,
         classification_id: $t[0].classification_id,
         remediation_plan_id: $p[0].plan_id,
         full_gate_required: false, limitations: [],
         steps: [
           {step_id: "original", kind: "original_failure",
            command: ["python3", "-m", "unittest", "-q", "tests.test_mod.TestCompute.test_accepted_default"]},
           {step_id: "test", kind: "targeted_test",
            command: ["python3", "-m", "unittest", "-q", "tests.test_mod"]},
           {step_id: "contract", kind: "affected_contract",
            command: ["python3", "-m", "py_compile", "src/mod.py"]},
           {step_id: "graph", kind: "graph_delta", command: null}]}}' >"$WORK/sdk-validation.json"

remediate() {
  "${RESOLVER[@]}" remediate-offline --workspace "$WORK/workspace" \
    --classification-trace "$WORK/trace.json" --remediation-plan "$WORK/approved-plan.json" \
    --SDK-validation "$WORK/sdk-validation.json"
}

# P3 applies the bounded edit, then validates. This plan expects the contract
# id its classification is linked to, and the resolver has no contract-id
# analyzer (route SDK-EVAL-API), so validation is `unavailable` and P3 fails
# closed: the edit is rolled back and nothing is reported as repaired
# (REPAIR-LOOP finding F-2). The witness asserts exactly that.
if remediate >"$OUT/remediation-refusal.txt" 2>&1; then
  fail "P3 reported a validated repair it cannot observe"
fi
grep -q 'SDK validation rejected remediation' "$OUT/remediation-refusal.txt" \
  || fail "P3 failed for a reason other than validation: $(tail -n1 "$OUT/remediation-refusal.txt")"
[ "$(sha256sum <"$WORK/workspace/$ALLOWED_PATH" | cut -d' ' -f1)" = "$FILE_SHA" ] \
  || fail "P3 left an unvalidated edit in the workspace"
pass "P3 re-entry: bounded edit applied, validation rejected, rolled back (plan expects contract ids P3 cannot observe)"

# 7. No progress: the same effective edit is not attempted a second time.
if remediate >"$WORK/refusal.out" 2>&1; then
  fail "repeated effective edit was applied again"
fi
grep -q 'repeated_or_empty_remediation' "$WORK/refusal.out" \
  || fail "second attempt failed for a reason other than repeat suppression: $(tail -n1 "$WORK/refusal.out")"
[ "$(sha256sum <"$WORK/workspace/$ALLOWED_PATH" | cut -d' ' -f1)" = "$FILE_SHA" ] \
  || fail "repeated attempt changed the workspace"
pass "refused: repeated effective edit (repeated_or_empty_remediation)"

# 8. Optional, U3 (ADR-RESOLVER-031 -> ADR-INTEL-034): the same failure observed
#    in a second, distinct repository, grouped by l9-ci-debt-intelligence's own
#    `group-incident-candidates` under the one observation key both sides share.
#    A candidate is a proposal for review, never a diagnosis; no review is
#    created here, because review admission is human-owned (ADR-003).
CANDIDATES=not_run
if [ -n "${INTELLIGENCE_CLI:-}" ]; then
  read -r -a INTELLIGENCE <<<"$INTELLIGENCE_CLI"
  mkdir -p "$WORK/two"
  jq '.repository = "Quantum-L9/example-two"' "$FIXTURES/evidence-bundle.json" >"$WORK/two/evidence.json"
  jq '(.. | objects | select(has("repository")) | .repository) = "Quantum-L9/example-two"' \
    "$FIXTURES/sdk-knowledge.json" >"$WORK/two/sdk-knowledge.json"
  "${RESOLVER[@]}" observe-incident --evidence-bundle "$WORK/two/evidence.json" \
    --SDK-knowledge "$WORK/two/sdk-knowledge.json" --allowed-path "$ALLOWED_PATH" \
    --error-signature "$SIGNATURE" --request-output "$WORK/two/request.json" \
    --output "$OUT/observation-two.json"
  [ "$(jq -r .repo "$OUT/observation.json")" != "$(jq -r .repo "$OUT/observation-two.json")" ] \
    || fail "the two observations share a repository pseudonym"
  [ "$(jq -r .symptom "$OUT/observation.json")" = "$(jq -r .symptom "$OUT/observation-two.json")" ] \
    || fail "the same failure in two repositories produced different symptoms"
  L9_INTELLIGENCE_INCIDENT_OBSERVATION_KEY=$L9_INCIDENT_OBSERVATION_KEY "${INTELLIGENCE[@]}" \
    group-incident-candidates "$OUT/observation.json" "$OUT/observation-two.json" \
    --output "$OUT/candidates.json"
  jq -e '[.. | objects | select(.schema_version? == "l9.incident-candidate/v1")]
         | length == 1 and (.[0].members | length) == 2' "$OUT/candidates.json" >/dev/null \
    || fail "expected one candidate with two repository members"
  pass "intelligence grouped two repositories' observations into one l9.incident-candidate/v1"
  if L9_INTELLIGENCE_INCIDENT_OBSERVATION_KEY=$FOREIGN_CALLBACK_KEY "${INTELLIGENCE[@]}" \
    group-incident-candidates "$OUT/observation.json" "$OUT/observation-two.json" \
    --output "$WORK/two/foreign.json" >"$WORK/refusal.out" 2>&1; then
    fail "observations under a foreign key were grouped"
  fi
  pass "refused: observations authenticated under another key ($(tail -n1 "$WORK/refusal.out"))"
  CANDIDATES=$(sha256sum "$OUT/candidates.json" | cut -d' ' -f1)
fi

# Evidence: digests of every exchanged document and the exact revisions.
digest() { sha256sum "$1" | cut -d' ' -f1; }
jq -n --arg resolver "${RESOLVER_REVISION:-unknown}" --arg prrepair "${PR_REPAIR_REVISION:-unknown}" \
  --arg request "$(digest "$OUT/request.json")" --arg proposal "$(digest "$OUT/proposal.json")" \
  --arg plan "$(digest "$OUT/plan.json")" --arg observation "$(digest "$OUT/observation.json")" \
  --arg candidates "$CANDIDATES" \
  --arg state "$(jq -r .terminal_state "$OUT/delegation-record.json")" \
  --argjson contracts "$(jq -c .expected_contract_ids "$OUT/plan.json")" \
  '{schema: "l9.resolver-delegation-round-trip-witness/v1",
    stage: "ADR-RESOLVER-030 step 2 / l9-pr-repair ADR-002 stage 2",
    scope: "isolated synthetic workspace; ephemeral keys; no remote effect",
    revisions: {resolver: $resolver, pr_repair: $prrepair},
    sha256: {request: $request, observation: $observation, proposal: $proposal,
             remediation_plan: $plan, incident_candidates: $candidates},
    delegation_terminal_state: $state,
    p3: "re-entered; validation rejected and rolled back; a plan with expected_contract_ids cannot pass (CONTRACT_DELTA_UNOBSERVED)",
    expected_contract_ids: $contracts,
    refused: ["foreign_signature", "edited_after_signing", "wrong_scope", "wrong_head",
              "workspace_moved", "replayed_nonce", "repeated_effective_edit"],
    not_proven: ["validated repair of a contract-linked failure (blocked: SDK-EVAL-API, finding F-2)",
                 "live repair branch, push, CI rerun and terminal clean outcome",
                 "Intelligence durable readback of a repair outcome",
                 "human approval of a real repair",
                 "reviewed shared diagnosis (review admission is human-owned; no active-review register)"]}' >"$OUT/witness-summary.json"
echo "WITNESS PASS: evidence in $OUT"
