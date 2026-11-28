"""MNT-13: the self-check. It builds the sample outputs of the app and compares them with the
current data files and the golden files:

- the golden files (IRIS CSV, NACHA, Positive Pay, check MICR line, NAUPA file): the golden test of
  each golden file of scripts/phases.yaml runs in one transaction that is always rolled back (its sample
  company and documents never stay on the site);
- a MACRS schedule: a 7-year asset on the half-year convention gives the rates of Table A-1 of the
  stored data;
- the data files: each one loads and each row has a source tag.

Run: `bench --site <site> usa-compliance-self-check [--force]`. The golden part runs only the golden
tests of each module, and only on a site with allow_tests (or with --force). Their writes are
rolled back (only the commits of frappe.db are held back: a statement that commits by itself is
not) and it calls no outside service (HTTP, sockets to other hosts and SMTP are refused).
"""

import json
import os
import socket
import unittest
from unittest.mock import patch

import frappe
from frappe.utils import flt

from usa_compliance.sources import DATA_PATH, load_data

APP_ROOT = os.path.dirname(frappe.get_app_path("usa_compliance"))
# The sample asset of the MACRS check (not a tax value) and the length of a failure text
SAMPLE_COST = 10**4
TAIL = 2 * 10**3


def golden_entries() -> list[dict]:
	import yaml

	# A file of the app itself (no user input in the path)
	with open(os.path.join(APP_ROOT, "scripts", "phases.yaml")) as fh:  # nosemgrep
		config = yaml.safe_load(fh)
	out = []
	for phase in config["phases"].values():
		out += phase.get("golden") or []
	return out


def golden_tests(module: str, files: list[str]) -> unittest.TestSuite:
	"""The tests of the module that build a golden file: a test whose code names the file or the
	golden file of the module. The other tests of the module do not run on a live site."""
	import inspect

	stems = [os.path.splitext(os.path.basename(f))[0] for f in files]
	suite = unittest.TestSuite()

	def flat(tests):
		for test in tests:
			if isinstance(test, unittest.TestSuite):
				yield from flat(test)
			else:
				yield test

	for test in flat(unittest.defaultTestLoader.loadTestsFromName(module)):
		method = getattr(test, getattr(test, "_testMethodName", ""), None)
		try:
			source = inspect.getsource(method) if method else ""
		except (OSError, TypeError):
			source = ""
		if any(stem in source for stem in stems) or "golden" in source.lower():
			suite.addTest(test)
	return suite


def no_network(*args, **kwargs):
	raise RuntimeError("the self-check calls no outside service")


def site_hosts() -> set:
	"""The hosts of the site's own services: loopback, the database and Redis."""
	from urllib.parse import urlsplit

	hosts = {"localhost", "127.0.0.1", "::1", frappe.conf.get("db_host") or "localhost"}
	for key in ("redis_cache", "redis_queue", "redis_socketio"):
		if frappe.conf.get(key):
			hosts.add(urlsplit(frappe.conf.get(key)).hostname)
	return hosts - {None}


def local_only(address, *args, **kwargs):
	"""A connection to the database, Redis or loopback is allowed; any other host is not."""
	host = address[0] if isinstance(address, tuple) else address
	if host not in site_hosts():
		no_network()
	return REAL_CONNECTION(address, *args, **kwargs)


REAL_CONNECTION = socket.create_connection


def run_module(module: str, files: list[str] | None = None) -> tuple[bool, str]:
	"""Run the golden tests of one test module in a transaction that is rolled back, as in a test
	run (frappe.in_test), with no outside call."""
	import io

	suite = (
		golden_tests(module, files or [])
		if files is not None
		else (unittest.defaultTestLoader.loadTestsFromName(module))
	)
	if not suite.countTestCases():
		return False, f"no golden test in {module}"
	stream = io.StringIO()
	in_test, flags = frappe.in_test, frappe.flags.in_test
	frappe.in_test = frappe.flags.in_test = True
	try:
		with (
			patch.object(frappe.db, "commit"),
			patch("requests.Session.request", side_effect=no_network),
			patch("socket.create_connection", side_effect=local_only),
			patch("smtplib.SMTP", side_effect=no_network),
			patch("smtplib.SMTP_SSL", side_effect=no_network),
		):
			result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
	finally:
		frappe.db.rollback()
		frappe.in_test, frappe.flags.in_test = in_test, flags
	return result.wasSuccessful(), stream.getvalue()[-TAIL:]


def check_golden() -> list[dict]:
	out, modules = [], {}
	for entry in golden_entries():
		path = os.path.join(APP_ROOT, "usa_compliance", "tests", "golden", entry["file"])
		if not os.path.exists(path):
			out.append(
				{"check": f"golden {entry['file']}", "ok": False, "detail": "the golden file is missing"}
			)
			continue
		modules.setdefault(entry["test_module"], []).append(entry["file"])
	for module, files in modules.items():
		ok, detail = run_module(module, files)
		out.append({"check": f"golden test {module}", "ok": ok, "detail": "" if ok else detail})
	return out


def check_macrs() -> dict:
	from usa_compliance.us_tax_depreciation import macrs

	table = next(
		t
		for t in load_data("macrs_tables")["tables"]["percentage_tables"]
		if t["table"] == "A-1" and t["recovery_period"] == 7
	)
	asset = frappe._dict(
		name="_self_check",
		asset_name="_self_check",
		company=None,
		purchase_date="2031-03-15",
		available_for_use_date="2031-03-15",
		net_purchase_amount=SAMPLE_COST,
		us_macrs_class="7-year",
		us_bonus_option="Elect out",
		us_business_use=100,
	)
	with (
		patch.object(
			macrs,
			"tax_year_of",
			lambda company, date: (
				frappe.utils.getdate(date).year,
				frappe.utils.getdate(f"{frappe.utils.getdate(date).year}-01-01"),
				frappe.utils.getdate(f"{frappe.utils.getdate(date).year}-12-31"),
			),
		),
		patch.object(
			macrs,
			"tax_year_bounds",
			lambda company, year: (
				frappe.utils.getdate(f"{year}-01-01"),
				frappe.utils.getdate(f"{year}-12-31"),
			),
		),
	):
		rows = macrs.schedule(None, asset, None, [asset])
	expected = [flt(SAMPLE_COST * r / 100, 2) for r in table["rates"]]
	got = [r["total"] for r in rows]
	return {
		"check": "MACRS 7-year half-year (Table A-1)",
		"ok": got == expected,
		"detail": "" if got == expected else f"{got} != {expected}",
	}


def check_data_files() -> dict:
	problems = []
	for name in sorted(os.listdir(DATA_PATH)):
		if not name.endswith(".json"):
			continue
		try:
			# A file of the app itself (no user input in the path)
			with open(os.path.join(DATA_PATH, name)) as fh:  # nosemgrep
				data = json.load(fh)
		except ValueError as e:
			problems.append(f"{name}: {e}")
			continue
		if not isinstance(data, dict):
			problems.append(f"{name}: the file is not an object")
			continue
		if not isinstance(data.get("rows"), list) and not isinstance(data.get("tables"), dict):
			if name != "source_citations.json":
				problems.append(f"{name}: no rows and no tables")
			continue
		rows = list(data.get("rows") or [])
		for table in (data.get("tables") or {}).values():
			if not isinstance(table, list):
				problems.append(f"{name}: a table is not a list of rows")
				continue
			rows += table
		not_rows = [i for i, r in enumerate(rows) if not isinstance(r, dict)]
		if not_rows:
			problems.append(f"{name}: rows that are not objects: {not_rows[:5]}")
		untagged = [i for i, r in enumerate(rows) if isinstance(r, dict) and not r.get("source")]
		if untagged and name != "source_citations.json":
			problems.append(f"{name}: rows without a source tag: {untagged[:5]}")
	return {
		"check": "data files load and cite their source",
		"ok": not problems,
		"detail": "; ".join(problems),
	}


def safe(check, name: str) -> list[dict]:
	"""A check that stops with an error is a failed check, not a stopped self-check."""
	try:
		result = check()
	except Exception as e:
		return [{"check": name, "ok": False, "detail": f"{type(e).__name__}: {e}"}]
	return result if isinstance(result, list) else [result]


def run(force: bool = False) -> dict:
	"""The golden part runs test code: only on a site that allows tests, or with force."""
	results = safe(check_data_files, "data files") + safe(check_macrs, "MACRS")
	if force or frappe.conf.get("allow_tests"):
		results += safe(check_golden, "golden files")
	else:
		results.append(
			{
				"check": "golden files",
				"ok": True,
				"skipped": True,
				"detail": "skipped: the site does not allow tests (allow_tests). With --force the samples are built in a rolled-back transaction, which holds row locks while it runs: use it with the scheduler paused",
			}
		)
	return {"ok": all(r["ok"] for r in results), "results": results}
