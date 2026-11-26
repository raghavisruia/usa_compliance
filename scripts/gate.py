"""The gate of each phase (spec section 0.3). Usage: scripts/gate.sh P<NN> | ALL

Checks, one output line each:
  1 tests of the phase modules        5 source check
  2 tests of the changed core modules 6 UI check of the phase screens
  3 pre-commit and ruff               7 golden-file comparisons
  4 semgrep                           8 maintenance readiness
An item that waits for an owner step of spec section 15 prints BLOCKED:<step> and does not fail.
The gate writes gate-report.json (MNT-09). The last line is "GATE <phase> PASS" or
"GATE <phase> FAIL: <count> checks failed".
"""

import json
import os
import sys
import time
from datetime import UTC, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gate_common import ALLOWED_STEPS, CONFIG, REPO, REPORTS, Check
from gate_static import check_script, check_semgrep, check_static
from gate_tests import check_core_tests, check_golden, check_tests, phase_test_modules
from gate_ui import check_ui

CHECK_NAMES = (
	"phase tests",
	"core tests",
	"pre-commit and ruff",
	"semgrep",
	"source check",
	"UI check",
	"golden files",
	"maintenance readiness",
)


def main():
	target = sys.argv[1] if len(sys.argv) > 1 else ""
	phases = CONFIG["phases"]
	if target == "ALL":
		reports = [gate(p) for p in phases]
		failed = [r["phase"] for r in reports if r["result"] == "FAIL"]
		write_report({"phase": "ALL", "phases": reports, "result": "FAIL" if failed else "PASS"}, "ALL")
		print(
			f"GATE ALL FAIL: {len(failed)} phases failed ({', '.join(failed)})" if failed else "GATE ALL PASS"
		)
		return 1 if failed else 0
	if target not in phases:
		print(f"usage: gate.sh P<NN>|ALL (phases: {', '.join(phases)})")
		return 2
	report = gate(target)
	write_report(report, target)
	return 1 if report["result"] == "FAIL" else 0


def gate(phase_name):
	phase = CONFIG["phases"][phase_name]
	print(f"== GATE {phase_name}: {phase['title']}")
	checks = [Check(number, name) for number, name in enumerate(CHECK_NAMES, 1)]
	blocked = []
	steps = [
		lambda c: check_tests(c, phase_test_modules(phase_name)),
		lambda c: check_core_tests(c, phase.get("core", []), phase_name),
		lambda c: check_static(c, phase),
		lambda c: check_semgrep(c, phase),
		lambda c: check_script(c, ["scripts/check_sources.py"]),
		lambda c: check_ui(c, phase_name, phase),
		lambda c: blocked.extend(check_golden(c, phase) or []),
		lambda c: check_script(c, ["scripts/check_readiness.py", ",".join(phase.get("sources", []))]),
	]
	for check, step in zip(checks, steps, strict=True):
		started = time.time()
		try:
			step(check)
		except Exception as e:
			check.fail(f"{type(e).__name__}: {e}")
		check.seconds = round(time.time() - started, 1)
		print(check.line(), flush=True)
	try:
		checks += extra_checks(phase, blocked)
	except Exception as e:
		c = Check(9, "blocked items and test modules")
		c.fail(f"{type(e).__name__}: {e}")
		checks.append(c)
		print(c.line())
	failed = [c for c in checks if c.result == "FAIL"]
	for c in failed:
		if c.failure and c.failure != c.detail:
			print(f"--- failure of check {c.number}:{c.failure[:6000]}")
	for b in blocked:
		print(f"BLOCKED:{b['step']} {b['requirement']}: {b['what']}")
	if blocked:
		steps_used = sorted({b["step"] for b in blocked})
		print(f"BLOCKED: {len(blocked)} items wait for owner steps {', '.join(steps_used)} (spec section 15)")
	print(
		f"GATE {phase_name} FAIL: {len(failed)} checks failed" if failed else f"GATE {phase_name} PASS",
		flush=True,
	)
	return {
		"phase": phase_name,
		"ran_at": datetime.now(UTC).isoformat(timespec="seconds"),
		"checks": [c.as_dict() for c in checks],
		"blocked": blocked,
		"result": "FAIL" if failed else "PASS",
	}


def extra_checks(phase, blocked):
	"""Check 9: the blocked items name only allowed owner steps, and each test module is in a phase."""
	out = []
	blocked.extend(phase.get("blocked", []))
	wrong = [b["requirement"] for b in blocked if b["step"] not in ALLOWED_STEPS]
	if wrong:
		c = Check(9, "blocked items")
		c.fail(f"not an allowed owner step: {', '.join(wrong)}")
		out.append(c)
	unlisted = unlisted_test_modules()
	if unlisted:
		c = Check(10, "test modules in no phase")
		c.fail(", ".join(unlisted))
		out.append(c)
	for c in out:
		print(c.line())
	return out


def unlisted_test_modules():
	"""Test modules of the app that no phase runs."""
	listed = {m for p in CONFIG["phases"].values() for m in p.get("test_modules", [])}
	listed |= {g["test_module"] for p in CONFIG["phases"].values() for g in p.get("golden", [])}
	found = []
	for root, dirs, files in os.walk(os.path.join(REPO, "usa_compliance")):
		dirs[:] = [d for d in dirs if d not in ("node_modules", "__pycache__")]
		for name in files:
			if name.startswith("test_") and name.endswith(".py"):
				module = os.path.relpath(os.path.join(root, name), REPO)[:-3].replace(os.sep, ".")
				if module not in listed:
					found.append(module)
	return sorted(found)


def write_report(report, name):
	with open(os.path.join(REPO, "gate-report.json"), "w") as fh:
		json.dump(report, fh, indent=1)
	os.makedirs(os.path.join(REPORTS, "gate"), exist_ok=True)
	with open(os.path.join(REPORTS, "gate", f"{name}.json"), "w") as fh:
		json.dump(report, fh, indent=1)


if __name__ == "__main__":
	sys.exit(main())
