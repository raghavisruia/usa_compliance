"""P11 (PAY-01 to PAY-03): payroll journal import.

US-PAY-01: the same Gusto run imported twice: the second import is refused with a link to the first
Journal Entry. US-PAY-02: one sample file for each of the 4 providers imports to the expected Journal
Entry (hand-made samples, DEC-187). Fixed dates; the tests make their own company and accounts.
"""

import os
from datetime import datetime

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.utils import make_company, set_area

COMPANY = "_Test Payroll Co"
FIXTURES = os.path.join(
	os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "tests", "fixtures", "payroll"
)


def account(name: str, root: str, account_type: str = "") -> str:
	existing = frappe.db.get_value("Account", {"company": COMPANY, "account_name": name})
	if existing:
		return existing
	parent = frappe.db.get_value(
		"Account", {"company": COMPANY, "is_group": 1, "root_type": root}, order_by="lft desc"
	)
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"parent_account": parent,
				"company": COMPANY,
				"account_type": account_type,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def attach(name: str) -> str:
	with open(os.path.join(FIXTURES, name), "rb") as fh:
		content = fh.read()
	return (
		frappe.get_doc({"doctype": "File", "file_name": name, "content": content, "is_private": 1})
		.insert(ignore_permissions=True)
		.file_url
	)


class TestPayrollImport(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_payroll_import", True)
		make_company(COMPANY, abbr="_TPAY")
		cls.wages = account("_Test Wages", "Expense")
		cls.taxes = account("_Test Payroll Taxes", "Expense")
		cls.withheld = account("_Test Taxes Withheld", "Liability")
		cls.fica = account("_Test FICA Payable", "Liability")
		cls.clearing = account("_Test Payroll Clearing", "Asset")
		cls.office = cls.cost_center("_Test Office")
		cls.shop = cls.cost_center("_Test Shop")
		if not frappe.db.exists("Project", {"project_name": "_Test PAY Project"}):
			frappe.get_doc(
				{"doctype": "Project", "project_name": "_Test PAY Project", "company": COMPANY}
			).insert()

	def setUp(self):
		# Each test imports its runs: the runs of an earlier test of the class are cancelled
		for name in frappe.get_all(
			"Payroll Journal Import", {"company": COMPANY, "docstatus": 1}, pluck="name"
		):
			frappe.get_doc("Payroll Journal Import", name).cancel()

	@classmethod
	def cost_center(cls, name):
		existing = frappe.db.get_value("Cost Center", {"company": COMPANY, "cost_center_name": name})
		if existing:
			return existing
		parent = frappe.db.get_value("Cost Center", {"company": COMPANY, "is_group": 1})
		return (
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": name,
					"parent_cost_center": parent,
					"company": COMPANY,
				}
			)
			.insert()
			.name
		)

	def make_map(self, provider: str, columns: dict, rows: list) -> str:
		name = frappe.db.get_value("Payroll Provider Map", {"provider": provider, "company": COMPANY})
		if name:
			frappe.delete_doc("Payroll Provider Map", name, force=True)
		return (
			frappe.get_doc(
				{
					"doctype": "Payroll Provider Map",
					"provider": provider,
					"company": COMPANY,
					**columns,
					"rows": [
						{
							**dict(
								zip(
									("provider_category", "account", "department", "cost_center", "project"),
									r,
									strict=False,
								)
							),
							"ignore": int(r[1] is None),
						}
						for r in rows
					],
				}
			)
			.insert()
			.name
		)

	def import_run(self, provider_map: str, file_name: str):
		doc = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": provider_map,
				"file": attach(file_name),
			}
		).insert()
		doc.submit()
		return doc

	def entry(self, doc) -> list:
		return sorted(
			(
				r.account,
				r.cost_center,
				r.project or "",
				r.debit_in_account_currency,
				r.credit_in_account_currency,
			)
			for r in frappe.get_doc("Journal Entry", doc.journal_entry).accounts
		)

	def gusto_map(self):
		return self.make_map(
			"Gusto",
			{
				"date_column": "Check Date",
				"run_column": "Payroll ID",
				"category_column": "Account",
				"department_column": "Department",
				"debit_column": "Debit",
				"credit_column": "Credit",
			},
			[
				("Gross wages", self.wages, "Shop", self.shop),
				("Employer taxes", self.taxes, "Shop", self.shop),
				("Federal income tax withheld", self.withheld),
				("FICA withheld", self.fica),
				("Employer FICA payable", self.fica),
				("Net pay", self.clearing),
			],
		)

	def test_a_gusto_run_imported_twice_is_refused(self):
		"""US-PAY-01, PAY-02."""
		provider_map = self.gusto_map()
		first = self.import_run(provider_map, "gusto_journal.csv")
		self.assertEqual(str(first.pay_date), "2026-03-13")
		self.assertEqual((first.run_label, first.status), ("GUSTO-RUN-0313", "Imported"))
		second = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": provider_map,
				"file": attach("gusto_journal.csv"),
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, first.journal_entry, second.insert)
		# A cancelled import frees its run
		first.cancel()
		self.assertEqual(frappe.db.get_value("Journal Entry", first.journal_entry, "docstatus"), 2)
		self.import_run(provider_map, "gusto_journal.csv")

	def test_one_sample_of_each_provider(self):
		"""US-PAY-02, PAY-03: the expected Journal Entry of each provider's sample."""
		gusto = self.import_run(self.gusto_map(), "gusto_journal.csv")
		dcc = frappe.get_cached_value("Company", COMPANY, "cost_center")
		self.assertEqual(
			self.entry(gusto),
			sorted(
				[
					(self.wages, self.shop, "", 5000.0, 0.0),
					(self.taxes, self.shop, "", 382.5, 0.0),
					(self.withheld, dcc, "", 0.0, 600.0),
					(self.fica, dcc, "", 0.0, 765.0),
					(self.clearing, dcc, "", 0.0, 4017.5),
				]
			),
		)
		adp = self.import_run(
			self.make_map(
				"ADP RUN",
				{
					"header_row": 2,
					"date_column": "Pay Date",
					"category_column": "Payroll Item",
					"employee_column": "Employee Name",
					"project_column": "Job",
					"amount_column": "Amount",
				},
				[
					("Salary", self.wages),
					("Federal Withholding", self.withheld),
					("Net Pay Clearing", self.clearing),
				],
			),
			"adp_run_gl.csv",
		)
		self.assertEqual(
			self.entry(adp),
			sorted(
				[
					(
						self.wages,
						dcc,
						frappe.db.get_value("Project", {"project_name": "_Test PAY Project"}),
						3000.0,
						0.0,
					),
					(self.wages, dcc, "", 2000.0, 0.0),
					(self.withheld, dcc, "", 0.0, 450.0),
					(self.clearing, dcc, "", 0.0, 4550.0),
				]
			),
		)
		self.assertTrue(adp.run_label.startswith("2026-03-20:"))
		# Review 1 B2: the same ADP run saved with CRLF line ends and another banner line is refused
		with open(os.path.join(FIXTURES, "adp_run_gl.csv"), "rb") as fh:
			copy = (
				fh.read().replace(b"\n", b"\r\n").replace(b"Report: General Ledger", b"Report: GL export 2")
			)
		url = (
			frappe.get_doc({"doctype": "File", "file_name": "adp_copy.csv", "content": copy, "is_private": 1})
			.insert()
			.file_url
		)
		again = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": adp.provider_map,
				"file": url,
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, adp.journal_entry, again.insert)
		paychex = self.import_run(
			self.make_map(
				"Paychex Flex",
				{
					"date_column": "Check Date",
					"category_column": "GL Description",
					"department_column": "Cost Center",
					"debit_column": "Debit Amount",
					"credit_column": "Credit Amount",
				},
				[
					("Wages - Regular", self.wages, "Shop", self.shop),
					("Wages - Regular", self.wages, "Office", self.office),
					("Taxes Withheld", self.withheld),
					("Direct Deposit", self.clearing),
				],
			),
			"paychex_flex_gl.csv",
		)
		self.assertEqual(
			self.entry(paychex),
			sorted(
				[
					(self.wages, self.shop, "", 2500.0, 0.0),
					(self.wages, self.office, "", 1500.0, 0.0),
					(self.withheld, dcc, "", 0.0, 400.0),
					(self.clearing, dcc, "", 0.0, 3600.0),
				]
			),
		)
		quickbooks = self.import_run(
			self.make_map(
				"QuickBooks Payroll",
				{
					"date_column": "Date",
					"category_column": "Account",
					"employee_column": "Name",
					"debit_column": "Debit",
					"credit_column": "Credit",
				},
				[
					("Payroll Expenses:Wages", self.wages),
					("Payroll Liabilities:Federal Taxes (941/944)", self.withheld),
					("Checking", self.clearing),
				],
			),
			"quickbooks_payroll.csv",
		)
		self.assertEqual(
			self.entry(quickbooks),
			sorted(
				[
					(self.wages, dcc, "", 1800.0, 0.0),
					(self.withheld, dcc, "", 0.0, 250.0),
					(self.clearing, dcc, "", 0.0, 1550.0),
				]
			),
		)

	def test_amounts_dates_ignored_rows_and_files(self):
		"""Review 1 B1, M3, M4, m5: amount styles; a spreadsheet date cell; a total row left out; a
		private file of another document is not read; a non-US company is refused."""
		from frappe.utils.xlsxutils import make_xlsx

		from usa_compliance.us_payroll_import import journal_import

		for text, value in (
			("$-1,234.50", -1234.5),
			("1,234.50-", -1234.5),
			("1,234.50 CR", -1234.5),
			("(9.10)", -9.1),
			("$12.00", 12.0),
		):
			self.assertEqual(journal_import.amount(text), value, text)
		for text in ("1.2.3", "--5", "(-5)", "-5 CR", "-5-", "$$5", "(5", "1,2,3"):
			self.assertRaisesRegex(frappe.ValidationError, "not an amount", journal_import.amount, text)
		self.assertEqual(journal_import.cell(datetime(2026, 3, 13)), "2026-03-13")
		provider_map = self.make_map(
			"Other",
			{"date_column": "Date", "category_column": "Item", "amount_column": "Amount"},
			[("Wages", self.wages), ("Net pay", self.clearing), ("Total", None)],
		)
		book = make_xlsx(
			[
				["Date", "Item", "Amount"],
				[datetime(2026, 5, 1), "Wages", 100],
				[datetime(2026, 5, 1), "Net pay", -100],
				[datetime(2026, 5, 1), "Total", 200],
			],
			"Payroll",
		)
		url = (
			frappe.get_doc(
				{
					"doctype": "File",
					"file_name": "other_run.xlsx",
					"content": book.getvalue(),
					"is_private": 1,
				}
			)
			.insert()
			.file_url
		)
		doc = self.import_run_url(provider_map, url)
		self.assertEqual((str(doc.pay_date), doc.total_debit), ("2026-05-01", 100.0))
		other = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "secret.csv",
				"content": b"a,b\n1,2\n",
				"is_private": 1,
				"attached_to_doctype": "User",
				"attached_to_name": "Administrator",
			}
		).insert(ignore_permissions=True)
		user = "_test_payroll_am@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "Payroll",
					"roles": [{"role": "Accounts Manager"}],
				}
			).insert(ignore_permissions=True)
		probe = frappe._dict(file=other.file_url, name="new", provider_map=provider_map, company=COMPANY)
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, journal_import.file_content, probe)
		finally:
			frappe.set_user("Administrator")
		make_company("_Test Payroll Canada", country="Canada", abbr="_TPCA")
		bad = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": "_Test Payroll Canada",
				"provider_map": provider_map,
				"file": url,
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "US company", bad.insert)

	def import_run_url(self, provider_map: str, url: str):
		doc = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": provider_map,
				"file": url,
			}
		).insert()
		doc.submit()
		return doc

	def test_an_unmapped_category_and_a_wrong_column(self):
		"""PAY-01: each category needs a row of the map; the map names columns of the file."""
		provider_map = self.make_map(
			"Gusto",
			{
				"date_column": "Check Date",
				"run_column": "Payroll ID",
				"category_column": "Account",
				"debit_column": "Debit",
				"credit_column": "Credit",
			},
			[("Gross wages", self.wages)],
		)
		doc = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": provider_map,
				"file": attach("gusto_journal.csv"),
			}
		)
		# Review 2 M1: the draft saves with its problem; the submit stops on it
		doc.insert()
		self.assertIn("Map these categories", doc.problems)
		self.assertRaisesRegex(frappe.ValidationError, "Map these categories", doc.submit)
		frappe.db.set_value("Payroll Provider Map", provider_map, "date_column", "Pay Day")
		doc.reload()
		doc.save()
		self.assertIn("no column", doc.problems)

	def test_off_cycle_runs_and_map_checks(self):
		"""Review 2 M2: a second run on one pay date needs Off-Cycle Run; the same run stays refused;
		the map refuses a cost center of another company and a payable account; a negative debit is a
		credit; a message gives the line of the file."""
		from usa_compliance.us_payroll_import import journal_import

		provider_map = self.make_map(
			"Other",
			{
				"date_column": "Date",
				"category_column": "Item",
				"debit_column": "Debit",
				"credit_column": "Credit",
			},
			[("Wages", self.wages), ("Net pay", self.clearing)],
		)

		def upload(name, text):
			return (
				frappe.get_doc(
					{"doctype": "File", "file_name": name, "content": text.encode(), "is_private": 1}
				)
				.insert()
				.file_url
			)

		first = self.import_run_url(
			provider_map,
			upload("run_a.csv", "Date,Item,Debit,Credit\n2026-06-05,Wages,100,\n2026-06-05,Net pay,,100\n"),
		)
		bonus = upload(
			"run_b.csv", "Date,Item,Debit,Credit\n2026-06-05,Wages,50,\n2026-06-05,Net pay,(50),\n"
		)
		doc = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": provider_map,
				"file": bonus,
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "Off-Cycle Run", doc.insert)
		doc.off_cycle = 1
		doc.insert()
		self.assertEqual([(line.debit, line.credit) for line in doc.lines], [(50.0, 0.0), (0.0, 50.0)])
		same = frappe.get_doc(
			{
				"doctype": "Payroll Journal Import",
				"company": COMPANY,
				"provider_map": provider_map,
				"off_cycle": 1,
				"file": upload(
					"run_a2.csv", "Date,Item,Debit,Credit\n2026-06-05,Wages,100,\n\n2026-06-05,Net pay,,100\n"
				),
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, first.journal_entry, same.insert)
		# Review 3 M1, m3, m4: a column twice in the header, a file that is not CSV or XLSX, an amount
		# with no category
		for name, text, message in (
			("twice.csv", "Date,Item,Debit,Debit,Credit\n2026-06-07,Wages,1,2,\n", "more than one time"),
			("broken.xlsx", "not a spreadsheet", "not a CSV or an XLSX"),
			(
				"nocat.csv",
				"Date,Item,Debit,Credit\n2026-06-08,Wages,100,\n2026-06-08,Net pay,,100\n2026-06-08,,500,\n2026-06-08,,,500\n",
				"no category on line 4",
			),
		):
			probe = frappe._dict(
				file=upload(name, text), name="new", provider_map=provider_map, company=COMPANY
			)
			self.assertRaisesRegex(frappe.ValidationError, message, journal_import.parse, probe)
		bad_line = frappe._dict(
			file=upload("run_c.csv", "Date,Item,Debit,Credit\n\n\n2026-06-06,Wages,1.2.3,\n"),
			name="new",
			provider_map=provider_map,
			company=COMPANY,
		)
		self.assertRaisesRegex(frappe.ValidationError, "Line 4", journal_import.parse, bad_line)
		make_company("_Test Payroll Other US", abbr="_TPOU")
		other_cc = frappe.db.get_value("Cost Center", {"company": "_Test Payroll Other US", "is_group": 0})
		payable = frappe.get_cached_value("Company", COMPANY, "default_payable_account")
		for row in (("Wages", self.wages, None, other_cc), ("Wages", payable)):
			bad = frappe.get_doc(
				{
					"doctype": "Payroll Provider Map",
					"provider": "Paychex Flex",
					"company": COMPANY,
					"date_column": "Date",
					"category_column": "Item",
					"amount_column": "Amount",
					"rows": [
						dict(
							zip(
								("provider_category", "account", "department", "cost_center"),
								row,
								strict=False,
							)
						)
					],
				}
			)
			self.assertRaises(frappe.ValidationError, bad.insert)
