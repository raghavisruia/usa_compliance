"""P08 (TAX-01 to TAX-12, LOC-07, LOC-10): income tax lines, book-tax worksheets, the cash method.
US-TAX-01: an S corporation's trial balance by tax line on accrual and cash, an unmapped account,
the total ties to the ledger. Fictitious data, fixed dates, a company of its own."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from usa_compliance.tests.utils import (
	clear_tax_year_values,
	make_company,
	set_area,
	set_tax_year_value,
	source,
)
from usa_compliance.us_income_tax import book_tax, method_change, tax_lines

COMPANY = "_Test Income Tax Co"


def account(company: str, name: str, root_type: str, account_type: str = "", tax_line=None) -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Account", full):
		parent = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": root_type, "parent_account": ["is", "set"]},
			"name",
		) or frappe.db.get_value(
			"Account", {"company": company, "is_group": 1, "root_type": root_type}, "name"
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"company": company,
				"parent_account": parent,
				"account_type": account_type,
			}
		).insert(ignore_permissions=True)
	if tax_line is not None:
		frappe.db.set_value("Account", full, "us_tax_line", tax_line or None)
	return full


class IncomeTaxCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_income_tax", True)
		cls.company = make_company(COMPANY, abbr="_TIT")
		frappe.db.set_value("Company", cls.company, "us_tax_classification", "S corporation")
		frappe.clear_cache(doctype="Company")
		cls.suffix = frappe.generate_hash(length=5)
		cls.sales = account(cls.company, "_IT Sales", "Income", tax_line="1120-S 1a")
		cls.rent = account(cls.company, "_IT Rent", "Expense", tax_line="1120-S 11")
		cls.meals = account(cls.company, "_IT Meals", "Expense", tax_line="1120-S 20")
		cls.misc = account(cls.company, "_IT Misc Income", "Income", tax_line="")

	def journal(self, posting_date, rows):
		return (
			frappe.get_doc(
				{
					"doctype": "Journal Entry",
					"company": self.company,
					"posting_date": posting_date,
					"accounts": [
						{
							"account": a,
							"debit_in_account_currency": max(v, 0),
							"credit_in_account_currency": max(-v, 0),
							**extra,
						}
						for a, v, extra in rows
					],
				}
			)
			.insert(ignore_permissions=True)
			.submit()
		)

	def sale(self, amount, posting_date, paid_on=None):
		customer = f"_IT Customer {self.suffix}"
		if not frappe.db.exists("Customer", customer):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": customer,
					"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}),
				}
			).insert(ignore_permissions=True)
		inv = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": self.company,
				"customer": customer,
				"posting_date": posting_date,
				"due_date": posting_date,
				"set_posting_time": 1,
				"items": [
					{
						"item_name": "Service",
						"description": "Service",
						"qty": 1,
						"rate": amount,
						"uom": "Nos",
						"income_account": self.sales,
					}
				],
			}
		).insert(ignore_permissions=True)
		inv.submit()
		if paid_on:
			from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

			pay = get_payment_entry("Sales Invoice", inv.name)
			pay.update({"posting_date": paid_on, "reference_no": "IT1", "reference_date": paid_on})
			pay.insert(ignore_permissions=True)
			pay.submit()
		return inv


class TestTaxLines(IncomeTaxCase):
	@source("SRC-ITR-01", "SRC-ITR-02", "SRC-ITR-03", "SRC-ITR-04", "SRC-ITR-05")
	def test_the_lines_come_from_the_forms(self):
		"""TAX-01: the lines of each return, with the caption that the form prints."""
		self.assertEqual(frappe.db.get_value("US Tax Line", "1120-S 11", "caption"), "Rents")
		self.assertEqual(frappe.db.get_value("US Tax Line", "Sch C 24b", "caption"), "Deductible meals")
		self.assertEqual(frappe.db.get_value("US Tax Line", "1125-A 2", "caption"), "Purchases")
		self.assertEqual(frappe.db.get_value("US Tax Line", "1065 L21", "section"), "Liabilities and equity")
		s_corp = tax_lines.lines_for("S corporation")
		self.assertIn("1120-S L24", s_corp)
		self.assertIn("1125-A 2", s_corp)
		self.assertNotIn("1120 12", s_corp)

	def test_an_account_maps_only_to_a_line_of_its_return(self):
		"""TAX-02."""
		doc = frappe.get_doc("Account", self.rent)
		doc.us_tax_line = "1120 16"
		self.assertRaisesRegex(frappe.ValidationError, "not on the return of a S corporation", doc.save)
		tax_lines.set_account_tax_line(self.misc, "1120-S 5")
		self.assertEqual(frappe.db.get_value("Account", self.misc, "us_tax_line"), "1120-S 5")
		options = [
			r[0]
			for r in tax_lines.get_tax_line_query(
				"US Tax Line", "Rent", "name", 0, 20, {"company": self.company}
			)
		]
		# Only lines of the S corporation return ("Rent" also matches "current")
		self.assertIn("1120-S 11", options)
		self.assertTrue(all(code.startswith("1120-S") for code in options))

	def test_the_trial_balance_by_tax_line_on_accrual_and_cash(self):
		"""US-TAX-01, TAX-03, TAX-05: an S corporation; a sale paid in the next year; an account with
		no line; the total ties to the ledger."""
		frappe.db.set_value("Account", self.misc, "us_tax_line", None)
		paid = self.sale(1000, "2030-03-10", paid_on="2030-04-01")
		self.assertTrue(paid)
		self.sale(400, "2030-11-20", paid_on="2031-01-15")
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		self.journal("2030-05-05", [(self.rent, 300, {}), (cash, -300, {})])
		self.journal("2030-06-06", [(cash, 50, {}), (self.misc, -50, {})])

		accrual = tax_lines.trial_balance(self.company, "2030-01-01", "2030-12-31", "Accrual")
		by_line = {r["tax_line"]: r["amount"] for r in accrual["lines"]}
		self.assertEqual((by_line["1120-S 1a"], by_line["1120-S 11"]), (1400, 300))
		self.assertIn(self.misc, [r["account"] for r in accrual["unmapped"]])
		self.assertEqual(accrual["total_debit"], accrual["total_credit"])

		cash_basis = tax_lines.trial_balance(self.company, "2030-01-01", "2030-12-31", "Cash")
		by_line = {r["tax_line"]: r["amount"] for r in cash_basis["lines"]}
		# The sale of November is paid in 2031: not income of 2030 on the cash basis
		self.assertEqual(by_line["1120-S 1a"], 1000)
		self.assertEqual(cash_basis["total_debit"], cash_basis["total_credit"])
		self.assertIsInstance(cash_basis["exceptions"], list)

	def test_the_chart_of_each_entity_type_has_tax_lines(self):
		"""LOC-07: each kind of the chart is a line of each return; an account with no line gets one by
		its name, and a mapped account keeps its line."""
		from usa_compliance.us_income_tax import chart

		for kind, by_class in chart.KIND_LINES.items():
			for classification, code in by_class.items():
				self.assertIn(code, tax_lines.lines_for(classification), f"{kind} {classification}")
		self.assertEqual(chart.chart_lines("Sole proprietorship")["Office Rent"], "Sch C 20b")
		self.assertNotIn("Cash", chart.chart_lines("Sole proprietorship"))
		abbr = frappe.get_cached_value("Company", self.company, "abbr")
		frappe.db.set_value("Account", f"Office Rent - {abbr}", "us_tax_line", None)
		frappe.db.set_value("Account", f"Salary - {abbr}", "us_tax_line", "1120-S 7")
		self.assertGreater(chart.apply_chart_tax_lines(self.company), 10)
		self.assertEqual(frappe.db.get_value("Account", f"Office Rent - {abbr}", "us_tax_line"), "1120-S 11")
		self.assertEqual(frappe.db.get_value("Account", f"Salary - {abbr}", "us_tax_line"), "1120-S 7")

	def test_a_subtracted_line_shows_positive(self):
		"""Review 2 m2: the form prints "Less ..." lines as positive amounts that it subtracts."""
		self.assertTrue(tax_lines.is_subtracted({"caption": "Less accumulated depreciation"}))
		self.assertTrue(tax_lines.is_subtracted({"caption": "Returns and allowances"}))
		self.assertFalse(tax_lines.is_subtracted({"caption": "Rents"}))
		self.assertEqual(frappe.db.get_value("US Tax Line", "1065 L9b", "tax_year"), 2025)

	def test_the_csv_export(self):
		"""TAX-04."""
		self.sale(250, "2032-02-02")
		frappe.local.response = frappe._dict()
		tax_lines.export_tax_line_trial_balance(self.company, "2032-01-01", "2032-12-31", "Accrual")
		content = frappe.local.response["filecontent"]
		self.assertIn("Form,Part,Line,Caption,Section,Account,Amount,Basis", content.splitlines()[0])
		self.assertIn("Form 1120-S,Page 1,1a,Gross receipts or sales,Income", content)
		self.assertEqual(frappe.local.response["type"], "download")


class TestBookTaxAndMethod(IncomeTaxCase):
	def as_c_corporation(self):
		# The worksheets are the Form 1120 schedules (review 1 M1); the tax lines of the accounts
		# are not read by them
		frappe.db.set_value("Company", self.company, "us_tax_classification", "C corporation")
		frappe.clear_cache(doctype="Company")

	@source("SRC-ITR-01")
	def test_the_schedule_m1_worksheet(self):
		"""TAX-06: half of the meals are not deductible; tax-exempt interest is not taxable income."""
		self.as_c_corporation()
		frappe.db.set_value(
			"Account",
			self.meals,
			{"us_book_tax_tag": "M-1 5c Travel and entertainment", "us_book_tax_percent": 50},
		)
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		interest = account(self.company, "_IT Muni Interest", "Income", tax_line="1120-S 5")
		frappe.db.set_value("Account", interest, "us_book_tax_tag", "M-1 7a Tax-exempt interest")
		self.journal("2033-02-01", [(cash, 10000, {}), (self.sales, -10000, {})])
		self.journal("2033-02-02", [(self.meals, 400, {}), (cash, -400, {})])
		self.journal("2033-02-03", [(cash, 100, {}), (interest, -100, {})])
		frappe.get_doc(
			{
				"doctype": "US Book Tax Adjustment",
				"company": self.company,
				"tax_year": 2033,
				"m1_line": "8a Depreciation",
				"amount": 700,
				"description": "Tax depreciation above book",
			}
		).insert(ignore_permissions=True)
		m1 = {r["line"]: r["amount"] for r in book_tax.schedule_m1(self.company, 2033)["rows"]}
		self.assertEqual(m1["1"], 9700)
		self.assertEqual((m1["5c"], m1["7a"], m1["8a"]), (200, 100, 700))
		self.assertEqual((m1["6"], m1["9"], m1["10"]), (9900, 800, 9100))

	def test_other_items_and_the_cash_method_on_schedule_m1(self):
		"""Review 4 J1, J3: fines that are not deductible are an itemized line 5 item; a company on
		the core Cash method gets the method difference of the year (an unpaid sale) on line 8."""
		from unittest.mock import patch

		from erpnext.accounts import cash_basis

		self.as_c_corporation()
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		fines = account(self.company, "_IT Fines", "Expense")
		frappe.db.set_value(
			"Account",
			fines,
			"us_book_tax_tag",
			"M-1 5 Expenses recorded on books this year not deducted on this return (itemize)",
		)
		self.journal("2045-03-01", [(fines, 1000, {}), (cash, -1000, {})])
		self.sale(800, "2045-12-15")
		before = {r["line"]: r["amount"] for r in book_tax.schedule_m1(self.company, 2045)["rows"]}
		self.assertEqual(before["5"], 1000)
		with patch.object(cash_basis, "CASH_METHOD_COUNTRIES", ("United States",)):
			method_change.set_method_from_migration(self.company, "Cash")
			cash_m1 = {r["line"]: r["amount"] for r in book_tax.schedule_m1(self.company, 2045)["rows"]}
			method_change.set_method_from_migration(self.company, "Accrual")
		self.assertEqual(flt(cash_m1["8"] - before["8"], 2), 800)
		self.assertEqual(flt(before["10"] - cash_m1["10"], 2), 800)

	def test_tags_fit_the_account_and_the_period_is_in_order(self):
		"""Review 4 m2, m7."""
		doc = frappe.get_doc("Account", self.rent)
		doc.us_book_tax_tag = "M-2 5a Cash"
		self.assertRaisesRegex(frappe.ValidationError, "equity account", doc.save)
		doc.reload()
		doc.us_book_tax_tag = "M-1 5c Travel and entertainment"
		doc.us_book_tax_percent = 150
		self.assertRaisesRegex(frappe.ValidationError, "0 to 100", doc.save)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"after the To date",
			tax_lines.get_tax_line_trial_balance,
			self.company,
			"2030-12-31",
			"2030-01-01",
		)

	def test_the_schedule_m2_worksheet(self):
		"""TAX-07: retained earnings on the Schedule L line, net income, cash distributions, other
		decreases."""
		self.as_c_corporation()
		retained = account(self.company, "_IT Retained", "Equity", tax_line="1120 L25")
		# Other tests of the class post income in earlier years: the test reads the change it makes
		before = {
			r["line"]: r["amount"] for r in book_tax.schedule_m2(self.company, 2035, ("1120 L25",))["rows"]
		}
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		distributions = account(self.company, "_IT Distributions", "Equity", tax_line="1120 L25")
		frappe.db.set_value("Account", distributions, "us_book_tax_tag", "M-2 5a Cash")
		self.journal("2034-12-31", [(cash, 5000, {}), (retained, -5000, {})])
		self.journal("2035-03-01", [(cash, 2000, {}), (self.sales, -2000, {})])
		self.journal("2035-06-01", [(distributions, 800, {}), (cash, -800, {})])
		frappe.get_doc(
			{
				"doctype": "US Book Tax Adjustment",
				"company": self.company,
				"tax_year": 2035,
				"m1_line": "M-2 6 Other decreases",
				"amount": 100,
				"description": "Prior year correction",
			}
		).insert(ignore_permissions=True)
		after = {
			r["line"]: r["amount"] for r in book_tax.schedule_m2(self.company, 2035, ("1120 L25",))["rows"]
		}
		m2 = {line: flt(after[line] - before[line], 2) for line in after}
		self.assertEqual((m2["1"], m2["2"], m2["5a"], m2["6"], m2["8"]), (5000, 2000, 800, 100, 6100))
		# An S corporation gets no Form 1120 worksheet
		frappe.db.set_value("Company", self.company, "us_tax_classification", "S corporation")
		frappe.clear_cache(doctype="Company")
		self.assertFalse(book_tax.get_book_tax_worksheets(self.company, 2035)["applies"])

	@source("SRC-IRS-25")
	def test_the_gross_receipts_test_of_section_448c(self):
		"""TAX-08: the average of the 3 prior years against the amount of the year (a test value)."""
		clear_tax_year_values(method_change.GROSS_RECEIPTS_KEY)
		set_tax_year_value(method_change.GROSS_RECEIPTS_KEY, 32000000, tax_year=2026)
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		for year, amount in ((2023, 30000000), (2024, 33000000), (2025, 36000000)):
			self.journal(f"{year}-06-30", [(cash, amount, {}), (self.sales, -amount, {})])
		test = method_change.gross_receipts_test(self.company, 2026)
		self.assertEqual((test["average"], test["threshold"], test["meets"]), (33000000, 32000000, False))

	def test_a_closed_year_keeps_its_income(self):
		"""Review 1 B1, M9: a Period Closing Voucher does not empty the tax lines, the worksheets, the
		448(c) receipts or the 481(a) adjustment; the trial balance ties to the core Trial Balance."""
		from erpnext.accounts.report.trial_balance.trial_balance import execute as core_trial_balance

		self.as_c_corporation()
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		self.journal("2046-04-01", [(cash, 1000, {}), (self.sales, -1000, {})])
		self.sale(500, "2046-11-15")
		closing = account(self.company, "_IT Closing", "Equity", tax_line="1120 L25")
		distributions = account(self.company, "_IT Distributions 3", "Equity", tax_line="1120 L25")
		frappe.db.set_value("Account", distributions, "us_book_tax_tag", "M-2 5a Cash")
		self.journal("2046-06-01", [(distributions, 100, {}), (cash, -100, {})])
		fiscal_year = frappe.db.get_value("Fiscal Year", {"year_start_date": "2046-01-01"})
		pcv = frappe.get_doc(
			{
				"doctype": "Period Closing Voucher",
				"company": self.company,
				"transaction_date": "2046-12-31",
				"fiscal_year": fiscal_year,
				"period_start_date": "2046-01-01",
				"period_end_date": "2046-12-31",
				"closing_account_head": closing,
				"remarks": "Close 2046",
			}
		).insert(ignore_permissions=True)
		pcv.submit()
		# The other tests of the class post in earlier years: the books open again at the end
		self.addCleanup(lambda: frappe.get_doc("Period Closing Voucher", pcv.name).cancel())
		frappe.db.set_value("Account", self.sales, "us_tax_line", "1120 1a")
		data = tax_lines.trial_balance(self.company, "2046-01-01", "2046-12-31")
		lines = {r["tax_line"]: r["amount"] for r in data["lines"]}
		self.assertEqual(lines["1120 1a"], 1500)
		self.assertEqual(data["total_debit"], data["total_credit"])
		m1 = {r["line"]: r["amount"] for r in book_tax.schedule_m1(self.company, 2046)["rows"]}
		self.assertEqual(m1["1"], 1500)
		self.assertEqual(method_change.gross_receipts(self.company, 2046), 1500)
		self.assertEqual(method_change.adjustment_481a(self.company, 2047)["total"], -500)
		balances = tax_lines.account_balances(self.company, "2046-01-01", "2046-12-31")
		core = core_trial_balance(
			frappe._dict(
				company=self.company,
				fiscal_year=fiscal_year,
				from_date="2046-01-01",
				to_date="2046-12-31",
				show_net_values=1,
			)
		)[1]
		core_sales = next(r for r in core if r.get("account") == self.sales)
		self.assertEqual(-balances[self.sales], flt(core_sales["credit"]) - flt(core_sales["debit"]))
		# Review 2 B1, B2: the next year's M-2 opens with the closing dated the last day of 2046,
		# and its distributions are those of 2047 only
		self.journal("2047-03-01", [(cash, 2000, {}), (self.sales, -2000, {})])
		self.journal("2047-06-01", [(distributions, 300, {}), (cash, -300, {})])
		m2 = {r["line"]: r["amount"] for r in book_tax.schedule_m2(self.company, 2047, ("1120 L25",))["rows"]}
		self.assertEqual((m2["1"], m2["2"], m2["5a"], m2["8"]), (1400, 2000, 300, 3100))

	def test_the_m2_worksheet_over_two_years(self):
		"""Review 2 M1: the income of a year that nobody closed is retained earnings on Schedule L."""
		self.as_c_corporation()
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		distributions = account(self.company, "_IT Distributions 2", "Equity", tax_line="1120 L25")
		frappe.db.set_value("Account", distributions, "us_book_tax_tag", "M-2 5a Cash")
		frappe.db.set_value("Account", self.sales, "us_tax_line", "1120 1a")
		# Other tests of the class post income in earlier years: the test reads the change it makes
		lines_before = {
			r["tax_line"]: r["amount"]
			for r in tax_lines.trial_balance(self.company, "2049-01-01", "2049-12-31")["lines"]
		}
		self.journal("2048-03-01", [(cash, 1000, {}), (self.sales, -1000, {})])
		self.journal("2048-06-01", [(distributions, 100, {}), (cash, -100, {})])
		self.journal("2049-03-01", [(cash, 2000, {}), (self.sales, -2000, {})])
		self.journal("2049-06-01", [(distributions, 300, {}), (cash, -300, {})])
		data = tax_lines.trial_balance(self.company, "2049-01-01", "2049-12-31")
		lines = {r["tax_line"]: r["amount"] for r in data["lines"]}
		self.assertEqual(flt(lines["1120 L25"] - lines_before.get("1120 L25", 0), 2), 600)
		self.assertEqual(data["total_debit"], data["total_credit"])

	def test_distributions_closed_into_retained_earnings(self):
		"""Review 3 B1: a year-end entry that closes the dividends account into retained earnings is
		not a distribution; the dividends of the year stay on M-2 line 5a."""
		self.as_c_corporation()
		cash = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}
		)
		retained = account(self.company, "_IT Retained 4", "Equity", tax_line="1120 L25")
		dividends = account(self.company, "_IT Dividends 4", "Equity", tax_line="1120 L25")
		frappe.db.set_value(
			"Account", dividends, {"us_book_tax_tag": "M-2 5a Cash", "us_book_tax_percent": 0}
		)
		before = {
			r["line"]: r["amount"] for r in book_tax.schedule_m2(self.company, 2039, ("1120 L25",))["rows"]
		}
		self.journal("2039-03-01", [(cash, 5000, {}), (self.sales, -5000, {})])
		self.journal("2039-06-01", [(dividends, 300, {}), (cash, -300, {})])
		self.journal("2039-12-31", [(retained, 300, {}), (dividends, -300, {})])
		after = {
			r["line"]: r["amount"] for r in book_tax.schedule_m2(self.company, 2039, ("1120 L25",))["rows"]
		}
		m2 = {line: flt(after[line] - before[line], 2) for line in after}
		# A part of 0 is all of the amount (a Percent field stores an empty value as 0)
		self.assertEqual((m2["2"], m2["5a"], m2["8"]), (5000, 300, 4700))

	@source("SRC-ITR-07")
	def test_the_section_481a_adjustment_and_its_spread(self):
		"""TAX-08: an unpaid sale before the year of change is income that the cash method takes
		back (negative, 1 year); an unpaid bill is the other way (positive, 4 years)."""
		self.sale(1200, "2036-11-01")
		adjustment = method_change.adjustment_481a(self.company, 2037)
		self.assertEqual(adjustment["total"], -1200)
		self.assertEqual(method_change.spread(-1200, 2037), [{"tax_year": 2037, "amount": -1200}])
		spread = method_change.spread(100000, 2037)
		self.assertEqual([r["amount"] for r in spread], [25000, 25000, 25000, 25000])
		self.assertEqual([r["tax_year"] for r in spread], [2037, 2038, 2039, 2040])
		self.assertEqual(
			method_change.spread(40000, 2037, elect_one_year=True), [{"tax_year": 2037, "amount": 40000}]
		)
		self.assertRaisesRegex(frappe.ValidationError, "less than", method_change.spread, 60000, 2037, True)

	def test_inventory_as_supplies_waits_for_the_core(self):
		"""TAX-10: the field is refused until the core has the cash basis inventory (C13, O9)."""
		self.assertFalse(method_change.inventory_cash_method_available())
		doc = frappe.get_doc("Company", self.company)
		doc.us_inventory_cash_method = 1
		self.assertRaisesRegex(frappe.ValidationError, "471", doc.save)

	def test_a_migration_sets_the_core_method(self):
		"""LOC-10: the QuickBooks reporting basis sets the core accounting method (with the core rollout
		of the cash method on for the United States, as the core tests do)."""
		from unittest.mock import patch

		from erpnext.accounts import cash_basis

		with patch.object(cash_basis, "CASH_METHOD_COUNTRIES", ("United States",)):
			self.migration_sets_the_core_method()

	def migration_sets_the_core_method(self):
		self.assertEqual(method_change.set_method_from_migration(self.company, "Cash"), "Cash")
		self.assertEqual(frappe.db.get_value("Company", self.company, "accounting_method"), "Cash")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Accrual or Cash",
			method_change.set_method_from_migration,
			self.company,
			"Modified",
		)
		method_change.set_method_from_migration(self.company, "accrual")
