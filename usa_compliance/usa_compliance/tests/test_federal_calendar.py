"""WS-08: the federal year-end due dates on the Home page (usa_compliance/federal_calendar.py)."""

from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_months, getdate

from usa_compliance import federal_calendar, sources
from usa_compliance.scope import US_COUNTRY
from usa_compliance.tests.utils import source
from usa_compliance.usa_compliance.tests.test_extractors import extract_file

ON_DATE = getdate("2026-12-04")


def us_company() -> str:
	return frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name", limit=1)[0]


def fiscal_year(first_month: int):
	"""A tax_year_of() for a fiscal year that starts on the first day of the month."""

	def tax_year_of(_company, day):
		day = getdate(day)
		year = day.year if day.month >= first_month else day.year - 1
		start = date(year, first_month, 1)
		return year, start, add_days(add_months(start, 12), -1)

	return tax_year_of


@contextmanager
def company(classification=None, holiday_list=None, areas=("payee_tax", "income_tax"), first_month=1):
	values = {"us_tax_classification": classification, "default_holiday_list": holiday_list}
	real = frappe.get_cached_value

	def cached_value(doctype, name, field, *args, **kwargs):
		if doctype == "Company" and field in values:
			return values[field]
		return real(doctype, name, field, *args, **kwargs)

	with (
		patch.object(federal_calendar.frappe, "get_cached_value", side_effect=cached_value),
		patch.object(federal_calendar, "applies", side_effect=lambda _c, area: area in areas),
		patch.object(federal_calendar, "tax_year_of", side_effect=fiscal_year(first_month)),
	):
		yield


def due(on_date=ON_DATE, **kwargs) -> dict:
	with company(**kwargs):
		rows = federal_calendar.home_due_dates(us_company(), on_date)
	return {row["label"]: row for row in rows}


class TestFederalCalendar(IntegrationTestCase):
	@source("SRC-IRS-03", "SRC-IRS-96")
	def test_weekend_moves_to_the_next_business_day(self):
		"""31 January 2027 is a Sunday: the 1099-NEC and Form 945 dates move to Monday 1 February."""
		rows = due()
		nec = rows["Forms 1099-NEC to the IRS and to payees, tax year 2026"]
		self.assertEqual(getdate(nec["date"]), getdate("2027-02-01"))
		self.assertEqual(nec["route"], "/app/1099-year-end")
		self.assertEqual(getdate(rows["Form 945, tax year 2026"]["date"]), getdate("2027-02-01"))
		# 28 February 2027 is a Sunday as well; 31 March 2027 is a Wednesday
		paper = rows["Paper Forms 1099-MISC and 1099-INT to the IRS, tax year 2026"]
		self.assertEqual(getdate(paper["date"]), getdate("2027-03-01"))
		electronic = rows["Forms 1099-MISC and 1099-INT filed electronically with the IRS, tax year 2026"]
		self.assertEqual(getdate(electronic["date"]), getdate("2027-03-31"))

	@source("SRC-IRS-03")
	def test_a_weekday_date_stays(self):
		"""31 January 2028 is a Monday."""
		rows = due(on_date=getdate("2027-12-01"))
		nec = rows["Forms 1099-NEC to the IRS and to payees, tax year 2027"]
		self.assertEqual(getdate(nec["date"]), getdate("2028-01-31"))

	@source("SRC-IRS-03", "SRC-IRS-06")
	def test_holiday_of_the_company_moves_the_date(self):
		holiday_list = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "_Test Federal Calendar 2027",
				"from_date": "2027-01-01",
				"to_date": "2027-12-31",
				"holidays": [{"holiday_date": "2027-02-01", "description": "Test holiday"}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "Holiday List", holiday_list.name, force=True)
		rows = due(holiday_list=holiday_list.name)
		self.assertEqual(
			getdate(rows["Forms 1099-NEC to the IRS and to payees, tax year 2026"]["date"]),
			getdate("2027-02-02"),
		)
		self.assertEqual(
			getdate(rows["Form 1096 with paper Forms 1099-NEC, tax year 2026"]["date"]), getdate("2027-02-02")
		)
		self.assertEqual(
			getdate(rows["Form 1096 with paper Forms 1099-MISC and 1099-INT, tax year 2026"]["date"]),
			getdate("2027-03-01"),
		)

	@source("SRC-IRS-05", "SRC-IRS-08")
	def test_1099_int_and_1042_s(self):
		rows = due()
		self.assertEqual(
			getdate(rows["Forms 1099-MISC and 1099-INT to payees, tax year 2026"]["date"]),
			getdate("2027-02-01"),
		)
		self.assertEqual(
			getdate(rows["Forms 1042-S to the IRS and to payees, tax year 2026"]["date"]),
			getdate("2027-03-15"),
		)

	@source("SRC-IRS-96", "SRC-ITR-01", "SRC-ITR-02", "SRC-ITR-03", "SRC-ITR-04")
	def test_return_date_follows_the_classification(self):
		expected = {
			"C corporation": ("Form 1120, tax year 2026", "2027-04-15"),
			"S corporation": ("Form 1120-S, tax year 2026", "2027-03-15"),
			"Partnership": ("Form 1065, tax year 2026", "2027-03-15"),
			"Sole proprietorship": ("Form 1040 with Schedule C, tax year 2026", "2027-04-15"),
		}
		for classification, (label, day) in expected.items():
			rows = due(classification=classification, areas=("income_tax",))
			self.assertEqual(list(rows), [label], classification)
			self.assertEqual(getdate(rows[label]["date"]), getdate(day), classification)
			self.assertEqual(rows[label]["route"], "/app/tax-return-prep")
		self.assertEqual(due(classification=None, areas=("income_tax",)), {})

	@source("SRC-IRS-96")
	def test_c_corporation_fiscal_year(self):
		"""A year that ends 30 September 2026: the 15th day of the 4th month is 15 January 2027."""
		rows = due(classification="C corporation", areas=("income_tax",), first_month=10)
		(label,) = rows
		self.assertTrue(label.startswith("Form 1120, tax year ending "), label)
		self.assertEqual(getdate(rows[label]["date"]), getdate("2027-01-15"))

	@source("SRC-IRS-96")
	def test_june_30_year_that_began_before_2026(self):
		"""Pub 509: a year that began before 1 January 2026 and ends 30 June 2026 is due by 15
		September 2026; a year that begins later has the 4th month."""
		before = due(
			on_date=getdate("2026-08-01"),
			classification="C corporation",
			areas=("income_tax",),
			first_month=7,
		)
		self.assertEqual([getdate(r["date"]) for r in before.values()], [getdate("2026-09-15")])
		after = due(
			on_date=getdate("2027-08-01"),
			classification="C corporation",
			areas=("income_tax",),
			first_month=7,
		)
		self.assertEqual([getdate(r["date"]) for r in after.values()], [getdate("2027-10-15")])

	def test_area_off_gives_no_rows(self):
		self.assertEqual(due(classification="C corporation", areas=()), {})
		only_income = due(classification="C corporation", areas=("income_tax",))
		self.assertEqual([row["route"] for row in only_income.values()], ["/app/tax-return-prep"])
		only_payee = due(classification="C corporation", areas=("payee_tax",))
		self.assertTrue(only_payee)
		self.assertEqual({row["route"] for row in only_payee.values()}, {"/app/1099-year-end"})

	def test_labels_carry_no_source_ids(self):
		for label in due(classification="C corporation"):
			self.assertNotIn("SRC-", label)

	@source("SRC-IRS-03", "SRC-IRS-05", "SRC-IRS-06", "SRC-IRS-08", "SRC-IRS-96")
	def test_each_data_row_cites_a_source(self):
		rows = federal_calendar.information_return_rules() + [
			row for table in federal_calendar.income_tax_rules().values() for row in table
		]
		rows += [
			row
			for name in ("pub_1099", "form_1096", "form_1042s")
			for row in sources.load_data(name)["tables"]["business_day"]
		]
		self.assertTrue(rows)
		for row in rows:
			cited = sources.citation(sources.source_id_of(row["source"]))
			self.assertIsNotNone(cited, row)
			self.assertTrue(cited["url"].startswith("https://www.irs.gov/"), row)

	@source("SRC-IRS-96", "SRC-IRS-03")
	def test_extractor_gives_the_shipped_file(self):
		self.assertEqual(extract_file("SRC-IRS-96"), sources.load_data("federal_due_dates"))
		data = extract_file("SRC-IRS-96")
		forms = {(r["form"], r["filing"], r["month"], r["day"]) for r in data["rows"] if "month" in r}
		self.assertIn(("Form 1099-NEC", "any", 1, 31), forms)
		self.assertIn(("Form 1099-MISC", "electronic", 3, 31), forms)
		short = data["tables"]["june_30_short_year"][0]
		self.assertEqual((short["began_before"], short["months_after_year_end"]), ("2026-01-01", 3))

	@source("SRC-IRS-05", "SRC-IRS-06", "SRC-IRS-08")
	def test_due_dates_of_the_other_extractors(self):
		for source_id, name in (
			("SRC-IRS-05", "pub_1099"),
			("SRC-IRS-06", "form_1096"),
			("SRC-IRS-08", "form_1042s"),
		):
			self.assertEqual(
				extract_file(source_id)["tables"]["due_dates"],
				sources.load_data(name)["tables"]["due_dates"],
				source_id,
			)
