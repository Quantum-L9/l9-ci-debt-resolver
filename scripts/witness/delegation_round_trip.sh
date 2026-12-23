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
# sides share; the resolver alone holds the pseudonym and path-token keys.
key() { openssl rand -hex 32; }
export L9_FEEDBACK_PSEUDONYM_KEY; L9_FEEDBACK_PSEUDONYM_KEY=$(key)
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

# 1. Resolver builds the request.
"${RESOLVER[@]}" observe-incident "${evidence_args[@]}" \
  --error-signature "$SIGNATURE" \
  --request-output "$OUT/request.json"
pass "resolver built l9.pr-repair-request/v2 $(jq -r .request_id "$OUT/request.json")"

# 2. l9-pr-repair answers it. The operation names the request's path token, the
#    exact bytes it expects and the evidence the request states; it never sees
#    the path or the evidence itself. Token and evidence hash both come from the
#    request, so nothing the delegate needs is supplied on the side.
operations() { # $1 request, $2 evidence hash to cite
  jq -n --arg token "$(jq -r '.repository_context.allowed_path_tokens[0]' "$1")" \
    --arg file "$FILE_SHA" --arg text "$FRAGMENT_SHA" --arg replacement "$REPLACEMENT"$'\n' \
    --arg evidence "$2" \
    '[{path_token: $token, expected_file_sha256: $file, expected_text_sha256: $text,
       replacement_text: $replacement,
       evidence_id_hashes: [$evidence],
       justification: "replace the rejected legacy default with the accepted value"}]'
}
stated_evidence() { jq -er '.classification.evidence_id_hashes[0]' "$1"; }
operations "$OUT/request.json" "$(stated_evidence "$OUT/request.json")" >"$WORK/operations.json"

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

# 2b. An operation citing evidence the request does not state is never signed.
operations "$OUT/request.json" "$(printf 'another evidence identity' | sha256sum | cut -d' ' -f1)" \
  >"$WORK/uncited-operations.json"
if PR_REPAIR_CALLBACK_KEY=$L9_PR_REPAIR_CALLBACK_KEY "${PR_REPAIR[@]}" propose \
  --request "$OUT/request.json" --rationale "cites other evidence" \
  --operations "$WORK/uncited-operations.json" --remediation-class bounded_source \
  --validation-class original_failure --validation-class targeted_test \
  --validation-class affected_contract --validation-class graph_delta \
  --output "$WORK/uncited.json" >"$WORK/refusal.out" 2>&1; then
  fail "l9-pr-repair signed an operation citing evidence the request does not state"
fi
[ ! -e "$WORK/uncited.json" ] || fail "the refused proposal was written"
pass "refused by l9-pr-repair: evidence the request does not state ($(tail -n1 "$WORK/refusal.out"))"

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
  --request-output "$WORK/second/request.json"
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

# Evidence: digests of every exchanged document and the exact revisions.
digest() { sha256sum "$1" | cut -d' ' -f1; }
jq -n --arg resolver "${RESOLVER_REVISION:-unknown}" --arg prrepair "${PR_REPAIR_REVISION:-unknown}" \
  --arg request "$(digest "$OUT/request.json")" --arg proposal "$(digest "$OUT/proposal.json")" \
  --arg plan "$(digest "$OUT/plan.json")" \
  --arg state "$(jq -r .terminal_state "$OUT/delegation-record.json")" \
  --argjson contracts "$(jq -c .expected_contract_ids "$OUT/plan.json")" \
  '{schema: "l9.resolver-delegation-round-trip-witness/v1",
    stage: "ADR-RESOLVER-030 step 2 / l9-pr-repair ADR-002 stage 2",
    scope: "isolated synthetic workspace; ephemeral keys; no remote effect",
    revisions: {resolver: $resolver, pr_repair: $prrepair},
    sha256: {request: $request, proposal: $proposal,
             remediation_plan: $plan},
    delegation_terminal_state: $state,
    p3: "re-entered; validation rejected and rolled back; a plan with expected_contract_ids cannot pass (CONTRACT_DELTA_UNOBSERVED)",
    expected_contract_ids: $contracts,
    evidence_identity: "read from the request (l9.pr-repair-request/v2); nothing supplied on the side",
    refused: ["unstated_evidence", "foreign_signature", "edited_after_signing", "wrong_scope",
              "wrong_head", "workspace_moved", "replayed_nonce", "repeated_effective_edit"],
    not_proven: ["validated repair of a contract-linked failure (blocked: SDK-EVAL-API, finding F-2)",
                 "live repair branch, push, CI rerun and terminal clean outcome",
                 "Intelligence durable readback of a repair outcome",
                 "human approval of a real repair"]}' >"$OUT/witness-summary.json"
echo "WITNESS PASS: evidence in $OUT"
