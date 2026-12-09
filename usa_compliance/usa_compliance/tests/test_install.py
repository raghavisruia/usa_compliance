import os
from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance import install, sources, uninstall
from usa_compliance.tests import rules
from usa_compliance.tests.utils import clear_tax_year_values

P00_DOCTYPES = ("US Tax Year Value", "USA Compliance Settings")
TEST_ROLE = "_Test USA Compliance Role"
SHA = "cd" * 32
CITATIONS = {
	"rows": [
		{
			"source_id": "SRC-IRS-01",
			"title": "Test form",
			"issuer": "Test issuer",
			"revision": "Rev. 12-2026",
			"url": "https://www.irs.gov/pub/irs-pdf/f1099nec.pdf",
			"sha256": SHA,
			"retrieved_on": "2026-11-26",
			"superseded": False,
		}
	]
}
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
	"""Patch the shipped values and citations with the rows of this test."""
	stack = ExitStack()
	own = {"tax_year_values": DATA, "source_citations": CITATIONS}
	real_load_data = sources.load_data
	# The custom fields that install makes list the real 1099 boxes (their options commit with DDL).
	from usa_compliance.us_information_returns import boxes

	real_boxes = boxes.sourced_threshold_boxes()
	stack.enter_context(patch.object(boxes, "sourced_threshold_boxes", return_value=real_boxes))
	stack.enter_context(
		patch.object(
			sources,
			"load_data",
			side_effect=lambda name: own[name] if name in own else real_load_data(name),
		)
	)
	return stack


def rights_json_path(doctype):
	return os.path.join(
		frappe.get_app_path("usa_compliance", "usa_compliance", "doctype", frappe.scrub(doctype)),
		f"{frappe.scrub(doctype)}.json",
	)


def rights_in_json(doctype):
	return {p["role"]: p for p in rules.load_json(rights_json_path(doctype))["permissions"]}


class TestInstall(IntegrationTestCase):
	@classmethod
	def tearDownClass(cls):
		# The install runs with test sources, and its DDL commits: the shipped values come back.
		from usa_compliance.tax_year import sync_shipped_values
		from usa_compliance.workspace import make_us_sidebar, sync_app_shell, sync_sidebar

		sync_shipped_values()
		# An uninstall test removed the US sidebar of the app (DEC-060) and the app's own sidebar
		# (DEC-218); both come back.
		make_us_sidebar()
		sync_sidebar()
		sync_app_shell()
		frappe.db.commit()  # nosemgrep
		super().tearDownClass()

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
		self.assertEqual(first["cited"], 1)
		self.assertEqual(first["value"], 1)

	def snapshot(self):
		return {
			"roles": frappe.db.count("Role", {"name": ("in", install.APP_ROLES)}),
			"cited": frappe.db.count(
				"US Tax Year Value",
				{"key": "_test_install_value", "source_id": "SRC-IRS-01", "source_revision": "Rev. 12-2026"},
			),
			"value": frappe.db.count("US Tax Year Value", {"key": "_test_install_value", "from_app": 1}),
		}

	def test_uninstall_removes_only_the_roles_it_created(self):
		email = "_test_usa_role@example.com"
		# A DDL of another test may have committed the user of an earlier run.
		user = (
			frappe.get_doc("User", email)
			if frappe.db.exists("User", email)
			else frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "Role", "send_welcome_email": 0}
			).insert(ignore_permissions=True)
		)
		# The test role of a run that stopped before its rollback: the install must create it again
		frappe.db.delete("Has Role", {"role": TEST_ROLE})
		frappe.db.delete("Role", TEST_ROLE)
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
		"""Section 4.5: only Tax Manager and System Manager edit tax year values, no role edits the
		citation of a value, and the Accounts roles never write settings."""
		for doctype in P00_DOCTYPES:
			for role in ("Accounts User", "Accounts Manager"):
				perm = rights_in_json(doctype).get(role, {})
				self.assertEqual(
					(perm.get("write", 0), perm.get("create", 0), perm.get("delete", 0)),
					(0, 0, 0),
					f"{role} on {doctype}",
				)
		fields = {f["fieldname"]: f for f in rules.load_json(rights_json_path("US Tax Year Value"))["fields"]}
		for fieldname in ("source_id", "source_title", "source_revision", "source_url"):
			self.assertEqual(fields[fieldname].get("read_only"), 1, fieldname)
		self.assertEqual(rights_in_json("US Tax Year Value")["Tax Manager"].get("write"), 1)


class TestInstallP01(IntegrationTestCase):
	"""The custom field test runs DDL, and MariaDB commits on DDL. So the class keeps the values
	of the site and puts them back at its end."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		saved = (
			frappe.db.get_single_value("Print Settings", "use_country_page_size"),
			frappe.db.get_value("Currency", "USD", "money_in_words_unit"),
			frappe.db.get_default(install.CHANGED_DEFAULTS_KEY),
		)

		def restore():
			frappe.db.set_single_value("Print Settings", "use_country_page_size", saved[0])
			frappe.db.set_value("Currency", "USD", "money_in_words_unit", saved[1])
			if saved[2]:
				frappe.db.set_default(install.CHANGED_DEFAULTS_KEY, saved[2])
			frappe.db.commit()  # nosemgrep

		cls.addClassCleanup(restore)

	def setUp(self):
		frappe.db.set_single_value("Print Settings", "use_country_page_size", 0)
		frappe.db.set_value("Currency", "USD", "money_in_words_unit", None)
		frappe.defaults.clear_default(install.CHANGED_DEFAULTS_KEY)

	def test_print_defaults_are_set_once(self):
		"""LOC-01, LOC-05: install sets them once; an admin who turns them off keeps the choice."""
		install.set_us_print_defaults()
		self.assertEqual(frappe.db.get_single_value("Print Settings", "use_country_page_size"), 1)
		self.assertEqual(frappe.db.get_value("Currency", "USD", "money_in_words_unit"), "Dollars")
		frappe.db.set_single_value("Print Settings", "use_country_page_size", 0)
		install.set_us_print_defaults()
		self.assertEqual(frappe.db.get_single_value("Print Settings", "use_country_page_size"), 0)

	def test_a_size_the_admin_chose_stays(self):
		frappe.db.set_single_value("Print Settings", "pdf_page_size", "Legal")
		install.set_us_print_defaults()
		self.assertEqual(frappe.db.get_single_value("Print Settings", "use_country_page_size"), 0)
		frappe.db.set_single_value("Print Settings", "pdf_page_size", "A4")

	def test_uninstall_restores_only_what_install_changed(self):
		frappe.db.set_value("Currency", "USD", "money_in_words_unit", "Bucks")
		install.set_us_print_defaults()
		uninstall.restore_print_defaults()
		self.assertEqual(frappe.db.get_single_value("Print Settings", "use_country_page_size"), 0)
		self.assertEqual(frappe.db.get_value("Currency", "USD", "money_in_words_unit"), "Bucks")

	def test_uninstall_puts_back_the_property_setter_of_the_admin(self):
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		filters = {"doc_type": "Address", "field_name": "state", "property": "depends_on"}
		frappe.db.delete("Property Setter", filters)
		frappe.defaults.clear_default(install.OLD_PROPERTY_SETTERS_KEY)
		make_property_setter(
			"Address", "state", "depends_on", "eval:doc.city", "Code", validate_fields_for_doctype=False
		)
		install.make_property_setters()
		uninstall.remove_property_setters()
		self.assertEqual(frappe.db.get_value("Property Setter", filters, "value"), "eval:doc.city")
		frappe.db.delete("Property Setter", filters)
		install.make_property_setters()

	def test_migrate_keeps_a_later_change_of_the_admin(self):
		filters = {"doc_type": "Address", "field_name": "state", "property": "depends_on"}
		frappe.db.delete("Property Setter", filters)
		for key in (install.OLD_PROPERTY_SETTERS_KEY, install.WRITTEN_PROPERTY_SETTERS_KEY):
			frappe.defaults.clear_default(key)
		install.make_property_setters()
		frappe.db.set_value("Property Setter", filters, "value", "eval:doc.city")
		install.make_property_setters()
		self.assertEqual(frappe.db.get_value("Property Setter", filters, "value"), "eval:doc.city")
		uninstall.remove_property_setters()
		self.assertEqual(frappe.db.get_value("Property Setter", filters, "value"), "eval:doc.city")
		frappe.db.delete("Property Setter", filters)
		install.make_property_setters()

	def test_uninstall_removes_the_encrypted_ein(self):
		from frappe.utils.password import Auth, set_encrypted_password

		def ein_rows():
			return (
				frappe.qb.from_(Auth)
				.select(Auth.doctype, Auth.name, Auth.fieldname, Auth.password, Auth.encrypted)
				.where((Auth.doctype == "Company") & (Auth.fieldname == "us_ein"))
				.run(as_dict=True)
			)

		site_rows = ein_rows()
		try:
			set_encrypted_password("Company", "_Test EIN Co", "12-3456789", "us_ein")
			uninstall.remove_custom_fields()
			self.assertEqual(ein_rows(), [])
		finally:
			install.make_custom_fields()
			for row in site_rows:
				frappe.qb.into(Auth).columns(*row.keys()).insert(*row.values()).run()
			# The DDL of the test committed the delete, so the restore is committed too.
			frappe.db.commit()  # nosemgrep

	def test_uninstall_removes_fields_and_property_setters(self):
		from usa_compliance.custom_fields import PROPERTY_SETTERS, get_custom_fields

		install.make_custom_fields()
		uninstall.remove_custom_fields()
		uninstall.remove_property_setters()
		for doctype, fields in get_custom_fields().items():
			for field in fields:
				self.assertFalse(
					frappe.db.exists("Custom Field", {"dt": doctype, "fieldname": field["fieldname"]})
				)
		for ps in PROPERTY_SETTERS:
			self.assertFalse(
				frappe.db.exists(
					"Property Setter", {"doc_type": ps["doctype"], "field_name": ps["fieldname"]}
				)
			)
		install.make_custom_fields()
