"""P13 (MNT-10 to MNT-14): release rules, the "Tax data updated" notice, canary counters, the docs
built from the data, and the self-check. The tests make their own change records and settings."""

import importlib.util
import os
import tempfile
from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from usa_compliance.maintenance import canary, data_notice

APP_ROOT = os.path.dirname(frappe.get_app_path("usa_compliance"))


def script(name: str):
	spec = importlib.util.spec_from_file_location(name, os.path.join(APP_ROOT, "scripts", f"{name}.py"))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


RECORD = """# CHG-2027-0001: Form 1099-NEC (Rev. 1-2027)

| Field | Value |
|---|---|
| Source | SRC-IRS-01 |

## User-facing text
The 1099-NEC threshold of tax year 2027 is stored.

## Facts
| key | value |
"""


class TestMaintenance(IntegrationTestCase):
	def setUp(self):
		guard = patch.object(requests.Session, "request", side_effect=AssertionError("no HTTP call in tests"))
		guard.start()
		self.addCleanup(guard.stop)

	def test_release_version_rule_and_changelog(self):
		"""MNT-10: a data-only release is a patch; a code change a minor release."""
		release = script("release")
		self.assertEqual(
			release.next_version(
				"1.4.2", ["usa_compliance/data/tax_year_values.json", "CHANGES/2027/CHG-2027-0001.md"]
			),
			"1.4.3",
		)
		self.assertEqual(
			release.next_version("1.4.2", ["usa_compliance/data/x.json", "usa_compliance/hooks.py"]), "1.5.0"
		)
		with tempfile.TemporaryDirectory() as tmp:
			os.makedirs(os.path.join(tmp, "CHANGES", "2027"))
			with open(os.path.join(tmp, "CHANGES", "2027", "CHG-2027-0001.md"), "w") as fh:
				fh.write(RECORD)
			with patch.object(release, "REPO", tmp):
				text = release.changelog("v1.4.3", ["CHG-2027-0001"])
		self.assertIn("The 1099-NEC threshold of tax year 2027 is stored.", text)
		self.assertTrue(os.path.exists(os.path.join(APP_ROOT, ".github", "workflows", "ci.yml")))

	def test_tax_data_updated_notice(self):
		"""MNT-11: a new change record gives one notice to each Tax Manager, once; a new site shows
		no old record."""
		user = "_test_tax_manager_notice@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "Notice", "roles": [{"role": "Tax Manager"}]}
			).insert(ignore_permissions=True)
		with tempfile.TemporaryDirectory() as tmp:
			os.makedirs(os.path.join(tmp, "2027"))
			data_notice.mark_all_shown(tmp)
			self.assertEqual(data_notice.notify(tmp), [])
			with open(os.path.join(tmp, "2027", "CHG-2027-0001.md"), "w") as fh:
				fh.write(RECORD)
			self.assertEqual(data_notice.notify(tmp), ["CHG-2027-0001"])
			self.assertEqual(data_notice.notify(tmp), [])
		logs = frappe.get_all("Notification Log", {"for_user": user}, ["subject", "email_content"])
		self.assertEqual(len(logs), 1)
		self.assertIn("Form 1099-NEC", logs[0].subject)
		self.assertIn("tax year 2027 is stored", logs[0].email_content)

	def test_canary_counters_need_consent(self):
		"""MNT-12: nothing is sent without the consent; the counters hold no name or amount."""
		settings = frappe.get_single("USA Compliance Settings")
		settings.canary_site, settings.canary_consent, settings.canary_endpoint = (
			1,
			0,
			"https://canary.example.com/usa",
		)
		settings.save()
		with patch.object(canary.requests, "post") as post:
			self.assertIsNone(canary.send_counters())
			post.assert_not_called()
			settings.reload()
			settings.canary_consent = 1
			settings.save()
			post.return_value = MagicMock(text="ok", status_code=200)
			payload = canary.send_counters()
		self.assertEqual(
			set(payload), {"app_version", "data_versions", "failed_calls_last_day", "documents_by_status"}
		)
		self.assertIn("tax_year_values.json", payload["data_versions"])
		body = post.call_args.kwargs["data"]
		self.assertNotIn("_Test", body)
		self.assertTrue(frappe.db.get_single_value("USA Compliance Settings", "canary_last_sent"))
		# The log keeps the host only; a refused answer and a failed connection keep no URL
		log = frappe.get_last_doc("US Service Log", filters={"service": canary.SERVICE})
		self.assertEqual(log.url, "https://canary.example.com")
		with patch.object(canary.requests, "post") as post:
			post.side_effect = requests.ConnectionError("https://canary.example.com/usa?token=secret")
			self.assertIsNone(canary.send_counters())
		log = frappe.get_last_doc("US Service Log", filters={"service": canary.SERVICE})
		self.assertNotIn("token", log.response or "")
		# Only https, and only a System Manager sets the canary fields (permlevel 1)
		settings.reload()
		settings.canary_endpoint = "http://canary.example.com/usa"
		self.assertRaises(frappe.ValidationError, settings.save)
		meta = frappe.get_meta("USA Compliance Settings")
		self.assertTrue(
			all(
				meta.get_field(f).permlevel == 1 for f in ("canary_site", "canary_consent", "canary_endpoint")
			)
		)

	def test_docs_take_their_values_from_the_data(self):
		"""MNT-14: the docs in the repository are the docs built from the data."""
		build = script("build_docs")
		for name, text in build.build().items():
			with open(os.path.join(APP_ROOT, "docs", name)) as fh:
				self.assertEqual(fh.read(), text, name)
		threshold = build.value("1099_threshold:1099-NEC:1a", 2026)
		self.assertIn(build.money(threshold), build.build()["tax-values.md"])

	def test_self_check_parts(self):
		"""MNT-13: the data file and MACRS parts of the self-check."""
		from usa_compliance.maintenance import self_check

		self.assertTrue(self_check.check_data_files()["ok"])
		self.assertTrue(self_check.check_macrs()["ok"])
		self.assertTrue(all(g["file"] and g["test_module"] for g in self_check.golden_entries()))

	def test_self_check_golden_run_is_rolled_back_and_offline(self):
		"""MNT-13: the golden part runs only the golden tests of a module, as a test run, rolls back
		what they write (even after a commit) and refuses an outside call."""
		import sys

		from usa_compliance.maintenance import self_check

		probe = """
import unittest

import frappe
import requests


class T(unittest.TestCase):
	def test_builds_golden_probe(self):
		frappe.get_doc({"doctype": "ToDo", "description": "_self_check_probe"}).insert(ignore_permissions=True)
		frappe.db.commit()
		assert frappe.in_test
		with self.assertRaises(RuntimeError):
			requests.get("https://example.com")

	def test_other(self):
		raise AssertionError("this test must not run")
"""
		with tempfile.TemporaryDirectory() as tmp:
			with open(os.path.join(tmp, "_self_check_probe_module.py"), "w") as fh:
				fh.write(probe)
			sys.path.insert(0, tmp)
			try:
				ok, detail = self_check.run_module("_self_check_probe_module", ["2026/golden_probe.txt"])
			finally:
				sys.path.remove(tmp)
				sys.modules.pop("_self_check_probe_module", None)
		self.assertTrue(ok, detail)
		self.assertFalse(frappe.db.exists("ToDo", {"description": "_self_check_probe"}))
		with patch.dict(frappe.conf, {"allow_tests": False}):
			report = self_check.run()
		golden = [r for r in report["results"] if r["check"] == "golden files"]
		self.assertTrue(golden and golden[0].get("skipped"))

	def test_the_payee_tax_batch_page(self):
		"""UX-03: the tabs partition the profiles by their first open step."""
		from usa_compliance.tests.payee_fixtures import make_supplier
		from usa_compliance.tests.utils import set_area
		from usa_compliance.us_payee_tax import review

		set_area("enable_payee_tax", True)
		names = {}
		for key, values in {
			"missing": {},
			"backup": {
				"form": "W-9",
				"signed_on": "2026-01-05",
				"backup_withholding": 1,
				"backup_withholding_reason": "IRS notice",
			},
			"mismatch": {"form": "W-9", "signed_on": "2026-01-05", "tin_match_status": "Not matched"},
		}.items():
			supplier = make_supplier(f"_Test Review {key}")
			doc = frappe.get_doc(
				{
					"doctype": "Payee Tax Profile",
					"party_type": "Supplier",
					"party": supplier,
					"legal_name": supplier,
					**values,
				}
			)
			doc.flags.ignore_validate = True
			doc.insert(ignore_permissions=True)
			names[key] = doc.name
		data = review.get_payee_tax_review("All")
		state = {r.name: r.state for r in data["rows"]}
		self.assertEqual(
			(state[names["missing"]], state[names["backup"]], state[names["mismatch"]]),
			("Missing form", "Backup withholding", "TIN not matched"),
		)
		# Ready (in SQL) is what no other tab takes, NULL form and TIN match status included
		for key, values in {
			"ready_no_match_status": {"form": "W-9", "signed_on": "2026-01-05"},
			"ready_w8": {"form": "W-8BEN", "signed_on": "2026-01-05", "tin_match_status": "Not matched"},
		}.items():
			supplier = make_supplier(f"_Test Review {key}")
			doc = frappe.get_doc(
				{
					"doctype": "Payee Tax Profile",
					"party_type": "Supplier",
					"party": supplier,
					"legal_name": supplier,
					**values,
				}
			)
			doc.flags.ignore_validate = True
			doc.insert(ignore_permissions=True)
			names[key] = doc.name
		data = review.get_payee_tax_review("All")
		ready = review.get_payee_tax_review("Ready")
		self.assertTrue(all(r.state == "Ready" for r in ready["rows"]))
		if not ready["limited"]:
			self.assertEqual(len(ready["rows"]), ready["counts"]["Ready"])
		self.assertTrue(
			{names["ready_no_match_status"], names["ready_w8"]} <= {r.name for r in ready["rows"]}
		)
		every = [r.state for r in data["rows"]]
		if not data["limited"]:
			self.assertEqual({s: every.count(s) for s in review.STATES}, data["counts"])
		only = review.get_payee_tax_review("Backup withholding")
		self.assertTrue(all(r.state == "Backup withholding" for r in only["rows"]))

	def test_one_status_lookup(self):
		"""UX-06: each status option of the app DocTypes is in the lookup, and the boot gives the same
		lookup to the desk."""
		import glob
		import json

		from usa_compliance.boot import extend_bootinfo
		from usa_compliance.status import STATUS

		options = set()
		for path in glob.glob(
			os.path.join(frappe.get_app_path("usa_compliance"), "**", "doctype", "*", "*.json"),
			recursive=True,
		):
			with open(path) as fh:
				for field in json.load(fh).get("fields", []):
					if field["fieldname"] == "status" and field["fieldtype"] == "Select":
						options |= {o for o in (field.get("options") or "").split("\n") if o}
		self.assertFalse(options - set(STATUS), options - set(STATUS))
		boot = frappe._dict()
		extend_bootinfo(boot)
		self.assertEqual(boot.usa_compliance["status"], STATUS)
		# No page or list keeps a colour map of its own (review P13-1 M5)
		import re

		app = frappe.get_app_path("usa_compliance")
		paths = glob.glob(os.path.join(app, "**", "*.vue"), recursive=True)
		paths += glob.glob(os.path.join(app, "**", "*_list.js"), recursive=True)
		for path in paths:
			with open(path) as fh:
				text = fh.read()
			self.assertIsNone(re.search(r'\b[A-Z][a-z ]+:\s*"(green|red|orange|blue)"', text), path)
			self.assertIsNone(re.search(r'\[__\("[^"]+"\), "(green|red|orange|blue)"', text), path)
			# A status pill of a page takes its colour from the lookup (review P13-2 B1); a badge that
			# is a label, not a status, says so with data-kind="label"
			self.assertIsNone(re.search(r"<Badge(?![^>]*data-kind=\"label\")[^>]*\stheme=\"", text), path)
		# Each app DocType with a status (not a child table) gets the list indicator of the lookup
		with_status = set()
		for path in glob.glob(os.path.join(app, "**", "doctype", "*", "*.json"), recursive=True):
			with open(path) as fh:
				meta = json.load(fh)
			if meta.get("doctype") == "DocType" and not meta.get("istable"):
				if any(f["fieldname"] == "status" and f["fieldtype"] == "Select" for f in meta["fields"]):
					with_status.add(meta["name"])
		self.assertEqual(set(boot.usa_compliance["status_doctypes"]), with_status)
		self.assertIn("status_list.bundle.js", frappe.get_hooks("app_include_js", app_name="usa_compliance"))
		# The states of the batch pages are in the lookup
		from usa_compliance.us_banking import controls

		order = frappe._dict(docstatus=1, approval_status="Pending")
		for state in (
			controls.state_of(order, "x"),
			controls.state_of(order, None),
			controls.state_of(frappe._dict(docstatus=0), None),
			controls.state_of(frappe._dict(docstatus=1, approval_status="Approved"), None),
		):
			self.assertIn(state, STATUS)
