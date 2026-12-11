"""PTP-05: the bulk TIN Matching file and the result file of Pub 2108."""

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.payee_fixtures import make_profile, make_supplier, payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_payee_tax import tin_matching


class TestTinMatching(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		payee_company()
		set_area("enable_payee_tax", True)
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")

	@source("SRC-IRS-21")
	def test_bulk_file_and_result_import(self):
		profile = make_profile(make_supplier("_Test TIN Match"), legal_name="O'Malley & Sons, Test")
		payee_id = frappe.db.get_value("Supplier", profile, "us_payee_id")
		result = tin_matching.export_bulk_file("Supplier", [profile])
		self.assertEqual(result["content"], f"1;045550001;OMalley & Sons Test;{payee_id}\r\n")
		self.assertRegex(result["filename"], r"^[A-Za-z0-9 ]+\.txt$", "Pub 2108 question 18")
		tin_matching.import_result_file(content=f"1;045550001;OMalley & Sons Test;{payee_id};3\n")
		doc = frappe.get_doc("Supplier", profile)
		self.assertEqual(doc.us_tin_match_status, "Not matched")
		self.assertTrue(doc.us_tin_match_code.startswith("3 Name/TIN combination does NOT match"))

	def test_only_a_tax_manager_can_export(self):
		clerk = "_test_tin_clerk@example.com"
		if not frappe.db.exists("User", clerk):
			frappe.get_doc(
				{"doctype": "User", "email": clerk, "first_name": "Clerk", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		frappe.set_user(clerk)
		try:
			self.assertRaises(frappe.PermissionError, tin_matching.export_bulk_file, "Supplier", [])
		finally:
			frappe.set_user("Administrator")

	def test_a_result_file_of_no_payee_is_refused(self):
		self.assertRaises(
			frappe.ValidationError, tin_matching.import_result_file, content="1;045550001;X;nothing;0\n"
		)

	def test_a_result_for_an_old_tin_is_skipped(self):
		profile = make_profile(make_supplier("_Test TIN Changed"))
		result = (
			tin_matching.import_result_file.__wrapped__
			if hasattr(tin_matching.import_result_file, "__wrapped__")
			else tin_matching.import_result_file
		)
		payee_id = frappe.db.get_value("Supplier", profile, "us_payee_id")
		self.assertRaises(frappe.ValidationError, result, content=f"1;999999999;Test;{payee_id};0\n")

	@source("SRC-IRS-21")
	def test_an_itin_is_sent_as_unknown(self):
		"""Pub 2108 has types for EIN (1) and SSN (2) only."""
		profile = make_profile(make_supplier("_Test TIN ITIN"), tin_type="ITIN", tin="912-70-1234")
		self.assertTrue(
			tin_matching.export_bulk_file("Supplier", [profile])["content"].startswith("3;912701234;")
		)
