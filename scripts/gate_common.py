"""Paths, configuration and helpers shared by the gate scripts (spec section 0.3)."""

import os
import subprocess

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BENCH = os.path.dirname(os.path.dirname(REPO))
REPORTS = os.path.join(BENCH, "phase-reports-usa")
TOOLS = os.path.join(BENCH, ".tools")
CORE_BRANCH = "feat/us-accounting"
# The owner steps of spec section 15 that the goal allows as BLOCKED (DEC-017).
ALLOWED_STEPS = {"X1", "X2", "X3", "X4", "X5", "X6", "X8", "X10", "X12"}

with open(os.path.join(HERE, "phases.yaml")) as fh:
	CONFIG = yaml.safe_load(fh)
SITE = CONFIG["site"]


class Check:
	def __init__(self, number, name):
		self.number = number
		self.name = name
		self.result = "PASS"
		self.detail = ""
		self.failure = ""
		self.seconds = 0

	def fail(self, detail, failure=""):
		self.result = "FAIL"
		self.detail = detail
		self.failure = failure or detail

	def line(self):
		return f"CHECK {self.number} {self.name}: {self.result}" + (
			f" ({self.detail})" if self.detail else ""
		)

	def as_dict(self):
		keys = ("number", "name", "result", "detail", "failure", "seconds")
		return {key: getattr(self, key) for key in keys}


class GitError(Exception):
	pass


def run(cmd, cwd=BENCH, timeout=3600, env=None):
	proc = subprocess.run(
		cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})}
	)
	return proc.returncode, proc.stdout + proc.stderr


def tail(text, n=25):
	return "\n".join(text.strip().splitlines()[-n:])


def git_lines(repo, *args):
	proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)
	if proc.returncode != 0:
		raise GitError(f"git {' '.join(args)} failed in {repo}: {proc.stderr.strip()}")
	return [line for line in proc.stdout.splitlines() if line.strip()]


def changed_files(repo, base):
	"""Files of the phase: changed since `base`, plus untracked files. "ALL": every file."""
	files = set(git_lines(repo, "ls-files", "--others", "--exclude-standard"))
	if base == "ALL":
		files.update(git_lines(repo, "ls-files"))
	else:
		git_lines(repo, "rev-parse", "--verify", base)
		files.update(git_lines(repo, "diff", "--name-only", "--diff-filter=ACMR", base))
	return sorted(f for f in files if os.path.isfile(os.path.join(repo, f)))


def core_repo(app):
	return os.path.join(BENCH, "apps", app)
