#!/usr/bin/env bash
# Run the tests of one source (MNT-08).
# Usage: scripts/tests_for_source.sh <SRC-ID> [site]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SOURCE="${1:?usage: tests_for_source.sh <SRC-ID> [site]}"
SITE="${2:-usa-compliance.localhost}"
BENCH="$(cd "$HERE/../../.." && pwd)"
MODULES="$(python3 -I "$HERE/artifacts.py" "$SOURCE" --tests-only)"
if [ -z "$MODULES" ]; then
	echo "TESTS $SOURCE FAIL: no test carries @source(\"$SOURCE\")"
	exit 1
fi
FAILED=0
LOG="$(mktemp)"
cd "$BENCH"
for MODULE in $MODULES; do
	if bench --site "$SITE" run-tests --app usa_compliance --module "$MODULE" >"$LOG" 2>&1 && grep -q "^Ran [1-9]" "$LOG" && ! grep -q "skipped=" "$LOG"; then
		echo "PASS $MODULE"
	else
		echo "FAIL $MODULE"; tail -20 "$LOG"; FAILED=$((FAILED + 1))
	fi
done
rm -f "$LOG"
if [ "$FAILED" -eq 0 ]; then echo "TESTS $SOURCE PASS"; else echo "TESTS $SOURCE FAIL: $FAILED modules failed"; exit 1; fi
