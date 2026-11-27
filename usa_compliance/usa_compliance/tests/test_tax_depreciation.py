"""P09 (FA-01 to FA-12): MACRS tax depreciation. US-FA-01 to US-FA-04. The engine takes the asset
values, so the tests give it fixed assets with fixed dates; the company only gives the tax year."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, getdate

from usa_compliance.tests.utils import (
	clear_tax_year_values,
	make_company,
	set_area,
	set_tax_year_value,
	source,
)
from usa_compliance.us_tax_depreciation import assets as tax_assets
from usa_compliance.us_tax_depreciation import macrs

COMPANY = "_Test Depreciation Co"


def asset(name, kind, cost, placed, **values):
	return frappe._dict(
		{
			"name": name,
			"asset_name": name,
			"company": COMPANY,
			"purchase_date": placed,
			"available_for_use_date": placed,
			"net_purchase_amount": cost,
			"us_macrs_class": kind,
			"us_bonus_option": "Elect out",
			"us_business_use": 100,
			**values,
		}
	)


class TestTaxDepreciation(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_tax_depreciation", True)
		cls.company = make_company(COMPANY, abbr="_TDC")

	def setUp(self):
		"""Review 4 M1: the tests make their own US Tax Year Values (section 179 and 280F) from the
		rows that the app ships with their source, and do not use the rows of the site."""
		from usa_compliance.sources import load_data

		shipped = [
			row
			for row in load_data("tax_year_values")["rows"]
			if row["key"].startswith(("section_179_", "280f_limit:")) and not row["jurisdiction"]
		]
		clear_tax_year_values(*{row["key"] for row in shipped})
		for row in shipped:
			set_tax_year_value(row["key"], row["value"], tax_year=row["tax_year"])

	def total_by_year(self, item, peers=None):
		return [
			row["total"]
			for row in macrs.schedule(self.company, item, None, peers if peers is not None else [item])
		]

	@source("SRC-DEP-01")
	def test_a_7_year_asset_on_the_half_year_convention(self):
		"""US-FA-01: 8 years of tax depreciation equal the Pub 946 table A-1 rates."""
		item = asset("_TD 7 year", "7-year", 10000, "2031-03-15")
		rates = [14.29, 24.49, 17.49, 12.49, 8.93, 8.92, 8.93, 4.46]
		self.assertEqual(self.total_by_year(item), [flt(10000 * r / 100, 2) for r in rates])
		self.assertEqual(macrs.schedule(self.company, item, None, [item])[0]["convention"], macrs.HALF_YEAR)

	@source("SRC-DEP-01")
	def test_the_mid_quarter_convention_for_all_assets_of_the_year(self):
		"""US-FA-02: 45% of the additions in the last quarter: the mid-quarter convention for all
		assets of the year (Pub 946 tables A-2 and A-5)."""
		early = asset("_TD early", "7-year", 5500, "2032-02-10")
		late = asset("_TD late", "5-year", 4500, "2032-11-20")
		peers = [early, late]
		applies, share = macrs.mid_quarter_applies(self.company, 2032, peers)
		self.assertEqual((applies, round(share, 2)), (True, 0.45))
		early_rows = macrs.schedule(self.company, early, None, peers)
		late_rows = macrs.schedule(self.company, late, None, peers)
		self.assertEqual((early_rows[0]["convention"], early_rows[0]["total"]), (macrs.MID_QUARTER, 1375.0))
		self.assertEqual(late_rows[0]["total"], flt(4500 * 0.05, 2))

	@source("SRC-DEP-05")
	def test_the_bonus_percent_follows_the_acquisition_date(self):
		"""US-FA-03: acquired 01/15/2025 (40%, the 2025 phase-down) and 02/01/2025 (100%)."""
		self.assertEqual(macrs.bonus_percent("2025-01-15", "2025-03-01"), 40)
		self.assertEqual(macrs.bonus_percent("2025-02-01", "2025-03-01"), 100)
		self.assertEqual(macrs.bonus_percent("2024-12-01", "2026-03-01"), 20)
		before = asset(
			"_TD before",
			"5-year",
			10000,
			"2025-03-01",
			us_acquisition_date="2025-01-15",
			us_bonus_option="Default",
		)
		after = asset(
			"_TD after",
			"5-year",
			10000,
			"2025-03-01",
			us_acquisition_date="2025-02-01",
			us_bonus_option="Default",
		)
		self.assertEqual(macrs.schedule(self.company, before, None, [before, after])[0]["bonus"], 4000)
		self.assertEqual(macrs.schedule(self.company, after, None, [before, after])[0]["total"], 10000)

	def test_book_depreciation_of_existing_assets_does_not_change(self):
		"""US-FA-04: the federal tax book is a tax book; the tax depreciation is figured apart, so a
		book schedule is not changed (the core posts no depreciation of a tax book: C11)."""
		tax_assets.make_tax_book()
		self.assertTrue(frappe.db.get_value("Finance Book", tax_assets.FEDERAL_TAX_BOOK, "is_tax_book"))
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts
		from usa_compliance.us_tax_depreciation.report.form_4797.form_4797 import dispositions

		def book_state():
			total = frappe.db.sql(
				"select coalesce(sum(depreciation_amount), 0) from `tabDepreciation Schedule`"
			)
			return (frappe.db.count("Depreciation Schedule"), flt(total[0][0]), frappe.db.count("GL Entry"))

		before = book_state()
		tax_assets.make_tax_book()
		macrs.year_amounts(self.company, 2031)
		line_amounts(self.company, 2031)
		dispositions(self.company, 2031)
		self.assertEqual(book_state(), before)

	@source("SRC-DEP-01")
	def test_real_property_on_the_mid_month_convention(self):
		"""FA-02, FA-03: 39-year property placed in service in January: 2.461% in the first year."""
		item = asset("_TD building", "39-year nonresidential real", 100000, "2031-01-10")
		rows = macrs.schedule(self.company, item, None, [item])
		self.assertEqual(
			(rows[0]["convention"], rows[0]["total"], rows[1]["total"]), (macrs.MID_MONTH, 2461.0, 2564.0)
		)
		self.assertEqual(round(sum(r["rate"] for r in rows), 5), 1.0)

	def test_disposal_year_and_business_use(self):
		"""FA-04: 60% business use; disposed of in recovery year 3: half of that year (half-year)."""
		item = asset(
			"_TD truck", "5-year", 10000, "2031-04-01", us_business_use=60, disposal_date="2033-08-01"
		)
		totals = self.total_by_year(item)
		self.assertEqual(totals, [1200.0, 1920.0, flt(6000 * 0.192 * 0.5, 2)])

	@source("SRC-IRS-25")
	def test_the_section_179_limit_and_its_phase_out(self):
		"""FA-05: elected above the limit of the year (a test value) gives a warning."""
		for key in ("section_179_limit", "section_179_phase_out"):
			clear_tax_year_values(key)
		set_tax_year_value("section_179_limit", 1000, tax_year=2034)
		set_tax_year_value("section_179_phase_out", 3000, tax_year=2034)
		peers = [
			asset("_TD 179 a", "7-year", 2500, "2034-03-01", us_section_179=800),
			asset("_TD 179 b", "7-year", 1000, "2034-04-01", us_section_179=400),
		]
		check = macrs.section_179_check(self.company, 2034, peers)
		self.assertEqual(
			(check["cost"], check["allowed"], check["elected"], check["over"]), (3500, 500, 1200, True)
		)

	@source("SRC-DEP-04")
	def test_the_280f_limit_of_a_passenger_vehicle(self):
		"""FA-12: a car placed in service in 2026 with bonus, 80% business use: the first year is
		limited to $20,300 x 80%."""
		car = asset(
			"_TD car",
			"5-year",
			60000,
			"2026-05-01",
			us_bonus_option="Default",
			us_passenger_vehicle=1,
			us_business_use=80,
			us_acquisition_date="2026-04-01",
		)
		rows = macrs.schedule(self.company, car, None, [car])
		self.assertEqual((rows[0]["total"], rows[0]["limited_by_280f"]), (16240.0, True))
		# No later year goes above its limit (the excess after the recovery period is not figured: DEC-164)
		limits = [19800, 11900, 7160, 7160, 7160]
		self.assertTrue(
			all(r["total"] <= flt(limit * 0.8, 2) for r, limit in zip(rows[1:], limits, strict=False))
		)

	def test_a_state_book_with_no_bonus(self):
		"""FA-11: a state tax book that does not follow bonus depreciation."""
		book = "_Test State Book NoBonus"
		if not frappe.db.exists("Finance Book", book):
			frappe.get_doc(
				{"doctype": "Finance Book", "finance_book_name": book, "is_tax_book": 1, "us_no_bonus": 1}
			).insert()
		item = asset(
			"_TD state",
			"5-year",
			10000,
			"2031-03-01",
			us_bonus_option="Default",
			us_acquisition_date="2031-02-01",
		)
		self.assertEqual(macrs.schedule(self.company, item, None, [item])[0]["total"], 10000)
		self.assertEqual(macrs.schedule(self.company, item, book, [item])[0]["total"], 2000)

	@source("SRC-DEP-06")
	def test_the_de_minimis_limit_makes_no_asset(self):
		"""FA-09: a purchase at or below the limit of the company is not submitted as an asset."""
		self.assertEqual(tax_assets.de_minimis_default(), 2500)
		frappe.db.set_value("Company", self.company, "us_de_minimis_limit", 2500)
		frappe.clear_cache(doctype="Company")
		doc = frappe._dict(
			company=self.company, asset_name="Laptop", net_purchase_amount=1800, asset_quantity=1
		)
		self.assertRaisesRegex(frappe.ValidationError, "de minimis", tax_assets.before_submit_asset, doc)
		doc.us_capitalize_below_de_minimis = 1
		tax_assets.before_submit_asset(doc)

	@source("SRC-DEP-02", "SRC-DEP-03")
	def test_forms_4562_and_4797(self):
		"""FA-07, FA-08: Form 4562 lines of the year; Form 4797 section 1245 recapture of a sale."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts
		from usa_compliance.us_tax_depreciation.report.form_4797 import form_4797

		earlier = asset("_TD old", "7-year", 10000, "2034-02-01")
		new = asset(
			"_TD new",
			"5-year",
			4000,
			"2035-02-01",
			us_bonus_option="Default",
			us_acquisition_date="2035-01-20",
		)
		sold = asset("_TD sold", "5-year", 10000, "2034-03-01", disposal_date="2035-06-30")
		peers = [earlier, new, sold]
		with patch.object(macrs, "company_assets", lambda company, finance_book=None: peers):
			lines = line_amounts(self.company, 2035)
			with patch.object(form_4797, "sale_price", lambda name: 9000.0):
				disposed = form_4797.dispositions(self.company, 2035)
		self.assertEqual((lines["14"], lines["19b"]), (4000, 0))
		self.assertEqual(lines["17"], flt(10000 * 0.2449 + 10000 * 0.32 * 0.5, 2))
		row = disposed[0]
		self.assertEqual((row["asset"], row["line_22"], row["line_24"]), ("_TD sold", 3600.0, 2600.0))
		self.assertEqual(row["line_25b"], 2600.0)

	def test_the_asset_form_summary_is_figured_now(self):
		"""Review 2 M3: the Asset form shows the convention and the first year as figured now; nothing
		is stored on the asset."""
		item = asset("_TD summary", "7-year", 10000, "2031-03-15")
		item.check_permission = lambda *args: True
		with (
			patch.object(frappe, "get_doc", return_value=item),
			patch.object(macrs, "company_assets", return_value=[]),
		):
			summary = macrs.get_asset_tax_summary(item.name)
		self.assertEqual((summary["convention"], summary["first_year"]), ("Half-year", 2031))
		self.assertEqual((summary["first_year_total"], summary["years"]), (1429.0, 8))
		self.assertFalse(frappe.get_meta("Asset").has_field("us_convention"))

	@source("SRC-DEP-04")
	def test_the_280f_limit_is_that_of_the_calendar_year_placed_in_service(self):
		"""Review 2 M2: a car placed in service in March 2027 in the tax year July 2026 to June 2027
		takes the limits of 2027 (none stored), not those of 2026."""

		def july_years(date, *args, **kwargs):
			date = getdate(date)
			start = getdate(f"{date.year if date.month >= 7 else date.year - 1}-07-01")
			return (f"FY {start.year}", start, getdate(f"{start.year + 1}-06-30"))

		car = asset(
			"_TD fiscal car",
			"5-year",
			60000,
			"2027-03-01",
			us_bonus_option="Default",
			us_passenger_vehicle=1,
		)
		with patch("erpnext.accounts.utils.get_fiscal_year", july_years):
			engine = macrs.Engine(self.company, None, [car])
			self.assertEqual(engine.schedule(car), [])
			notes = macrs.engine_notes(engine, 2026)
		# Review 7 B1: with no limit of its year the vehicle is left out with a note
		self.assertTrue(any("2027" in note and "_TD fiscal car" in note for note in notes))

	def test_a_july_to_june_tax_year(self):
		"""Review 1 B2: the tax year is the fiscal year that starts in it (July 2025 to June 2026)."""

		def july_years(date, *args, **kwargs):
			date = getdate(date)
			start = getdate(f"{date.year if date.month >= 7 else date.year - 1}-07-01")
			return (f"FY {start.year}", start, getdate(f"{start.year + 1}-06-30"))

		early = asset("_TD jul early", "7-year", 5500, "2025-08-10")
		late = asset("_TD jul late", "7-year", 4500, "2026-05-20")
		with patch("erpnext.accounts.utils.get_fiscal_year", side_effect=july_years):
			applies, share = macrs.mid_quarter_applies(self.company, 2025, [early, late])
			check = macrs.section_179_check(self.company, 2025, [early, late])
		self.assertEqual((applies, round(share, 2), check["cost"]), (True, 0.45, 10000))

	def test_no_value_of_another_year_and_no_source_for_old_bonus(self):
		"""Review 1 B3, B10: a year with no stored value gives none; property acquired before
		September 28, 2017 gets no bonus and a note."""
		self.assertIsNone(macrs.year_value("section_179_limit", 2041))
		self.assertIsNone(macrs.bonus_percent("2016-05-01", "2016-06-01"))
		self.assertEqual(macrs.bonus_percent("2018-05-01", "2018-06-01"), 100)
		old = asset("_TD old bonus", "15-year", 10000, "2016-06-01", us_bonus_option="Default")
		facts = macrs.asset_facts(old)
		self.assertTrue(facts["bonus_note"])
		self.assertGreater(macrs.schedule(self.company, old, None, [old])[1]["macrs"], 0)

	def test_disposal_in_the_first_and_the_last_year(self):
		"""Review 1 B4: no depreciation and no bonus when disposed of in the year placed in service;
		in the last recovery year, the table rate as it is."""
		first = asset(
			"_TD gone",
			"5-year",
			10000,
			"2031-03-01",
			us_bonus_option="Default",
			us_acquisition_date="2031-02-01",
			disposal_date="2031-09-01",
		)
		self.assertEqual(macrs.schedule(self.company, first, None, [first]), [])
		last = asset("_TD last", "5-year", 10000, "2031-03-01", disposal_date="2036-05-01")
		self.assertEqual(macrs.schedule(self.company, last, None, [last])[-1]["total"], 576.0)

	@source("SRC-DEP-01")
	def test_the_residential_rental_rates_of_table_a6(self):
		"""Review 1 B5: year 10 of a January building is 3.637%; year 28 is 1.97%."""
		item = asset("_TD rental", "27.5-year residential rental", 1000000, "2031-01-10")
		rows = macrs.schedule(self.company, item, None, [item])
		self.assertEqual((rows[9]["total"], rows[27]["total"]), (36370.0, 19700.0))

	@source("SRC-DEP-04")
	def test_the_280f_limit_reaches_form_4562_part_v(self):
		"""Review 1 B6, M9: a car with 100% bonus: the limit cuts the special allowance; the car is in
		Part V (lines 25, 28, 21), not in Part II."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		car = asset(
			"_TD car2",
			"5-year",
			60000,
			"2026-05-01",
			us_bonus_option="Default",
			us_passenger_vehicle=1,
			us_acquisition_date="2026-04-01",
		)
		lines = line_amounts(self.company, 2026, assets=[car])
		self.assertEqual(
			(lines["14"], lines["25"], lines["28"], lines["21"], lines["22"]), (0, 20300, 20300, 20300, 20300)
		)

	def test_form_4797_takes_the_business_part_of_a_sale(self):
		"""Review 1 B7: 60% business use, sold for 8,000: the business part of the sale is 4,800."""
		from usa_compliance.us_tax_depreciation.report.form_4797 import form_4797

		sold = asset(
			"_TD sold60", "5-year", 10000, "2031-03-01", us_business_use=60, disposal_date="2033-08-01"
		)
		with patch.object(form_4797, "sale_price", lambda name: 8000.0):
			row = form_4797.dispositions(self.company, 2033, assets=[sold])[0]
		self.assertEqual((row["line_20"], row["line_21"]), (4800.0, 6000.0))
		self.assertEqual(row["line_24"], flt(4800 - (6000 - row["line_22"]), 2))

	@source("SRC-DEP-02")
	def test_ads_property_of_the_year_on_lines_20a_to_20e(self):
		"""Review 2 M1, m3: ADS property placed in service in the year is in Section C by its ADS
		recovery period (nonresidential real property with no period: 40 years); line 8 is the
		elected cost."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		peers = [
			asset(
				"_TD ads9",
				"7-year",
				9000,
				"2031-03-01",
				us_depreciation_system="ADS",
				us_ads_recovery_period=9,
			),
			asset(
				"_TD ads12",
				"7-year",
				12000,
				"2031-03-01",
				us_depreciation_system="ADS",
				us_ads_recovery_period=12,
			),
			asset(
				"_TD ads40", "39-year nonresidential real", 48000, "2031-03-01", us_depreciation_system="ADS"
			),
			asset("_TD gds179", "5-year", 8000, "2031-03-01", us_section_179=5000),
		]
		lines = line_amounts(self.company, 2031, assets=peers)
		self.assertEqual((lines["20a"], lines["20b"], lines["20c"], lines["20e"]), (500.0, 500.0, 0.0, 0.0))
		self.assertAlmostEqual(lines["20d"], 48000 * 9.5 / 12 / 40, delta=1)
		self.assertEqual(lines["8"], 5000.0)
		self.assertEqual(lines["19j"], 0.0)

	@source("SRC-DEP-04")
	def test_section_179_of_a_vehicle_after_the_280f_limit(self):
		"""Review 3 B1: a car with section 179 of 60,000 and no bonus: lines 29, 7 and 8 show the
		section 179 after the 280F limit of year 1 (12,300), as the schedule does."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		car = asset("_TD car179", "5-year", 60000, "2026-05-01", us_passenger_vehicle=1, us_section_179=60000)
		lines = line_amounts(self.company, 2026, assets=[car])
		total = macrs.schedule(self.company, car, None, [car])[0]["total"]
		self.assertEqual(total, 12300.0)
		self.assertEqual(
			(lines["29"], lines["7"], lines["8"], lines["12"]), (12300.0, 12300.0, 12300.0, 12300.0)
		)

	def test_section_179_limit_and_a_vehicle_on_one_allocation(self):
		"""Review 4 B1: the dollar limitation (100,000) cuts the elections of a machine (100,000) and
		a car (50,000, 280F limit of year 1: 12,000). The car's election counts only up to its 280F
		limit, and Form 4562 line 22 is the total of the schedule."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		keys = ("section_179_limit", "section_179_phase_out", "280f_limit:no_bonus:1")
		clear_tax_year_values(*keys)
		set_tax_year_value("section_179_limit", 100000, tax_year=2034)
		set_tax_year_value("section_179_phase_out", 1000000, tax_year=2034)
		set_tax_year_value("280f_limit:no_bonus:1", 12000, tax_year=2034)
		machine = asset("_TD machine", "7-year", 100000, "2034-03-01", us_section_179=100000)
		car = asset(
			"_TD car limit", "5-year", 50000, "2034-03-01", us_passenger_vehicle=1, us_section_179=50000
		)
		peers = [machine, car]
		lines = line_amounts(self.company, 2034, assets=peers)
		engine = macrs.Engine(self.company, None, peers)
		rows = engine.year_amounts(2034)
		self.assertEqual((lines["7"], lines["8"], lines["9"]), (12000.0, 112000.0, 100000.0))
		self.assertEqual(lines["12"], flt(sum(r["section_179"] for r in rows), 2))
		self.assertAlmostEqual(lines["12"], 100000, delta=0.02)
		self.assertAlmostEqual(lines["22"], sum(r["total"] for r in rows), delta=0.05)
		car_row = next(r for r in rows if r["asset"] == "_TD car limit")
		self.assertLessEqual(car_row["total"], 12000)

	def test_business_use_and_section_179_ranges(self):
		"""Review 4 m6: business use from 0 to 100 percent; no section 179 below zero."""
		for values in ({"us_business_use": 150}, {"us_section_179": -1}):
			item = asset("_TD range", "5-year", 1000, "2031-03-01", **values)
			self.assertRaises(frappe.ValidationError, tax_assets.validate_asset, item)

	@source("SRC-DEP-04")
	def test_a_vehicle_with_section_179_of_its_full_basis_keeps_the_bonus_table(self):
		"""Review 5 B1: a qualified car of 15,000 with section 179 of 15,000 and bonus on: the special
		allowance applies to it, so the bonus table (20,300 in 2026) limits it, not 12,300."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		car = asset(
			"_TD car full",
			"5-year",
			15000,
			"2026-02-01",
			us_passenger_vehicle=1,
			us_section_179=15000,
			us_bonus_option="Default",
			us_acquisition_date="2026-02-01",
		)
		rows = macrs.schedule(self.company, car, None, [car])
		self.assertEqual(rows[0]["total"], 15000.0)
		lines = line_amounts(self.company, 2026, assets=[car])
		self.assertEqual((lines["9"], lines["12"], lines["22"]), (15000.0, 15000.0, 15000.0))

	def test_an_ads_asset_with_no_period_is_left_out(self):
		"""Review 5 M1: personal property on ADS with no period is refused on save, and an old one is
		left out of the reports with a note (it does not stop them)."""
		bad = asset("_TD ads none", "7-year", 7000, "2031-03-01", us_depreciation_system="ADS")
		self.assertRaises(frappe.ValidationError, tax_assets.validate_asset, bad)
		good = asset("_TD ads ok", "7-year", 7000, "2031-03-01")
		engine = macrs.Engine(self.company, None, [bad, good])
		self.assertEqual([r["asset"] for r in engine.year_amounts(2031)], ["_TD ads ok"])
		self.assertTrue(any("_TD ads none" in note for note in macrs.engine_notes(engine, 2031)))

	@source("SRC-DEP-05")
	def test_the_40_percent_election(self):
		"""Review 6 m7: Elect 40% gives 40 percent for property acquired after January 19, 2025 and
		placed in service in the first tax year that ends after that date; else a note."""
		first = macrs.asset_facts(asset("_TD e40", "5-year", 1000, "2025-03-01", us_bonus_option="Elect 40%"))
		later = macrs.asset_facts(
			asset("_TD e40 late", "5-year", 1000, "2026-03-01", us_bonus_option="Elect 40%")
		)
		self.assertEqual((first["bonus_rate"], first["bonus_note"]), (0.4, None))
		self.assertEqual(later["bonus_rate"], 1.0)
		self.assertTrue(later["bonus_election_note"])

	def test_form_4797_leaves_out_a_sale_it_cannot_figure(self):
		"""Review 6 M2: a sale of property with no stored bonus source is not on the form; a note
		tells the user to enter it by hand."""
		from usa_compliance.us_tax_depreciation.report.form_4797 import form_4797

		old = asset(
			"_TD 2016", "15-year", 100000, "2016-03-01", us_bonus_option="Default", disposal_date="2031-06-30"
		)
		notes = []
		with patch.object(form_4797, "sale_price", lambda name: 90000.0):
			rows = form_4797.dispositions(self.company, 2031, assets=[old], notes=notes)
		self.assertEqual(rows, [])
		self.assertIn("_TD 2016", notes[0])

	def test_a_vehicle_with_no_stored_280f_limit_is_left_out(self):
		"""Review 7 B1: a car placed in service in 2025 (no 280F limit stored for 2025) and sold in
		2026 is not on Form 4797 and has no tax depreciation; a note tells why."""
		from usa_compliance.us_tax_depreciation.report.form_4797 import form_4797

		car = asset(
			"_TD car 2025",
			"5-year",
			60000,
			"2025-03-01",
			us_passenger_vehicle=1,
			us_bonus_option="Default",
			disposal_date="2026-06-30",
		)
		notes = []
		with patch.object(form_4797, "sale_price", lambda name: 40000.0):
			rows = form_4797.dispositions(self.company, 2026, assets=[car], notes=notes)
		self.assertEqual(rows, [])
		self.assertIn("280F", notes[0])
		self.assertEqual(macrs.schedule(self.company, car, None, [car]), [])

	def test_a_left_out_vehicle_stays_in_the_40_percent_test(self):
		"""Review 8 B1: a left-out vehicle (no 280F limit of 2025) placed in the last quarter keeps
		its basis in the 40 percent test and in line 2, so the machine of the year is mid-quarter."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		machine = asset("_TD q1 machine", "5-year", 100000, "2025-03-01")
		car = asset("_TD q4 car", "5-year", 80000, "2025-11-15", us_passenger_vehicle=1)
		peers = [machine, car]
		engine = macrs.Engine(self.company, None, peers)
		self.assertTrue(engine.facts["_TD q4 car"]["skip_note"])
		self.assertTrue(engine.year(2025)["mid_quarter"])
		self.assertEqual(engine.schedule(machine)[0]["total"], 35000.0)
		self.assertEqual(line_amounts(self.company, 2025, assets=peers)["2"], 180000.0)
		f = engine.facts["_TD q4 car"]
		start, end = macrs.tax_year_bounds(self.company, 2030)
		self.assertTrue(macrs.in_recovery(f, start, end, self.company))
		start, end = macrs.tax_year_bounds(self.company, 2031)
		self.assertFalse(macrs.in_recovery(f, start, end, self.company))

	def test_left_out_assets_in_fiscal_years_and_their_election(self):
		"""Review 9 m2, m4: in a July to June year the rate years count in tax years; a left-out
		asset that is not a vehicle keeps its section 179 election in the year."""

		def july_years(date, *args, **kwargs):
			date = getdate(date)
			start = getdate(f"{date.year if date.month >= 7 else date.year - 1}-07-01")
			return (f"FY {start.year}", start, getdate(f"{start.year + 1}-06-30"))

		item = asset(
			"_TD fy ads", "5-year", 10000, "2026-05-20", us_depreciation_system="ADS", us_section_179=4000
		)
		with patch("erpnext.accounts.utils.get_fiscal_year", side_effect=july_years):
			engine = macrs.Engine(self.company, None, [item])
			f = engine.facts["_TD fy ads"]
			self.assertTrue(f["skip_note"])
			self.assertTrue(macrs.in_recovery(f, *macrs.tax_year_bounds(self.company, 2030), self.company))
			self.assertFalse(macrs.in_recovery(f, *macrs.tax_year_bounds(self.company, 2031), self.company))
			self.assertEqual(engine.year(2025)["elected"], 4000.0)

	def test_a_mixed_40_percent_election_gets_a_note(self):
		"""Review 7 M1: the 40 percent election is for all qualified property of the tax year: a
		mixed choice gets a note."""
		one = asset("_TD mix a", "5-year", 10000, "2025-03-01", us_bonus_option="Elect 40%")
		two = asset("_TD mix b", "5-year", 10000, "2025-04-01", us_bonus_option="Default")
		notes = macrs.engine_notes(macrs.Engine(self.company, None, [one, two]), 2025)
		self.assertTrue(any("all qualified property" in note for note in notes))
		alone = macrs.engine_notes(macrs.Engine(self.company, None, [one]), 2025)
		self.assertFalse(any("all qualified property" in note for note in alone))

	def test_the_tax_book_is_made_when_the_area_is_turned_on(self):
		"""Review 6 M1: turning the area on (with a warm settings cache) and a new US company make
		the federal tax book."""
		frappe.db.delete("Finance Book", {"name": tax_assets.FEDERAL_TAX_BOOK})
		set_area("enable_tax_depreciation", False)
		frappe.get_cached_doc("USA Compliance Settings")
		set_area("enable_tax_depreciation", True)
		self.assertTrue(frappe.db.exists("Finance Book", tax_assets.FEDERAL_TAX_BOOK))
		frappe.db.delete("Finance Book", {"name": tax_assets.FEDERAL_TAX_BOOK})
		tax_assets.company_tax_book(frappe.get_doc("Company", self.company))
		self.assertTrue(frappe.db.exists("Finance Book", tax_assets.FEDERAL_TAX_BOOK))

	def test_section_179_of_property_disposed_of_in_its_first_year(self):
		"""Review 3 M1: property disposed of in its first tax year gets no deduction in that year:
		its election is not on Form 4562 and the schedule has no row."""
		from usa_compliance.us_tax_depreciation.report.form_4562.form_4562 import line_amounts

		gone = asset(
			"_TD gone179", "5-year", 10000, "2031-02-01", us_section_179=10000, disposal_date="2031-09-01"
		)
		lines = line_amounts(self.company, 2031, assets=[gone])
		self.assertEqual((lines["2"], lines["8"], lines["12"]), (10000.0, 0.0, 0.0))
		self.assertEqual(macrs.schedule(self.company, gone, None, [gone]), [])

	def test_ads_period_of_residential_rental_before_2018(self):
		"""Review 3 m6: with no ADS period entered, residential rental property placed in service
		before 2018 takes 40 years, later 30 years."""
		old = macrs.asset_facts(
			asset("_TD rr17", "27.5-year residential rental", 1, "2017-06-01", us_depreciation_system="ADS")
		)
		new = macrs.asset_facts(
			asset("_TD rr18", "27.5-year residential rental", 1, "2018-06-01", us_depreciation_system="ADS")
		)
		self.assertEqual((macrs.ads_period(old), macrs.ads_period(new)), (40, 30))

	def test_form_4797_holding_period_is_more_than_one_year(self):
		"""Review 2 M4: sold on the same date one year after the purchase: not in Part III; one day
		later: in Part III."""
		from usa_compliance.us_tax_depreciation.report.form_4797 import form_4797

		on_date = asset("_TD year", "5-year", 10000, "2031-03-01", disposal_date="2032-03-01")
		after = asset("_TD year+1", "5-year", 10000, "2031-03-01", disposal_date="2032-03-02")
		with patch.object(form_4797, "sale_price", lambda name: 9500.0):
			rows = form_4797.dispositions(self.company, 2032, assets=[on_date, after])
		self.assertEqual([r["asset"] for r in rows], ["_TD year+1"])

	def test_ads_straight_line(self):
		"""Review 1 B9: ADS, 9-year recovery period, half-year: 1/18 in year 1, then 1/9."""
		item = asset(
			"_TD ads", "7-year", 9000, "2031-03-01", us_depreciation_system="ADS", us_ads_recovery_period=9
		)
		rows = macrs.schedule(self.company, item, None, [item])
		self.assertEqual((rows[0]["total"], rows[1]["total"], len(rows)), (500.0, 1000.0, 10))
		self.assertEqual(round(sum(r["total"] for r in rows), 2), 9000)

	def test_section_179_is_cut_to_the_limitation(self):
		"""Review 1 M6: elected 1,200 with 500 allowed: each asset takes its share; the rest stays in
		its basis."""
		for key in ("section_179_limit", "section_179_phase_out"):
			clear_tax_year_values(key)
		set_tax_year_value("section_179_limit", 1000, tax_year=2034)
		set_tax_year_value("section_179_phase_out", 3000, tax_year=2034)
		a = asset("_TD cut a", "7-year", 2500, "2034-03-01", us_section_179=800)
		b = asset("_TD cut b", "7-year", 1000, "2034-04-01", us_section_179=400)
		rows = macrs.schedule(self.company, a, None, [a, b])
		self.assertEqual(rows[0]["section_179"], flt(800 * 500 / 1200, 2))

	def test_a_new_asset_counts_in_its_own_test(self):
		"""Review 1 M3: one asset placed in the last quarter is mid-quarter, also while it is saved."""
		item = asset("_TD alone", "5-year", 1000, "2031-11-10")
		engine = macrs.Engine(self.company, None, [])
		self.assertEqual(engine.schedule(item)[0]["convention"], macrs.MID_QUARTER)
