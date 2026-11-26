import os
from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance import install, sources, uninstall
from usa_compliance.tests import rules
from usa_compliance.tests.utils import clear_tax_year_values

P00_DOCTYPES = ("US Tax Year Value", "US Source Document", "USA Compliance Settings")
TEST_ROLE = "_Test USA Compliance Role"
SHA = "cd" * 32
MANIFEST = [
	{
		"source_id": "SRC-IRS-01",
		"file": "data/sources/SRC-IRS-01/test.pdf",
		"url": "https://www.irs.gov/pub/irs-pdf/f1099nec.pdf",
		"title": "Test form",
		"revision": "Rev. 12-2026",
		"retrieved_on": "2026-11-26",
		"sha256": SHA,
		"size": 10,
	}
]
REGISTRY = [{"id": "SRC-IRS-01", "title": "Test form", "issuer": "Test issuer", "used_by": {"area": ["x"]}}]
DATA = {
	"rows": [
		{
			"key": "_test_install_value",
			"tax_year": 2026,
			"value_type": "Currency",
			"value": 2000,
			"source": "SRC-IRS-01 box 1",
			"confirmed": True,
		}
	]
}


def own_sources():
	"""Patch the shipped source files with the rows of this test."""
	stack = ExitStack()
	stack.enter_context(patch.object(sources, "load_manifest", return_value=MANIFEST))
	stack.enter_context(patch.object(sources, "load_registry", return_value=REGISTRY))
	stack.enter_context(patch.object(sources, "load_data", return_value=DATA))
	return stack


def rights_in_json(doctype):
	path = os.path.join(
		frappe.get_app_path("usa_compliance", "usa_compliance", "doctype", frappe.scrub(doctype)),
		f"{frappe.scrub(doctype)}.json",
	)
	return {p["role"]: p for p in rules.load_json(path)["permissions"]}


class TestInstall(IntegrationTestCase):
	def setUp(self):
		clear_tax_year_values("_test_install_value")

	def test_install_and_migrate_twice_is_idempotent(self):
		"""MIG-04: install twice and migrate twice give the same rows, with no error."""
		with own_sources():
			install.before_install()
			install.after_install()
			install.before_install()
			install.after_install()
			first = self.snapshot()
			install.after_migrate()
			install.after_migrate()
			self.assertEqual(first, self.snapshot())
		self.assertEqual(first["source_document"], 1)
		self.assertEqual(first["value"], 1)

	def snapshot(self):
		return {
			"roles": frappe.db.count("Role", {"name": ("in", install.APP_ROLES)}),
			"source_document": frappe.db.count("US Source Document", {"name": f"SRC-IRS-01-{SHA[:8]}"}),
			"value": frappe.db.count("US Tax Year Value", {"key": "_test_install_value", "from_app": 1}),
		}

	def test_uninstall_removes_only_the_roles_it_created(self):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": "_test_usa_role@example.com",
				"first_name": "Role",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		with patch.object(install, "APP_ROLES", (TEST_ROLE, "Tax Manager")):
			frappe.db.set_default(install.CREATED_ROLES_KEY, "[]")
			install.make_roles()
			user.add_roles(TEST_ROLE)
			uninstall.before_uninstall()
			uninstall.before_uninstall()
		self.assertFalse(frappe.db.exists("Role", TEST_ROLE))
		self.assertFalse(frappe.db.exists("Has Role", {"role": TEST_ROLE}))
		self.assertTrue(frappe.db.exists("Role", "Tax Manager"), "a role that existed before install stays")
		self.assertIsNone(frappe.db.get_default(install.CREATED_ROLES_KEY))

	def test_settings_are_saved_on_install(self):
		frappe.db.delete("Singles", {"doctype": "USA Compliance Settings"})
		with own_sources():
			install.after_migrate()
			modified = frappe.db.get_singles_dict("USA Compliance Settings").get("modified")
			self.assertTrue(modified)
			install.after_migrate()
		self.assertEqual(frappe.db.get_singles_dict("USA Compliance Settings").get("modified"), modified)

	def test_rights_in_the_doctype_files(self):
		"""Section 4.5: only Tax Manager and System Manager edit tax year values, no role edits a
		source document, and the Accounts roles never write settings."""
		for doctype in P00_DOCTYPES:
			for role in ("Accounts User", "Accounts Manager"):
				perm = rights_in_json(doctype).get(role, {})
				self.assertEqual(
					(perm.get("write", 0), perm.get("create", 0), perm.get("delete", 0)),
					(0, 0, 0),
					f"{role} on {doctype}",
				)
		for role, perm in rights_in_json("US Source Document").items():
			self.assertFalse(perm.get("write") or perm.get("create"), role)
		self.assertEqual(rights_in_json("US Tax Year Value")["Tax Manager"].get("write"), 1)
