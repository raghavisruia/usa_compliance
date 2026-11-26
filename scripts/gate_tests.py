"""Gate checks 1, 2 and 7: the tests of the phase, of the changed core modules, and the golden files."""

import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from core_tests import base_test_ids, is_test_file, test_file_problems, uncovered_files
from gate_common import CONFIG, CORE_BRANCH, REPO, SITE, changed_files, core_repo, git_lines, run, tail

CORE_APPS = ("frappe", "erpnext")


def phase_test_modules(phase_name):
	"""The test modules of the phase and of the phases it depends on (`depends_on`), in order."""
	from gate_common import CONFIG

	modules, seen = [], set()

	def add(name):
		phase = CONFIG["phases"][name]
		for dependency in phase.get("depends_on", []):
			if dependency not in seen:
				seen.add(dependency)
				add(dependency)
		modules.extend(m for m in phase.get("test_modules", []) if m not in modules)

	add(phase_name)
	return modules


def check_tests(check, modules, app="usa_compliance"):
	if not modules:
		check.fail("the phase lists no test module")
		return
	total, skipped, failed = 0, 0, []
	for module in modules:
		ok, counts, out = run_test_module(app, module)
		total += counts["tests"]
		skipped += counts["skipped"]
		if not ok:
			failed.append(module)
			check.failure += f"\n--- {module}\n{tail(out, 40)}"
	if failed:
		check.result = "FAIL"
		check.detail = f"{len(failed)} of {len(modules)} modules failed: {', '.join(failed)}"
	else:
		check.detail = f"{total} tests in {len(modules)} modules, {skipped} skipped"


def check_core_tests(check, core, phase_name):
	"""Tests of the changed core modules. Each changed core source file must be covered by a phase
	of the map, also when this phase lists no core change."""
	uncovered = uncovered_core_files(phase_name)
	if not core:
		if uncovered:
			check.fail("; ".join(uncovered))
		else:
			check.detail = f"the phase changes no core module; {core_state()}"
		return
	total, failed, known = 0, list(uncovered), 0
	for entry in core:
		app = entry["app"]
		repo = core_repo(app)
		branch = git_lines(repo, "branch", "--show-current")
		if branch != [CORE_BRANCH]:
			failed.append(f"{app} is on {branch}, not {CORE_BRANCH}")
			continue
		failed += core_change_problems(repo, entry, ui_screens_of(phase_name))
		known_failures = entry.get("known_base_failures", []) + entry.get("known_base_skips", [])
		known += len(known_failures)
		expected = base_tests_of_changed_files(repo, entry)
		for module in entry.get("test_modules", []):
			ok, counts, out, passed = run_test_module(app, module, known_failures, with_passed=True)
			total += counts["tests"]
			if not ok:
				failed.append(module)
				check.failure += f"\n--- {module}\n{tail(out, 40)}"
			for test_id in sorted(expected.pop(module, set()) - passed - set(known_failures)):
				failed.append(f"{module}: base test {test_id} did not run and pass")
		failed += [
			f"{module}: a changed test file whose module is not in test_modules" for module in expected
		]
	if failed:
		check.result = "FAIL"
		check.detail = "; ".join(failed)
	else:
		modules = sum(len(e.get("test_modules", [])) for e in core)
		check.detail = f"{total} tests in {modules} core modules, {known} known base failures"


def base_tests_of_changed_files(repo, entry):
	"""{test module: base test IDs} of each changed existing test file of a core app. A test file
	that the phase retires (`retired_tests`, a spec core change) has no base tests to keep."""
	base = entry.get("base", "develop")
	retired = retired_tests_of(entry["app"])
	out = {}
	for line in git_lines(repo, "diff", "--name-status", "--diff-filter=M", base):
		path = line.split("\t")[1]
		if path.endswith(".py") and is_test_file(path) and path not in retired:
			source = subprocess.run(
				["git", "show", f"{base}:{path}"], cwd=repo, capture_output=True, text=True
			).stdout
			ids = base_test_ids(source)
			if ids:
				out[path[: -len(".py")].replace("/", ".")] = ids
	return out


def uncovered_core_files(phase_name):
	"""Changed core source files (since the base of the build) that no phase of the map covers.
	The phase map is the record of each core change, so a core patch outside it fails each gate."""
	from gate_common import CONFIG

	covered = {}
	for phase in CONFIG["phases"].values():
		for entry in phase.get("core", []):
			covered.setdefault(entry["app"], set()).update(entry.get("covers", {}))
	problems = []
	for app in CORE_APPS:
		for path in core_changed_paths(core_repo(app), core_base(app)):
			if not is_test_file(path) and path not in covered.get(app, set()):
				problems.append(f"{app}/{path}: changed, but no phase of the map covers it")
	return problems


def core_base(app):
	"""The build base of a core app (`core_base` in phases.yaml; it moves when P08 rebases)."""
	from gate_common import CONFIG

	return CONFIG.get("core_base", {}).get(app, f"gate/core-base-{app}")


def core_changed_paths(repo, base):
	"""Each path changed since `base`: added, changed, renamed or deleted, and untracked. An empty
	__init__.py is left out, because it holds no code, and so is a path of `core_ignore` (DEC-022)."""
	from gate_common import CONFIG

	paths = set(git_lines(repo, "diff", "--name-only", base))
	paths |= set(git_lines(repo, "ls-files", "--others", "--exclude-standard"))
	paths -= set(CONFIG.get("core_ignore", {}).get(os.path.basename(repo), []))
	out = []
	for path in sorted(paths):
		full = os.path.join(repo, path)
		if path.endswith("__init__.py") and os.path.exists(full) and not open(full).read().strip():
			continue
		out.append(path)
	return out


def core_state():
	"""Say whether the core apps are at their base, so a report shows what the tests ran on."""
	changed = []
	for app in CORE_APPS:
		repo = core_repo(app)
		dirty = git_lines(repo, "status", "--porcelain", "--untracked-files=no")
		ahead = git_lines(repo, "rev-list", "--count", f"{core_base(app)}..HEAD")
		if dirty or ahead != ["0"]:
			changed.append(app)
	return (
		f"core apps changed by earlier phases: {', '.join(changed)}" if changed else "core apps at their base"
	)


def ui_screens_of(phase_name):
	return [screen["name"] for screen in CONFIG["phases"][phase_name].get("ui", [])]


# {app: {test path: reason}} of all phases, filled by merged_core_map.
RETIRED = {}


def retired_tests_of(app):
	merged_core_map(app)
	return RETIRED.get(app, {})


def merged_core_map(app):
	"""The covers, test modules and UI screens of all phases for one core app. A core file that an
	earlier phase changed stays changed against the base, and its cover is in that phase."""
	covers, modules, screens = {}, set(), set()
	for phase_name, phase in CONFIG["phases"].items():
		for entry in phase.get("core", []):
			if entry["app"] != app:
				continue
			# Retired tests of any phase stay retired against the base, like the covers.
			entry_retired = entry.get("retired_tests", {})
			RETIRED.setdefault(app, {}).update(entry_retired)
			for path, cover in entry.get("covers", {}).items():
				covers.setdefault(path, []).extend(c for c in cover if c not in covers.get(path, []))
			modules.update(entry.get("test_modules", []))
			screens.update(ui_screens_of(phase_name))
	return covers, modules, screens


def core_change_problems(repo, entry, ui_screens=()):
	"""Changed existing core tests, and changed core files that no listed test module covers."""
	base = entry.get("base", "develop")

	def read_old(path):
		proc = subprocess.run(["git", "show", f"{base}:{path}"], cwd=repo, capture_output=True, text=True)
		return proc.stdout

	def read_new(path):
		with open(os.path.join(repo, path)) as fh:
			return fh.read()

	name_status = git_lines(repo, "diff", "-M", "--name-status", base)
	problems = test_file_problems(name_status, read_old, read_new, retired_tests_of(entry["app"]))
	if not entry.get("test_modules"):
		problems.append(f"{entry['app']}: the phase lists no core test module")
	covers, modules, screens = merged_core_map(entry["app"])
	problems += uncovered_files(
		core_changed_paths(repo, base), covers, sorted(modules), sorted(screens | set(ui_screens))
	)
	return problems


def run_test_module(app, module, known_failures=(), with_passed=False):
	"""Run one test module. It passes when it ran tests, none was skipped, and each failure or error
	is named in `known_failures` as "Class.test_name" (a test that fails on the base branch too)."""
	with tempfile.NamedTemporaryFile(suffix=".xml", delete=False) as tmp:
		xml_path = tmp.name
	cmd = ["bench", "--site", SITE, "run-tests", "--app", app, "--module", module]
	code, out = run([*cmd, "--junit-xml-output", xml_path])
	try:
		with open(xml_path) as fh:
			counts, failing, passed, skipped = parse_junit(fh.read())
	except (ET.ParseError, FileNotFoundError) as e:
		counts, failing, passed, skipped = (
			{"tests": 0, "failures": 0, "errors": 0, "skipped": 0},
			set(),
			set(),
			set(),
		)
		out += f"\nThe gate could not read the test results: {e}"
	finally:
		if os.path.exists(xml_path):
			os.unlink(xml_path)
	unexpected = (failing | skipped) - set(known_failures)
	ok = counts["tests"] > 0 and not unexpected
	ok = ok and (code == 0 or (failing and not unexpected))
	return (ok, counts, out, passed) if with_passed else (ok, counts, out)


def provisional_step(path):
	"""The owner step of a golden file built from a provisional input: "" when the sidecar says
	PROVISIONAL with no step, None when the file is final."""
	import re

	sidecar = path + ".source.md"
	if not os.path.exists(sidecar):
		return None
	with open(sidecar) as fh:
		text = fh.read()
	if "PROVISIONAL" not in text:
		return None
	m = re.search(r"Step:\s*(X\d+)", text)
	return m.group(1) if m else ""


def check_golden(check, phase):
	"""Each golden file exists and its test passes. A file that waits for an owner step is BLOCKED
	when it is missing, and is a provisional file when present (its sidecar says PROVISIONAL)."""
	golden = phase.get("golden", [])
	if not golden:
		check.detail = "the phase has no golden file"
		return []
	problems, blocked, passed = [], [], 0
	for g in golden:
		path = os.path.join(REPO, "usa_compliance", "tests", "golden", g["file"])
		if not os.path.exists(path):
			if g.get("step"):
				blocked.append(
					{"requirement": g["file"], "step": g["step"], "what": "golden file waits for the source"}
				)
			else:
				problems.append(f"{g['file']} does not exist")
			continue
		ok, _counts, out = run_test_module("usa_compliance", g["test_module"])
		if not ok:
			problems.append(f"{g['file']}: {g['test_module']} failed")
			check.failure += f"\n--- {g['test_module']}\n{tail(out, 30)}"
		else:
			passed += 1
		step = provisional_step(path)
		if step:
			blocked.append({"requirement": g["file"], "step": step, "what": "provisional golden file"})
		elif step is not None:
			problems.append(f"{g['file']}: the sidecar says PROVISIONAL but names no step (Step: X<n>)")
	if problems:
		check.result = "FAIL"
		check.detail = "; ".join(problems)
	else:
		check.detail = f"{passed} golden files match" + (f", {len(blocked)} BLOCKED" if blocked else "")
	return blocked


# xmlrunner starts each document with this header; test output inside CDATA may hold "<?xml" too.
JUNIT_HEADER = re.compile(r'(?=<\?xml version="1\.0" encoding="UTF-8"\?>\s*<testsuites)')


def parse_junit(text):
	"""Counts, failing and passed test IDs of a junit file. Frappe writes one XML document for each
	test category (unit, integration) into the same file, so each document is parsed on its own."""
	counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
	failing, passed, skipped = set(), set(), set()
	documents = [part for part in JUNIT_HEADER.split(text) if part.strip()]
	for document in documents:
		root = ET.fromstring(document)
		for suite in [root] if root.tag == "testsuite" else root.iter("testsuite"):
			for key in counts:
				counts[key] += int(suite.get(key, 0))
			for case in suite.findall("testcase"):
				test_id = f"{case.get('classname', '').split('.')[-1]}.{case.get('name')}"
				if case.find("failure") is not None or case.find("error") is not None:
					failing.add(test_id)
				elif case.find("skipped") is not None:
					skipped.add(test_id)
				else:
					passed.add(test_id)
	return counts, failing, passed, skipped
