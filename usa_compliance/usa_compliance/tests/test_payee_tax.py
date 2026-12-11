"""PTP-01, PTP-02, PTP-04 (B-notice) and PTP-06: the US Tax tab of the Supplier and the payee status."""

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.payee_fixtures import (
	DATE,
	TEST_SSN,
	make_profile,
	make_shareholder,
	make_supplier,
	payee_company,
)
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_payee_tax import payee_tax
from usa_compliance.us_payee_tax.payee import Payee, payee_of


class TestPayeeTaxFields(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	@source("SRC-IRS-92")
	def test_tin_is_checked_and_masked(self):
		"""PTP-01: the TIN is stored encrypted and shown masked; a bad EIN prefix is refused."""
		supplier = make_supplier("_Test Payee Mask")
		name = make_profile(supplier)
		doc = frappe.get_doc("Supplier", name)
		self.assertEqual(doc.us_tin_masked, "**-***0001")
		self.assertNotIn("5550001", doc.us_tin)
		self.assertRaises(
			frappe.ValidationError, make_profile, make_supplier("_Test Payee Bad EIN"), tin="07-5550001"
		)

	def test_a_payee_gets_a_payee_id_that_stays(self):
		"""The payee ID is the account of TIN Matching files (20 characters at most) and stays."""
		supplier = make_supplier("_Test Payee Id")
		make_profile(supplier, tin_type="SSN", tin=TEST_SSN)
		payee_id = frappe.db.get_value("Supplier", supplier, "us_payee_id")
		self.assertTrue(payee_id and len(payee_id) <= 20)
		frappe.get_doc("Supplier", supplier).save()
		self.assertEqual(frappe.db.get_value("Supplier", supplier, "us_payee_id"), payee_id)

	def test_a_supplier_with_no_form_is_no_payee(self):
		supplier = make_supplier("_Test Payee No Form")
		self.assertIsNone(payee_of("Supplier", supplier))
		self.assertFalse(frappe.db.get_value("Supplier", supplier, "us_payee_id"))

	def test_a_shareholder_keeps_a_w9(self):
		shareholder = make_shareholder("_Test Payee Shareholder")
		make_profile(shareholder, party_type="Shareholder")
		payee = payee_of("Shareholder", shareholder)
		self.assertEqual((payee.form, payee.tin_masked), ("W-9", "**-***0001"))
		self.assertEqual(payee.tin(), "04-5550001")

	@source("SRC-IRS-09")
	def test_classification_options_are_the_w9_boxes(self):
		"""The options of the profile come from the boxes of line 3a (the LLC box gives three)."""
		from usa_compliance.sources import load_data

		options = frappe.get_meta("Supplier").get_field("us_federal_tax_classification").options.split("\n")
		boxes = [r["classification"] for r in load_data("w9_form")["rows"]]
		expected = [""] + [b for b in boxes if b not in ("LLC", "Other")]
		expected += ["LLC (C corporation)", "LLC (S corporation)", "LLC (partnership)", "Other"]
		self.assertEqual(options, expected)

	@source("SRC-IRS-10", "SRC-IRS-11")
	def test_w8_expires_at_the_end_of_the_third_year(self):
		"""PTP-06: a W-8BEN signed on 15 Mar 2026 expires on 31 Dec 2029."""
		supplier = make_supplier("_Test Payee Foreign", report_1099=0)
		name = make_profile(
			supplier, form="W-8BEN", tin=None, tin_type=None, signed_on="2026-03-15", w8_country="Germany"
		)
		doc = frappe.get_doc("Supplier", name)
		self.assertEqual(str(doc.us_expires_on), "2029-12-31")
		self.assertFalse(doc.us_tin_masked)
		status = payee_tax.payee_status(self.company, "Supplier", supplier, "2030-01-02")
		self.assertEqual(status["status"], "w8_expired")
		self.assertEqual(payee_tax.payee_status(self.company, "Supplier", supplier, "2029-06-01"), {})

	def test_w8_alert_60_days_before_expiry(self):
		from freezegun import freeze_time

		supplier = make_supplier("_Test Payee Alert", report_1099=0)
		name = make_profile(supplier, form="W-8BEN-E", tin=None, tin_type=None, signed_on="2026-02-01")
		manager = "_test_tax_manager_p02@example.com"
		if not frappe.db.exists("User", manager):
			frappe.get_doc(
				{"doctype": "User", "email": manager, "first_name": "Tax", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Tax Manager")
		with freeze_time("2029-11-15"):
			payee_tax.alert_w8_expiry()
			payee_tax.alert_w8_expiry()
		self.assertEqual(
			frappe.db.count("Notification Log", {"for_user": manager, "document_name": name}),
			1,
			"one alert only",
		)

	@source("SRC-IRS-22")
	def test_b_notice_dates_and_backup_withholding(self):
		"""PTP-04: an open B-notice sets backup withholding; its B-notice is due 15 business days
		after the CP2100. Resolving it ends the withholding."""
		dates = payee_tax.b_notice_dates("2026-10-01")
		self.assertEqual(str(dates["send_by"]), "2026-10-22")
		self.assertEqual(str(dates["withhold_by"]), "2026-11-12")
		supplier = make_supplier("_Test Payee B-Notice")
		doc = frappe.get_doc("Supplier", make_profile(supplier))
		self.assertFalse(doc.us_backup_withholding)
		doc.append("us_b_notices", {"company": payee_company(), "received_on": "2026-10-01", "kind": "First"})
		doc.save()
		# DEC-052: the B-notice is a fact of the payer, so the profile box stays for payee facts.
		self.assertEqual(doc.us_backup_withholding, 0)
		self.assertTrue(payee_tax.needs_backup_withholding(self.company, "Supplier", supplier, DATE))
		self.assertEqual(str(doc.us_b_notices[0].response_due), "2026-10-22")
		doc.us_b_notices[0].resolved_on = "2026-10-20"
		# The payee sent a new W-9 after the notice.
		doc.us_signed_on = "2026-10-15"
		doc.save()
		self.assertEqual(doc.us_backup_withholding, 0)
		self.assertFalse(payee_tax.needs_backup_withholding(self.company, "Supplier", supplier, DATE))


class TestPayeeStatus(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def test_payee_without_w9_gets_the_strip(self):
		"""PTP-02: a 1099 payee with no signed W-9 shows the strip with the action Request W-9."""
		supplier = make_supplier("_Test Payee No W-9")
		status = payee_tax.payee_status(self.company, "Supplier", supplier, DATE)
		self.assertEqual((status["status"], status["action"]), ("no_w9", "request_w9"))
		self.assertTrue(payee_tax.needs_backup_withholding(self.company, "Supplier", supplier))

	def test_payee_with_w9_or_not_reported_has_no_strip(self):
		with_w9 = make_supplier("_Test Payee With W-9")
		make_profile(with_w9)
		self.assertEqual(payee_tax.payee_status(self.company, "Supplier", with_w9, DATE), {})
		not_reported = make_supplier("_Test Payee Not 1099", report_1099=0)
		self.assertEqual(payee_tax.payee_status(self.company, "Supplier", not_reported, DATE), {})

	def test_other_company_or_area_off_sees_nothing(self):
		from usa_compliance.tests.utils import make_company

		supplier = make_supplier("_Test Payee Scope")
		india = make_company("_Test Payee India", country="India", abbr="_TPI")
		self.assertEqual(payee_tax.payee_status(india, "Supplier", supplier, DATE), {})
		set_area("enable_payee_tax", False)
		try:
			self.assertEqual(payee_tax.payee_status(self.company, "Supplier", supplier, DATE), {})
		finally:
			set_area("enable_payee_tax", True)


class TestPartyFieldScope(IntegrationTestCase):
	def test_boot_flag_follows_the_payee_area(self):
		"""The Supplier fields show only while the payee area is on (a party has no company)."""
		from usa_compliance.boot import extend_bootinfo

		payee_company()
		bootinfo = frappe._dict()
		set_area("enable_payee_tax", True)
		extend_bootinfo(bootinfo=bootinfo)
		self.assertTrue(bootinfo.usa_compliance["payee_tax"])
		set_area("enable_payee_tax", False)
		try:
			extend_bootinfo(bootinfo=bootinfo)
			self.assertFalse(bootinfo.usa_compliance["payee_tax"])
		finally:
			set_area("enable_payee_tax", True)


class TestPayeeRulesOfReview(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def test_payee_with_a_w8_in_effect_has_no_backup_withholding(self):
		"""Review P02-1 blocker 5: a foreign payee with a W-8 in effect is not subject to it."""
		supplier = make_supplier("_Test Payee W-8 1099")
		make_profile(
			supplier, form="W-8BEN", tin=None, tin_type=None, signed_on="2026-03-15", w8_country="Germany"
		)
		self.assertFalse(payee_tax.needs_backup_withholding(self.company, "Supplier", supplier, "2026-06-15"))
		self.assertTrue(payee_tax.needs_backup_withholding(self.company, "Supplier", supplier, "2030-01-02"))

	def test_w8_alert_fires_again_after_a_renewal(self):
		"""Review P02-1 blocker 6."""
		supplier = make_supplier("_Test Payee Renewal", report_1099=0)
		doc = frappe.get_doc(
			"Supplier",
			make_profile(supplier, form="W-8BEN", tin=None, tin_type=None, signed_on="2026-02-01"),
		)
		doc.db_set("us_w8_alerted_on", "2029-11-15")
		doc.reload()
		doc.us_signed_on = "2029-12-01"
		doc.save()
		self.assertEqual(str(doc.us_expires_on), "2032-12-31")
		self.assertFalse(doc.us_w8_alerted_on)

	def test_core_1099_flag_is_copied_once(self):
		"""Review P02-1 blocker 4: a later change of the app flag stays."""
		from usa_compliance import install

		if not frappe.db.has_column("Supplier", "irs_1099"):
			self.skipTest("the ERPNext US setup field irs_1099 is not on this site")
		frappe.defaults.clear_default(install.COPIED_1099_KEY)
		supplier = make_supplier("_Test Payee Copy Once", report_1099=0)
		frappe.db.set_value("Supplier", supplier, "irs_1099", 1)
		install.copy_core_1099_flags()
		self.assertEqual(frappe.db.get_value("Supplier", supplier, "us_report_1099"), 1)
		frappe.db.set_value("Supplier", supplier, "us_report_1099", 0)
		install.copy_core_1099_flags()
		self.assertEqual(frappe.db.get_value("Supplier", supplier, "us_report_1099"), 0)

	def test_a_new_tin_with_dashes_sets_its_type(self):
		supplier = make_supplier("_Test Payee Retype")
		doc = frappe.get_doc("Supplier", make_profile(supplier))
		doc.us_tin = TEST_SSN
		doc.save()
		self.assertEqual((doc.us_tin_type, doc.us_tin_masked), ("SSN", "***-**-0001"))

	def test_full_tin_only_for_a_tax_manager(self):
		supplier = make_supplier("_Test Payee Full TIN")
		name = make_profile(supplier)
		clerk = "_test_payee_clerk@example.com"
		if not frappe.db.exists("User", clerk):
			frappe.get_doc(
				{"doctype": "User", "email": clerk, "first_name": "Clerk", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		frappe.set_user(clerk)
		try:
			self.assertRaises(frappe.PermissionError, payee_tax.get_full_tin, "Supplier", name)
		finally:
			frappe.set_user("Administrator")
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")
		self.assertEqual(payee_tax.get_full_tin("Supplier", name), "04-5550001")


class TestPayeeRulesOfReview2(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def test_a_new_tin_resets_the_match_status(self):
		"""Review P02-2 blocker 1: the result of the old TIN does not apply to a new TIN."""
		doc = frappe.get_doc("Supplier", make_profile(make_supplier("_Test Payee Rematch")))
		doc.db_set(
			{
				"us_tin_match_status": "Matched",
				"us_tin_match_code": "0 Name/TIN combination matches IRS records",
			}
		)
		doc.reload()
		doc.us_tin = "04-5550002"
		doc.save()
		self.assertEqual((doc.us_tin_match_status, doc.us_tin_match_code), ("Not checked", None))

	def test_a_w9_with_no_signature_date_withholds_and_says_so(self):
		"""Review P02-2 major 5: one rule for the profile and the payments."""
		supplier = make_supplier("_Test Payee Unsigned")
		doc = frappe.get_doc("Supplier", make_profile(supplier, signed_on=None))
		self.assertEqual((doc.us_backup_withholding, doc.us_backup_withholding_reason), (1, "W-9 not signed"))
		self.assertTrue(payee_tax.needs_backup_withholding(self.company, "Supplier", supplier, DATE))

	def test_only_a_tax_manager_removes_an_irs_notice(self):
		"""Review P02-3 blocker: no path of a user who is not a Tax Manager ends an IRS notice."""
		doc = frappe.get_doc("Supplier", make_profile(make_supplier("_Test Payee IRS Notice")))
		doc.us_irs_notice = 1
		doc.save()
		self.assertEqual((doc.us_backup_withholding, doc.us_backup_withholding_reason), (1, "IRS notice"))
		clerk = "_test_payee_clerk2@example.com"
		if not frappe.db.exists("User", clerk):
			frappe.get_doc(
				{"doctype": "User", "email": clerk, "first_name": "Clerk", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		# A clerk who edits suppliers, with no Tax Manager level of the US Tax tab
		frappe.get_doc("User", clerk).add_roles("Purchase Master Manager")
		frappe.set_user(clerk)
		try:
			# Path 1: clear only the box.
			doc.reload()
			doc.us_backup_withholding = 0
			doc.save()
			self.assertEqual(doc.us_backup_withholding, 1)
			# Path 2: clear the notice itself (permission level 1).
			doc.reload()
			doc.us_irs_notice = 0
			doc.save()
			doc.reload()
			self.assertEqual((doc.us_irs_notice, doc.us_backup_withholding), (1, 1))
			# Path 3: clear the TIN, then enter it again.
			doc.us_tin = ""
			doc.save()
			doc.us_tin = "04-5550003"
			doc.save()
			self.assertEqual((doc.us_backup_withholding, doc.us_backup_withholding_reason), (1, "IRS notice"))
			# Path 4 (review P02-4): change the form to a W-8 in effect.
			doc.us_form, doc.us_signed_on, doc.us_w8_country = "W-8BEN", "2026-11-01", "Germany"
			doc.save()
			self.assertEqual((doc.us_backup_withholding, doc.us_backup_withholding_reason), (1, "IRS notice"))
		finally:
			frappe.set_user("Administrator")
		self.assertTrue(payee_tax.needs_backup_withholding(self.company, "Supplier", doc.name, DATE))
		party = doc.name
		# Path 5 (review P02-4): untick the 1099 flag of the supplier.
		frappe.db.set_value("Supplier", party, "us_report_1099", 0)
		self.assertTrue(payee_tax.needs_backup_withholding(self.company, "Supplier", party, DATE))

	def test_second_b_notice_ends_only_with_a_tin_validation(self):
		"""Pub 1281 question 19: after a second notice, a new W-9 does not end backup withholding."""
		doc = frappe.get_doc("Supplier", make_profile(make_supplier("_Test Payee Second Notice")))
		doc.append(
			"us_b_notices",
			{
				"company": payee_company(),
				"received_on": "2026-10-01",
				"kind": "Second",
				"resolved_on": "2026-10-20",
			},
		)
		self.assertRaises(frappe.ValidationError, doc.save)
		doc.reload()
		doc.append(
			"us_b_notices",
			{
				"company": payee_company(),
				"received_on": "2026-10-01",
				"kind": "Second",
				"resolved_on": "2026-10-20",
				"validation_received": 1,
			},
		)
		doc.save()
		self.assertEqual(doc.us_backup_withholding, 0)


class TestStripFollowsWithholding(IntegrationTestCase):
	"""Review P02-5 major 5: the strip shows exactly when the payment withholds."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def assert_same(self, supplier):
		withholds = payee_tax.needs_backup_withholding(self.company, "Supplier", supplier, DATE)
		status = payee_tax.payee_status(self.company, "Supplier", supplier, DATE)
		self.assertEqual(bool(status.get("message")) and status["status"] != "nonresident", withholds, status)

	def test_each_case(self):
		self.assert_same(make_supplier("_Test Strip No W-9"))
		with_w9 = make_supplier("_Test Strip W-9")
		make_profile(with_w9)
		self.assert_same(with_w9)
		not_1099 = make_supplier("_Test Strip IRS Notice", report_1099=0)
		doc = frappe.get_doc("Supplier", make_profile(not_1099))
		doc.us_irs_notice = 1
		doc.save()
		self.assert_same(not_1099)
		w8_unsigned = make_supplier("_Test Strip W-8 Unsigned")
		make_profile(w8_unsigned, form="W-8BEN", tin=None, tin_type=None, signed_on=None)
		self.assert_same(w8_unsigned)
		w8 = make_supplier("_Test Strip W-8")
		make_profile(w8, form="W-8BEN", tin=None, tin_type=None, signed_on="2026-03-15")
		self.assert_same(w8)


class TestBNoticeRulesOfReview6(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def clerk(self):
		clerk = "_test_payee_clerk3@example.com"
		if not frappe.db.exists("User", clerk):
			frappe.get_doc(
				{"doctype": "User", "email": clerk, "first_name": "Clerk", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		# A clerk who edits suppliers, with no Tax Manager level of the US Tax tab
		frappe.get_doc("User", clerk).add_roles("Purchase Master Manager")
		return clerk

	def open_notice(self, name):
		doc = frappe.get_doc("Supplier", make_profile(make_supplier(name)))
		doc.append(
			"us_b_notices", {"company": payee_company(), "received_on": "2026-10-01", "kind": "Second"}
		)
		doc.save()
		return doc

	def test_an_open_b_notice_applies_whatever_the_form(self):
		doc = self.open_notice("_Test Payee Notice W-8")
		doc.us_form, doc.us_signed_on, doc.us_w8_country = "W-8BEN", "2026-11-01", "Germany"
		doc.save()
		self.assertEqual(
			[row.kind for row in payee_tax.open_b_notices(Payee(doc), payee_company())], ["Second"]
		)
		self.assertTrue(payee_tax.needs_backup_withholding(payee_company(), "Supplier", doc.name, DATE))

	def test_only_a_tax_manager_ends_or_removes_a_b_notice(self):
		doc = self.open_notice("_Test Payee Notice Clerk")
		frappe.set_user(self.clerk())
		try:
			doc.reload()
			doc.us_b_notices[0].resolved_on = "2026-10-20"
			doc.us_b_notices[0].validation_received = 1
			doc.save()
			doc.reload()
			self.assertEqual(
				(
					doc.us_b_notices[0].validation_received,
					len(payee_tax.open_b_notices(Payee(doc), payee_company())),
				),
				(0, 1),
			)
			doc.set("us_b_notices", [])
			self.assertRaises(frappe.ValidationError, doc.save)
		finally:
			frappe.set_user("Administrator")

	def test_a_first_notice_ends_with_a_later_w9(self):
		doc = frappe.get_doc("Supplier", make_profile(make_supplier("_Test Payee First Notice")))
		doc.append(
			"us_b_notices",
			{
				"company": payee_company(),
				"received_on": "2026-10-01",
				"kind": "First",
				"resolved_on": "2026-10-20",
			},
		)
		self.assertRaises(frappe.ValidationError, doc.save)
		doc.reload()
		doc.us_signed_on = "2026-10-15"
		doc.append(
			"us_b_notices",
			{
				"company": payee_company(),
				"received_on": "2026-10-01",
				"kind": "First",
				"resolved_on": "2026-10-20",
			},
		)
		doc.save()
		self.assertEqual(doc.us_backup_withholding, 0)


class TestBNoticeOfOneCompany(IntegrationTestCase):
	"""DEC-052: each company is its own payer, so a B-notice applies only to the company that got it."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from usa_compliance.tests.utils import make_company

		set_area("enable_payee_tax", True)
		cls.first = make_company("_Test Payer One Co", abbr="_TP1")
		cls.other = make_company("_Test Payer Other Co", abbr="_TP3")

	def test_a_b_notice_applies_only_to_the_company_that_got_it(self):
		supplier = make_supplier("_Test Payee Payer Notice")
		doc = frappe.get_doc("Supplier", make_profile(supplier))
		doc.append("us_b_notices", {"company": self.first, "received_on": "2026-10-01", "kind": "First"})
		doc.save()
		self.assertTrue(payee_tax.needs_backup_withholding(self.first, "Supplier", supplier, DATE))
		self.assertFalse(payee_tax.needs_backup_withholding(self.other, "Supplier", supplier, DATE))
		self.assertEqual(
			payee_tax.payee_status(self.first, "Supplier", supplier, DATE)["status"], "backup_withholding"
		)
		self.assertNotEqual(
			payee_tax.payee_status(self.other, "Supplier", supplier, DATE).get("status"), "backup_withholding"
		)
