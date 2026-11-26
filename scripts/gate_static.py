"""Gate checks 3, 4, 5 and 8: pre-commit and ruff, semgrep, the source check, the readiness check.

For the app, each check covers the whole of each changed file. For a core app, pre-commit runs with
the core repository's own pinned tools, and a semgrep finding counts only on a line the build
changed: frappe-app-dev says to fix findings on changed lines and to report older ones.
"""

import json
import os
import re
import subprocess

from gate_common import BENCH, REPO, TOOLS, changed_files, core_repo, git_lines, run, tail

SEMGREP_RULES = (
	os.path.join(TOOLS, "semgrep-rules", "rules"),
	os.path.join(TOOLS, "python-lang-correctness.yml"),
)


def repos_and_files(phase):
	"""(repo, files, base): the app (base None) and each core app of the phase."""
	out = [(REPO, changed_files(REPO, phase.get("base", "ALL")), None)]
	for entry in phase.get("core", []):
		repo, base = core_repo(entry["app"]), entry.get("base", "develop")
		out.append((repo, changed_files(repo, base), base))
	return out


def check_static(check, phase):
	count, problems = 0, []
	for repo, files, base in repos_and_files(phase):
		name = os.path.basename(repo)
		if not files:
			problems.append(f"no changed file in {name}")
			continue
		count += len(files)
		code, out = run(["pre-commit", "run", "--files", *files], cwd=repo, timeout=1800)
		if code != 0:
			problems.append(f"pre-commit in {name}")
			check.failure += f"\n--- pre-commit {repo}\n{tail(out, 60)}"
		py = [f for f in files if f.endswith(".py")]
		if base is None and py:
			for label, cmd in (("ruff", ["ruff", "check"]), ("ruff format", ["ruff", "format", "--check"])):
				if (result := run([*cmd, *py], cwd=repo))[0] != 0:
					problems.append(f"{label} in {name}")
					check.failure += f"\n--- {label} {repo}\n{tail(result[1], 40)}"
	if problems:
		check.result = "FAIL"
		check.detail = ", ".join(problems)
	else:
		check.detail = f"{count} files"


def semgrep_ignored(repo):
	path = os.path.join(repo, ".semgrepignore")
	if not os.path.exists(path):
		return ()
	with open(path) as fh:
		return tuple(line.strip().lstrip("/") for line in fh if line.strip() and not line.startswith("#"))


def check_semgrep(check, phase):
	missing = [rules for rules in SEMGREP_RULES if not os.path.exists(rules)]
	if missing:
		check.fail(f"rule set {missing[0]} is missing")
		return
	count, problems, older = 0, 0, 0
	for repo, files, base in repos_and_files(phase):
		ignored = semgrep_ignored(repo)
		files = [f for f in files if f.endswith((".py", ".js")) and not f.startswith(ignored)]
		if not files:
			continue
		count += len(files)
		results = semgrep_results(repo, files)
		if base is not None:
			lines = {f: changed_lines(repo, base, f) for f in files}
			new = [r for r in results if r.get("start", {}).get("line") in lines.get(r.get("path"), set())]
			older += len(results) - len(new)
			results = new
		problems += len(results)
		for r in results[:20]:
			where = f"{os.path.basename(repo)}/{r.get('path')}:{r.get('start', {}).get('line')}"
			check.failure += f"\n{where}: {r['extra'].get('message', '')[:200]}"
	if problems:
		check.result = "FAIL"
		check.detail = f"{problems} findings"
	else:
		check.detail = f"{count} files, 0 findings on changed lines, {older} older findings in core files"


def changed_lines(repo, base, path):
	"""Line numbers of `path` that differ from `base`. Each line of a new file counts."""
	at_base = subprocess.run(["git", "cat-file", "-e", f"{base}:{path}"], cwd=repo, capture_output=True)
	if at_base.returncode != 0:
		with open(os.path.join(repo, path)) as fh:
			return set(range(1, len(fh.readlines()) + 1))
	lines = set()
	for line in git_lines(repo, "diff", "-U0", base, "--", path):
		m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
		if m:
			start, length = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
			lines.update(range(start, start + length))
	return lines


def semgrep_results(repo, files):
	"""Findings and errors of semgrep. A parse error or an odd exit code is a finding."""
	cmd = ["semgrep", "--metrics=off", "--error", "--quiet", "--json"]
	for rules in SEMGREP_RULES:
		cmd += ["--config", rules]
	code, out = run([*cmd, *files], cwd=repo, timeout=1800)
	try:
		report = json.loads(out[out.index("{") :])
	except ValueError, json.JSONDecodeError:
		return [{"path": "?", "extra": {"message": tail(out, 10)}}]
	results = report.get("results", [])
	results += [
		{"path": e.get("path", "?"), "extra": {"message": "semgrep error: " + str(e.get("message", e))}}
		for e in report.get("errors", [])
	]
	if code not in (0, 1) and not results:
		results = [{"path": "?", "extra": {"message": f"semgrep exit code {code}: {tail(out, 10)}"}}]
	return results


def check_script(check, args):
	proc = subprocess.run(
		[os.path.join(BENCH, "env", "bin", "python"), *args], cwd=REPO, capture_output=True, text=True
	)
	last = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
	if proc.returncode != 0:
		check.fail(last, proc.stdout + proc.stderr)
	else:
		check.detail = last
