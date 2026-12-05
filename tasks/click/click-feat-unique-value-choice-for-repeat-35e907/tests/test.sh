#!/bin/bash
# Verifier. Runs in a FRESH container (Harbor verifier.environment_mode = "separate"): the agent's
# library-source changes arrive as /tmp/agent.patch (collected from the agent's container) and are applied
# to a pristine checkout, so nothing else the agent did can influence grading. Then restores the full
# test tree (original tests + new feature tests), runs the repository's own test runner, and scores:
#   any regression (pass_to_pass) test fails -> reward 0.0
#   otherwise -> share of feature (fail_to_pass) tests that pass (1.0 = all)
# No reward file is written if the runner produced no report (environment crash -> null reward).
set -u
TESTS_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /logs/verifier
cd /repo
if [ -s /tmp/agent.patch ]; then
  if ! git apply --whitespace=nowarn /tmp/agent.patch; then
    echo "the submission's patch does not apply to the base commit" > /logs/verifier/pytest.log
    echo 0.0 > /logs/verifier/reward.txt
    echo '{"reward": 0.0, "fail_to_pass_rate": 0.0, "pass_to_pass_failures": 0}' > /logs/verifier/reward.json
    exit 0
  fi
fi
rm -rf "/repo/tests" && mkdir -p "$(dirname "/repo/tests")" && cp -a "$TESTS_DIR/suite/tests" "/repo/tests"
python -m pytest tests -m 'not stress' -q --tb=short -p no:cacheprovider --continue-on-collection-errors \
  --json-report --json-report-file=/logs/verifier/report.json \
  --json-report-omit log --json-report-omit streams \
  --json-report-omit warnings --json-report-omit keywords > /logs/verifier/pytest.log 2>&1
python "$TESTS_DIR/evaluate.py" /logs/verifier/report.json "$TESTS_DIR/fail_to_pass.json" \
  "$TESTS_DIR/pass_to_pass.json" /logs/verifier
