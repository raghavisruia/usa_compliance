"""PTP-04 and PTP-08: backup withholding and state nonresident withholding on payments."""

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.payee_fixtures import (
	DATE,
	make_bill,
	make_profile,
	make_supplier,
	pay,
	payee_company,
)
from usa_compliance.tests.utils import clear_tax_year_values, set_area, set_tax_year_value, source
from usa_compliance.us_payee_tax import withholding


def gl_of(payment: str) -> dict:
	rows = frappe.get_all(
		"GL Entry", {"voucher_no": payment, "is_cancelled": 0}, ["account", "debit", "credit"]
	)
	totals = {}
	for r in rows:
		totals[r.account] = round(totals.get(r.account, 0) + r.credit - r.debit, 2)
	return totals


class TestBackupWithholding(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		cls.abbr = frappe.get_cached_value("Company", cls.company, "abbr")

	def setUp(self):
		clear_tax_year_values("backup_withholding_rate")
		set_tax_year_value("backup_withholding_rate", 24, effective_from="2024-03-01", value_type="Percent")

	@source("SRC-IRS-09")
	def test_payee_without_w9_withholds_24_percent(self):
		"""US-PTP-01: a 1099 supplier with no W-9: the payment withholds 24% to the backup
		withholding account and submits."""
		supplier = make_supplier("_Test BW No W-9")
		payment = pay(make_bill(self.company, supplier, 1000))
		payment.insert()
		self.assertEqual(payment.tax_withholding_category, withholding.BACKUP_CATEGORY)
		self.assertEqual(payment.tax_withholding_entries[0].withholding_amount, 240)
		payment.submit()
		gl = gl_of(payment.name)
		self.assertEqual(gl[f"Backup Withholding Payable - {self.abbr}"], 240)
		self.assertEqual(gl[f"Cash - {self.abbr}"], 760)

	def test_a_payment_recorded_elsewhere_keeps_its_own_withholding(self):
		"""A payment copied from another system (QuickBooks) was decided there: no withholding is
		added, and the bank pays the full amount (mock cycle, 18 Dec 2026)."""
		supplier = make_supplier("_Test BW Recorded Elsewhere")
		payment = pay(make_bill(self.company, supplier, 1000))
		payment.flags.recorded_elsewhere = True
		payment.insert()
		self.assertFalse(payment.apply_tds)
		self.assertFalse(payment.tax_withholding_entries)
		payment.flags.recorded_elsewhere = True
		payment.submit()
		self.assertEqual(gl_of(payment.name)[f"Cash - {self.abbr}"], 1000)

	def test_rate_comes_from_the_tax_year_value(self):
		clear_tax_year_values("backup_withholding_rate")
		set_tax_year_value("backup_withholding_rate", 28, effective_from="2026-01-01", value_type="Percent")
		payment = pay(make_bill(self.company, make_supplier("_Test BW Rate"), 500))
		payment.insert()
		self.assertEqual(payment.tax_withholding_entries[0].withholding_amount, 140)

	def test_payee_with_w9_has_no_withholding(self):
		supplier = make_supplier("_Test BW With W-9")
		make_profile(supplier)
		payment = pay(make_bill(self.company, supplier, 1000))
		payment.insert()
		self.assertFalse(payment.apply_tds)
		self.assertFalse(payment.tax_withholding_entries)

	def test_w9_signed_later_removes_the_withholding_of_a_draft(self):
		supplier = make_supplier("_Test BW Later")
		payment = pay(make_bill(self.company, supplier, 1000))
		payment.insert()
		self.assertTrue(payment.apply_tds)
		make_profile(supplier)
		payment.save()
		self.assertFalse(payment.apply_tds)

	def test_other_company_and_area_off_are_not_changed(self):
		from usa_compliance.tests.utils import make_company

		india = make_company("_Test BW India", country="India", abbr="_TBI")
		supplier = make_supplier("_Test BW Scope")
		payment = pay(make_bill(india, supplier, 1000))
		payment.insert()
		self.assertFalse(payment.apply_tds)
		set_area("enable_payee_tax", False)
		try:
			payment = pay(make_bill(self.company, supplier, 1000))
			payment.insert()
			self.assertFalse(payment.apply_tds)
		finally:
			set_area("enable_payee_tax", True)


class TestStateWithholding(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		cls.abbr = frappe.get_cached_value("Company", cls.company, "abbr")
		# The tests make their own values (spec 0.7), not the shipped rate.
		clear_tax_year_values("backup_withholding_rate")
		set_tax_year_value("backup_withholding_rate", 24, effective_from="2024-03-01", value_type="Percent")
		# The test makes its own rule (spec 0.7): the shipped CA rule stays out of the test.
		category = withholding.state_category("CA")
		cls.rule = "_Test CA Services"
		if not frappe.db.exists(withholding.RULE, cls.rule):
			frappe.get_doc(
				{
					"doctype": withholding.RULE,
					"rule_name": cls.rule,
					"state": "CA",
					"rate_percent": 7,
					"threshold": 1500,
					"tax_withholding_category": category,
					"source": "SRC-STL-06 1017.html questions 10 and 13",
				}
			).insert()

	@source("SRC-STL-06")
	def test_nonresident_payment_over_the_threshold_withholds_7_percent(self):
		"""US-PTP-04: a payment for services in CA to a nonresident payee withholds the rule rate
		once the payments of the year pass $1,500."""
		supplier = make_supplier("_Test CA Nonresident")
		make_profile(supplier, state_withholding_rule=self.rule, nonresident_state="NV")
		first = pay(make_bill(self.company, supplier, 1000))
		first.insert()
		self.assertFalse(first.apply_tds, "under the threshold")
		first.submit()
		second = pay(
			make_bill(self.company, supplier, 1000, posting_date="2026-07-01"), posting_date="2026-07-01"
		)
		second.insert()
		self.assertEqual(second.tax_withholding_category, withholding.state_category("CA"))
		self.assertEqual(second.tax_withholding_entries[0].withholding_amount, 70)
		second.submit()
		self.assertEqual(gl_of(second.name)[f"State Withholding Payable - {self.abbr}"], 70)

	def test_resident_of_the_state_has_no_withholding(self):
		supplier = make_supplier("_Test CA Resident")
		make_profile(supplier, state_withholding_rule=self.rule, nonresident_state="CA")
		payment = pay(make_bill(self.company, supplier, 5000))
		payment.insert()
		self.assertFalse(payment.apply_tds)

	def test_no_account_blocks_only_the_submit(self):
		"""A draft always saves; submit names the missing account."""
		supplier = make_supplier("_Test BW No Account")
		payment = pay(make_bill(self.company, supplier, 1000))
		frappe.db.delete(
			"Tax Withholding Account", {"parent": withholding.BACKUP_CATEGORY, "company": self.company}
		)
		payment.insert()
		self.assertFalse(payment.apply_tds)
		with self.assertRaises(frappe.ValidationError) as ctx:
			payment.submit()
		self.assertIn(withholding.BACKUP_CATEGORY, str(ctx.exception))

	def test_a_state_written_in_full_is_mapped(self):
		supplier = make_supplier("_Test CA Name Resident")
		make_profile(supplier, state_withholding_rule=self.rule, state="California")
		payment = pay(make_bill(self.company, supplier, 5000))
		payment.insert()
		self.assertFalse(payment.apply_tds)

	def test_resident_state_falls_back_to_the_w9_address(self):
		supplier = make_supplier("_Test CA Address Resident")
		make_profile(supplier, state_withholding_rule=self.rule, state="CA")
		payment = pay(make_bill(self.company, supplier, 5000))
		payment.insert()
		self.assertFalse(payment.apply_tds)


class TestWithholdingCancel(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		cls.abbr = frappe.get_cached_value("Company", cls.company, "abbr")

	def test_cancel_reverses_the_withholding(self):
		clear_tax_year_values("backup_withholding_rate")
		set_tax_year_value("backup_withholding_rate", 24, effective_from="2024-03-01", value_type="Percent")
		payment = pay(make_bill(self.company, make_supplier("_Test BW Cancel"), 1000))
		payment.insert()
		payment.submit()
		payment.cancel()
		rows = frappe.get_all(
			"GL Entry",
			{"voucher_no": payment.name, "account": f"Backup Withholding Payable - {self.abbr}"},
			["debit", "credit"],
		)
		self.assertEqual(sum(r.credit - r.debit for r in rows), 0)
