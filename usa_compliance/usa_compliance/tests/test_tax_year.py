import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tax_year import TaxYearValueMissing, get_value
from usa_compliance.tests.utils import clear_tax_year_values, set_tax_year_value

KEY = "_test_threshold"


class TestTaxYearValue(IntegrationTestCase):
	def setUp(self):
		clear_tax_year_values(KEY)

	def test_tax_year_rows(self):
		"""Rows for 2025 ($600) and 2026 ($2,000): a 2025 date gets 600, a 2026 date gets 2000."""
		set_tax_year_value(KEY, 600, tax_year=2025)
		set_tax_year_value(KEY, 2000, tax_year=2026)
		self.assertEqual(get_value(KEY, "2025-12-31").value, 600)
		r = get_value(KEY, "2026-01-01")
		self.assertEqual(r.value, 2000)
		self.assertEqual(r.warnings, [])

	def test_effective_date_rows(self):
		"""$1,000,000 from 2022-03-18 and $10,000,000 from 2027-09-17: the change is by date."""
		set_tax_year_value(KEY, 1_000_000, effective_from="2022-03-18")
		set_tax_year_value(KEY, 10_000_000, effective_from="2027-09-17")
		self.assertEqual(get_value(KEY, "2027-09-16").value, 1_000_000)
		self.assertEqual(get_value(KEY, "2027-09-17").value, 10_000_000)

	def test_no_row_for_date_uses_latest_with_warning(self):
		set_tax_year_value(KEY, 600, tax_year=2025)
		set_tax_year_value(KEY, 2000, tax_year=2026)
		r = get_value(KEY, "2027-06-30")
		self.assertEqual(r.value, 2000)
		self.assertEqual(len(r.warnings), 1)

	def test_unconfirmed_row_warns(self):
		set_tax_year_value(KEY, 24, tax_year=2026, value_type="Percent", confirmed=0)
		r = get_value(KEY, "2026-05-01")
		self.assertFalse(r.confirmed)
		self.assertTrue(r.warnings)

	def test_jurisdiction(self):
		set_tax_year_value(KEY, 100000, tax_year=2026)
		set_tax_year_value(KEY, 500000, tax_year=2026, jurisdiction="CA")
		self.assertEqual(get_value(KEY, "2026-05-01").value, 100000)
		self.assertEqual(get_value(KEY, "2026-05-01", "CA").value, 500000)

	def test_empty_date_is_refused(self):
		set_tax_year_value(KEY, 600, tax_year=2025)
		self.assertRaises(frappe.ValidationError, get_value, KEY, None)
		self.assertRaises(frappe.ValidationError, get_value, KEY, "")

	def test_value_rules(self):
		from usa_compliance.usa_compliance.doctype.us_tax_year_value.us_tax_year_value import value_problem

		self.assertIsNone(value_problem("Currency", 2000))
		self.assertIsNotNone(value_problem("Currency", True))
		self.assertIsNotNone(value_problem("Currency", float("nan")))
		self.assertIsNotNone(value_problem("Currency", -1))
		self.assertIsNotNone(value_problem("Integer", 2.5))
		self.assertIsNone(value_problem("Percent", 24))
		self.assertIsNotNone(value_problem("Percent", 124))
		self.assertIsNotNone(value_problem("Text", 5))
		self.assertIsNone(value_problem("Object", {"a": 1}))

	def test_missing_key(self):
		self.assertRaises(TaxYearValueMissing, get_value, KEY, "2026-01-01")

	def test_period_rule(self):
		doc = frappe.get_doc(
			{
				"doctype": "US Tax Year Value",
				"key": KEY,
				"tax_year": 2026,
				"effective_from": "2026-01-01",
				"value_type": "Currency",
				"value": "1",
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)
		doc.effective_from = None
		doc.tax_year = 0
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_value_type(self):
		doc = frappe.get_doc(
			{
				"doctype": "US Tax Year Value",
				"key": KEY,
				"tax_year": 2026,
				"value_type": "Currency",
				"value": '"abc"',
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_unique(self):
		set_tax_year_value(KEY, 1, tax_year=2026)
		self.assertRaises(frappe.ValidationError, set_tax_year_value, KEY, 2, tax_year=2026)

	def test_user_edit_clears_from_app(self):
		name = set_tax_year_value(KEY, 1, tax_year=2026)
		frappe.db.set_value("US Tax Year Value", name, "from_app", 1)
		doc = frappe.get_doc("US Tax Year Value", name)
		doc.save()
		self.assertEqual(doc.from_app, 1, "a save with no change keeps the row of the app")
		doc.confirmed = 1
		doc.notes = "Checked at the source"
		doc.save()
		self.assertEqual(doc.from_app, 0, "a change to a synced field makes the row the user's")

	def test_text_value_can_be_plain_text(self):
		doc = frappe.get_doc(
			{
				"doctype": "US Tax Year Value",
				"key": KEY,
				"tax_year": 2026,
				"value_type": "Text",
				"value": "Form 592",
			}
		).insert()
		self.assertEqual(get_value(KEY, "2026-06-30").value, "Form 592")
		self.assertEqual(doc.value, '"Form 592"')

	def test_user_cannot_set_the_app_fields(self):
		name = set_tax_year_value(KEY, 1, tax_year=2026)
		doc = frappe.get_doc("US Tax Year Value", name)
		doc.from_app = 1
		doc.shipped_value = "5"
		doc.save()
		self.assertEqual((doc.from_app, doc.shipped_value), (0, None))

	def test_user_cannot_insert_an_app_row(self):
		doc = frappe.get_doc(
			{
				"doctype": "US Tax Year Value",
				"key": KEY,
				"tax_year": 2026,
				"value_type": "Currency",
				"value": "1",
				"from_app": 1,
			}
		).insert()
		self.assertEqual(doc.from_app, 0)
