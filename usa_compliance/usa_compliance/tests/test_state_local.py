"""P10 (SL-01 to SL-04, OTH-01 to OTH-03): state, local and other federal reports.

US-SL-01: a stale vendor check of $150 to an owner in Colorado is reportable when the Colorado period
ends, the report moves it to the liability, and the NAUPA II file equals the golden file.
US-OTH-01: cash of $7,000 and $5,400 from one payer within 12 months makes a Form 8300 case with its
due date. Fixed dates; the tests make their own company, parties and documents.
"""

import os
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate

from usa_compliance.tests.utils import make_company, set_area, source
from usa_compliance.us_information_returns import form_8300
from usa_compliance.us_state_and_local import gross_receipts, naupa, unclaimed

COMPANY = "_Test State Local Co"
BANK = "_Test SL Bank"
GOLDEN = os.path.join(
	os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
	"tests",
	"golden",
	"2026",
	"naupa_ii_colorado.txt",
)
CHECK_MODE = "_Test SL Check"


def account(name: str, parent_type: str, account_type: str = "", root: str = "Liability") -> str:
	abbr = frappe.get_cached_value("Company", COMPANY, "abbr")
	existing = frappe.db.get_value("Account", {"company": COMPANY, "account_name": name})
	if existing:
		return existing
	parent = frappe.db.get_value(
		"Account", {"company": COMPANY, "is_group": 1, "account_type": parent_type}
	) or frappe.db.get_value(
		"Account", {"company": COMPANY, "is_group": 1, "root_type": root}, order_by="lft desc"
	)
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"account_type": account_type,
				"parent_account": parent,
				"company": COMPANY,
			}
		)
		.insert(ignore_permissions=True)
		.name
		or f"{name} - {abbr}"
	)


def address(
	title: str, link_doctype: str, link_name: str, state: str, city: str, zip_code: str, company=False
):
	name = frappe.db.get_value("Address", {"address_title": title})
	if name:
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": title,
				"address_type": "Billing",
				"address_line1": "100 Test Plaza" if company else "25 Main Street",
				"city": city,
				"country": "United States",
				"us_state_code": state,
				"pincode": zip_code,
				"is_your_company_address": int(company),
				"is_primary_address": 1,
				"links": [{"link_doctype": link_doctype, "link_name": link_name}],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def party(doctype: str, name: str, state: str = "CO", **values) -> str:
	if not frappe.db.exists(doctype, name):
		group = "supplier_group" if doctype == "Supplier" else "customer_group"
		frappe.get_doc(
			{
				"doctype": doctype,
				f"{doctype.lower()}_name": name,
				group: frappe.db.get_value(f"{doctype} Group", {"is_group": 0}, "name"),
				f"{doctype.lower()}_type": "Company",
				**values,
			}
		).insert(ignore_permissions=True)
	address(
		f"{name} address",
		doctype,
		name,
		state,
		"Pueblo" if state == "CO" else "Austin",
		"81003" if state == "CO" else "73301",
	)
	return name


class TestStateLocal(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book
		from frappe.utils.password import set_encrypted_password

		for area in ("enable_state_local", "enable_payee_tax", "enable_checks"):
			set_area(area, True)
		make_company(COMPANY, abbr="_TSL")
		set_encrypted_password("Company", COMPANY, "04-5550010", "us_ein")
		address(f"{COMPANY} office", "Company", COMPANY, "CO", "Denver", "80202", company=True)
		cls.liability = account("_Test Unclaimed Property", "", root="Liability")
		frappe.db.set_value("Company", COMPANY, "us_unclaimed_property_account", cls.liability)
		cls.ledger = account("_Test SL Checking", "Bank", account_type="Bank", root="Asset")
		if not frappe.db.exists("Bank", BANK):
			frappe.get_doc({"doctype": "Bank", "bank_name": BANK}).insert()
		cls.bank_account = frappe.db.get_value("Bank Account", {"account": cls.ledger}) or (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "_Test SL Checking",
					"bank": BANK,
					"is_company_account": 1,
					"company": COMPANY,
					"account": cls.ledger,
				}
			)
			.insert()
			.name
		)
		cls.book = make_cheque_book(cls.bank_account, "007001", "007030").name
		if not frappe.db.exists("Mode of Payment", CHECK_MODE):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": CHECK_MODE, "type": "Bank"}
			).insert()
		frappe.db.set_value("Mode of Payment", CHECK_MODE, "requires_cheque_book", 1)
		cls.vendor = party("Supplier", "_Test SL Vendor")
		# The rules of the stored data (the tests do not use the rows of the site)
		frappe.db.delete("Unclaimed Property Rule")
		unclaimed.sync_shipped_rules()
		# The retention periods of the sources (not the rows of the site)
		from usa_compliance import retention

		settings = frappe.get_single("USA Compliance Settings")
		settings.set("record_retention", retention.default_rules())
		settings.save(ignore_permissions=True)

	def check(self, amount: float, cheque_no: str, posting_date: str = "2026-03-02"):
		payable = frappe.get_cached_value("Company", COMPANY, "default_payable_account")
		pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"company": COMPANY,
				"posting_date": posting_date,
				"party_type": "Supplier",
				"party": self.vendor,
				"paid_from": self.ledger,
				"paid_to": payable,
				"paid_amount": amount,
				"received_amount": amount,
				"mode_of_payment": CHECK_MODE,
				"bank_account": self.bank_account,
				"cheque_book": self.book,
				"reference_no": cheque_no,
				"reference_date": posting_date,
			}
		)
		pe.insert()
		pe.submit()
		return frappe.db.get_value("Cheque", {"payment_entry": pe.name}), pe

	@source("SRC-STL-01", "SRC-STL-02")
	def test_a_stale_colorado_check_is_reported_and_escheated(self):
		"""US-SL-01. The stored Colorado period of a vendor payment is 3 years (DEC-175): a check of
		2026-03-02 is presumed abandoned on 2029-03-02, in the report due November 1, 2029."""
		cheque, payment = self.check(150, "007001")
		before = unclaimed.properties(COMPANY, "2028-06-30", "CO")
		row = next(p for p in before if p.reference_name == cheque)
		self.assertEqual((row.state, row.property_type, row.dormancy_years), ("CO", "CK13", 3.0))
		self.assertEqual(row.dormant_on, getdate("2029-03-02"))
		self.assertFalse(row.reportable)

		report = frappe.get_doc(
			{
				"doctype": "Unclaimed Property Report",
				"company": COMPANY,
				"state": "CO",
				"report_year": 2029,
				"as_of_date": "2029-06-30",
			}
		).insert()
		report.get_items()
		# Other tests of the class may leave a customer credit of the state: this report holds the check
		report.items = [i for i in report.items if i.reference_name == cheque]
		report.save()
		self.assertEqual([i.reference_name for i in report.items], [cheque])
		self.assertEqual(report.due_on, getdate("2029-11-01"))
		report.submit()
		item = report.items[0]
		self.assertEqual(frappe.db.get_value("Cheque", cheque, "us_escheat_entry"), item.escheat_entry)
		gl = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": item.escheat_entry, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)
		self.assertEqual(
			sorted((g.account, g.debit, g.credit) for g in gl),
			sorted([(self.ledger, 150.0, 0.0), (self.liability, 0.0, 150.0)]),
		)
		self.assertEqual(
			frappe.db.get_value("Payment Entry", payment.name, "clearance_date"), getdate("2029-06-30")
		)
		self.assertNotIn(
			cheque, [p.reference_name for p in unclaimed.properties(COMPANY, "2029-06-30", "CO")]
		)
		with open(GOLDEN) as fh, patch.object(naupa, "app_version", return_value="0.0.1"):
			self.assertEqual(naupa.build(report), fh.read().replace("\n", "\r\n"))
		from usa_compliance.us_state_and_local.doctype.unclaimed_property_report.unclaimed_property_report import (
			get_due_diligence_letters,
		)

		letters = get_due_diligence_letters(report.name)
		self.assertIn("_Test SL Vendor", letters)
		report.cancel()
		self.assertFalse(frappe.db.get_value("Cheque", cheque, "us_escheat_entry"))
		self.assertIn(cheque, [p.reference_name for p in unclaimed.properties(COMPANY, "2029-06-30", "CO")])

	def test_a_property_is_escheated_once_and_the_holder_needs_an_ein(self):
		"""Review 1 B1, M7: two reports with one check: the second submit is refused; no EIN, no file."""
		cheque, _payment = self.check(40, "007002")

		def report():
			doc = frappe.get_doc(
				{
					"doctype": "Unclaimed Property Report",
					"company": COMPANY,
					"state": "CO",
					"report_year": 2029,
					"as_of_date": "2029-06-30",
				}
			).insert()
			doc.get_items()
			doc.items = [i for i in doc.items if i.reference_name == cheque]
			doc.save()
			return doc

		first, second = report(), report()
		with patch.object(naupa, "holder_ein", return_value=""):
			self.assertRaisesRegex(frappe.ValidationError, "EIN", first.submit)
		first.reload()
		first.submit()
		self.assertRaisesRegex(frappe.ValidationError, "not property of CO", second.submit)
		self.assertEqual(naupa.country_code("Germany"), "DEU")
		self.assertEqual(naupa.country_code(None), "USA")

	def test_a_user_rule_takes_precedence_over_the_shipped_rule(self):
		"""Review 1 M8: the Unclaimed Property Rule rows; a shipped row cannot be changed."""
		shipped = frappe.get_doc(
			"Unclaimed Property Rule", {"state": "CO", "property_kind": "Vendor payments", "shipped": 1}
		)
		shipped.dormancy_years = 9
		self.assertRaisesRegex(frappe.ValidationError, "shipped rule", shipped.save)
		frappe.get_doc(
			{
				"doctype": "Unclaimed Property Rule",
				"state": "CO",
				"property_kind": "Vendor payments",
				"dormancy_years": 5,
				"report_due_month": 11,
				"report_due_day": 1,
				"due_diligence_days": 60,
				"source": "_Test state notice",
			}
		).insert()
		self.assertEqual(unclaimed.dormancy_years("CO", "vendor_check"), 5)
		self.assertEqual(unclaimed.state_rules()["CO"]["due_diligence_days"], 60)

	def test_a_report_with_a_customer_credit_and_a_refunded_receipt(self):
		"""Review 2 B1, B2: the submit of a report escheats a customer credit; a refunded receipt is
		no longer a credit."""
		customer = party("Customer", "_Test SL Credit Owner")
		receipt = self.receive(customer, 70, "2026-03-02", mode="_Test SL Check")
		refunded = self.receive(customer, 90, "2026-03-02", mode="_Test SL Check")
		receivable = frappe.get_cached_value("Company", COMPANY, "default_receivable_account")
		refund = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Bank Entry",
				"company": COMPANY,
				"posting_date": "2026-04-01",
				"cheque_no": "_SL-REFUND",
				"cheque_date": "2026-04-01",
				"accounts": [
					{
						"account": receivable,
						"party_type": "Customer",
						"party": customer,
						"reference_type": "Payment Entry",
						"reference_name": refunded,
						"debit_in_account_currency": 90,
					},
					{"account": self.ledger, "credit_in_account_currency": 90},
				],
			}
		).insert()
		refund.submit()
		names = [p.reference_name for p in unclaimed.properties(COMPANY, "2029-06-30", "CO")]
		self.assertIn(receipt, names)
		self.assertNotIn(refunded, names)
		report = frappe.get_doc(
			{
				"doctype": "Unclaimed Property Report",
				"company": COMPANY,
				"state": "CO",
				"report_year": 2029,
				"as_of_date": "2029-06-30",
			}
		).insert()
		report.get_items()
		report.items = [i for i in report.items if i.reference_name == receipt]
		report.save()
		report.submit()
		self.assertTrue(report.items[0].escheat_entry)
		self.assertNotIn(
			receipt, [p.reference_name for p in unclaimed.properties(COMPANY, "2029-06-30", "CO")]
		)
		rule = frappe.get_doc(
			{
				"doctype": "Unclaimed Property Rule",
				"state": "CO",
				"property_kind": "Wages",
				"dormancy_years": 1,
				"report_due_month": 2,
				"report_due_day": 30,
				"source": "_Test",
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "real month and day", rule.insert)

	def test_the_items_take_the_values_of_the_property(self):
		"""Review 3 M2, M3, m6, m7: an item sent with another amount or party gets the values of the
		property; a refund by payment caps the credit; a foreign address is not a US state; a cancelled
		asset that was never disposed of is not a record."""
		from usa_compliance import retention

		# Another test of the class adds its own Colorado rule
		frappe.db.delete("Unclaimed Property Rule", {"shipped": 0})
		cheque, _payment = self.check(25, "007003")
		report = frappe.get_doc(
			{
				"doctype": "Unclaimed Property Report",
				"company": COMPANY,
				"state": "CO",
				"report_year": 2029,
				"as_of_date": "2029-06-30",
			}
		).insert()
		report.get_items()
		report.items = [i for i in report.items if i.reference_name == cheque]
		report.items[0].amount = 5000
		report.items[0].party = party("Supplier", "_Test SL Other Vendor")
		report.save()
		self.assertEqual((report.items[0].amount, report.items[0].party), (25.0, self.vendor))

		customer = party("Customer", "_Test SL Refunded Owner")
		receipt = self.receive(customer, 50, "2026-03-02", mode="_Test SL Check")
		receivable = frappe.get_cached_value("Company", COMPANY, "default_receivable_account")
		refund = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"company": COMPANY,
				"posting_date": "2026-04-01",
				"party_type": "Customer",
				"party": customer,
				"paid_from": self.ledger,
				"paid_to": receivable,
				"paid_amount": 50,
				"received_amount": 50,
				"reference_no": "_SL-REF-PE",
				"reference_date": "2026-04-01",
			}
		).insert()
		refund.submit()
		self.assertNotIn(receipt, [p.reference_name for p in unclaimed.properties(COMPANY, "2029-06-30")])

		abroad = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "_Test SL Perth",
				"address_line1": "1 Hay Street",
				"city": "Perth",
				"state": "WA",
				"country": "Australia",
			}
		).insert()
		self.assertIsNone(unclaimed.address_state(abroad.name))
		asset = frappe._dict(doctype="Asset", name="AST-X", docstatus=2, company=COMPANY, disposal_date=None)
		self.assertIsNone(retention.group_of(asset))

	def test_a_report_cancels_only_its_own_entries(self):
		"""Review 4 B1: an escheat entry sent with the form is cleared; a test report cancels nothing."""
		frappe.db.delete("Unclaimed Property Rule", {"shipped": 0})
		cheque, _payment = self.check(30, "007004")
		other = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": COMPANY,
				"posting_date": "2026-05-01",
				"accounts": [
					{"account": self.ledger, "debit_in_account_currency": 10},
					{"account": self.liability, "credit_in_account_currency": 10},
				],
			}
		).insert()
		other.submit()
		report = frappe.get_doc(
			{
				"doctype": "Unclaimed Property Report",
				"company": COMPANY,
				"state": "CO",
				"report_year": 2029,
				"as_of_date": "2029-06-30",
				"report_type": "Test",
			}
		).insert()
		report.get_items()
		report.items = [i for i in report.items if i.reference_name == cheque]
		report.items[0].escheat_entry = other.name
		report.save()
		self.assertIsNone(report.items[0].escheat_entry)
		report.submit()
		report.cancel()
		self.assertEqual(frappe.db.get_value("Journal Entry", other.name, "docstatus"), 1)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"not the unclaimed property entry",
			unclaimed.undo_escheat,
			COMPANY,
			frappe._dict(reference_doctype="Cheque", reference_name=cheque, escheat_entry=other.name),
		)

	def test_a_refund_after_the_date_stops_the_submit(self):
		"""Review 5 B1: a credit refunded after the "abandoned by" date, with a payment that is not
		reconciled with the receipt, is not escheated."""
		frappe.db.delete("Unclaimed Property Rule", {"shipped": 0})
		customer = party("Customer", "_Test SL Late Refund")
		receipt = self.receive(customer, 80, "2026-03-02", mode="_Test SL Check")
		report = frappe.get_doc(
			{
				"doctype": "Unclaimed Property Report",
				"company": COMPANY,
				"state": "CO",
				"report_year": 2029,
				"as_of_date": "2029-06-30",
			}
		).insert()
		report.get_items()
		report.items = [i for i in report.items if i.reference_name == receipt]
		report.save()
		receivable = frappe.get_cached_value("Company", COMPANY, "default_receivable_account")
		refund = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"company": COMPANY,
				"posting_date": "2029-08-01",
				"party_type": "Customer",
				"party": customer,
				"paid_from": self.ledger,
				"paid_to": receivable,
				"paid_amount": 80,
				"received_amount": 80,
				"reference_no": "_SL-LATE",
				"reference_date": "2029-08-01",
			}
		).insert()
		refund.submit()
		self.assertRaisesRegex(frappe.ValidationError, "lowered what the company owes", report.submit)

	def test_a_customer_credit_and_a_state_with_no_rule(self):
		"""SL-01: an unallocated receipt is a customer credit; an owner in a state with no stored rule
		is shown with a note and is not reportable."""
		customer = party("Customer", "_Test SL Customer")
		receipt = self.receive(customer, 80, "2026-03-02", mode="_Test SL Check")
		row = next(p for p in unclaimed.properties(COMPANY, "2030-01-01") if p.reference_name == receipt)
		self.assertEqual((row.kind, row.property_type, row.dormancy_years), ("customer_credit", "MS05", 3.0))
		# Review 1 M5: the escheat uses the credit of the receipt in the ledger
		entry = unclaimed.escheat(COMPANY, frappe._dict(row), "2029-06-30")
		ple = frappe.qb.DocType("Payment Ledger Entry")
		from frappe.query_builder.functions import Sum

		open_amount = (
			frappe.qb.from_(ple)
			.select(Sum(ple.amount))
			.where(ple.against_voucher_no == receipt)
			.where(ple.delinked == 0)
			.run()[0][0]
		)
		self.assertEqual(open_amount, 0)
		frappe.get_doc("Journal Entry", entry).cancel()
		with patch.object(unclaimed, "state_rules", return_value={}):
			row = next(p for p in unclaimed.properties(COMPANY, "2030-01-01") if p.reference_name == receipt)
		self.assertFalse(row.reportable)
		self.assertIn("No stored dormancy period", row.note)

	def receive(
		self, customer: str, amount: float, posting_date: str, mode: str = "Cash", form_of_cash=None
	) -> str:
		if mode == "Cash" and not frappe.db.exists("Mode of Payment", "Cash"):
			frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": "Cash", "type": "Cash"}).insert()
		receivable = frappe.get_cached_value("Company", COMPANY, "default_receivable_account")
		pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": COMPANY,
				"posting_date": posting_date,
				"party_type": "Customer",
				"party": customer,
				"paid_from": receivable,
				"paid_to": self.ledger,
				"paid_amount": amount,
				"received_amount": amount,
				"mode_of_payment": "Cash" if mode == "Cash" else None,
				"us_form_of_cash": form_of_cash,
				"reference_no": f"R-{posting_date}-{amount}",
				"reference_date": posting_date,
			}
		)
		pe.insert()
		pe.submit()
		return pe.name

	@source("SRC-IRS-23")
	def test_cash_of_two_receipts_makes_a_form_8300_case(self):
		"""US-OTH-01: $7,000 and $5,400 within 12 months: a case, due 15 days after the second, and the
		payer statement by January 31 of the next year."""
		customer = party("Customer", "_Test SL Cash Buyer")
		first = self.receive(customer, 7000, "2026-03-02")
		self.assertFalse(frappe.db.get_value("Payment Entry", first, "us_form_8300_case"))
		alert = form_8300.get_alert(COMPANY, "Customer", customer, "2026-09-01", 5400, "Cash")
		self.assertIn("more than the Form 8300 threshold", alert["message"])
		second = self.receive(customer, 5400, "2026-09-01")
		name = frappe.db.get_value("Payment Entry", second, "us_form_8300_case")
		case = frappe.get_doc("Form 8300 Case", name)
		self.assertEqual(frappe.db.get_value("Payment Entry", first, "us_form_8300_case"), name)
		self.assertEqual(
			(case.total, case.threshold_date, case.due_on, case.statement_due_on),
			(12400.0, getdate("2026-09-01"), getdate("2026-09-16"), getdate("2027-01-31")),
		)
		self.assertIn(
			{
				"date": getdate("2026-09-16"),
				"label": f"Form 8300 for {customer}",
				"route": f"/app/form-8300-case/{name}",
			},
			form_8300.home_due_dates(COMPANY, "2026-09-02"),
		)
		# A new count starts after the case; a cancelled receipt of an open case removes the case
		frappe.get_doc("Payment Entry", second).cancel()
		self.assertFalse(frappe.db.exists("Form 8300 Case", name))
		self.assertFalse(frappe.db.get_value("Payment Entry", first, "us_form_8300_case"))

	def test_a_backdated_cash_receipt_counts(self):
		"""Review 1 M2: $6,000 on March 1, then $6,000 dated January 5 of the same year: a case."""
		customer = party("Customer", "_Test SL Backdated Buyer")
		self.receive(customer, 6000, "2026-03-01")
		earlier = self.receive(customer, 6000, "2026-01-05")
		name = frappe.db.get_value("Payment Entry", earlier, "us_form_8300_case")
		self.assertTrue(name)
		self.assertEqual(frappe.db.get_value("Form 8300 Case", name, "threshold_date"), getdate("2026-03-01"))
		# Review 3 m4: an overdue case is in the attention list of the Accounting home
		attention = form_8300.home_attention(COMPANY, "2026-04-01")
		self.assertGreaterEqual(attention[0]["count"], 1)
		self.assertNotIn(
			name, [d["route"].rsplit("/", 1)[-1] for d in form_8300.home_due_dates(COMPANY, "2026-04-01")]
		)

	def test_cash_more_than_a_year_apart_and_the_due_date_on_a_weekend(self):
		"""OTH-01: receipts more than one year apart do not add up; a due date on a Saturday moves to
		Monday."""
		customer = party("Customer", "_Test SL Late Buyer")
		self.receive(customer, 6000, "2026-01-05")
		later = self.receive(customer, 6000, "2027-01-05")
		self.assertFalse(frappe.db.get_value("Payment Entry", later, "us_form_8300_case"))
		self.assertEqual(form_8300.due_date(COMPANY, "2026-05-01"), getdate("2026-05-18"))
		# A check from a bank account is not cash unless the user marks its form of cash
		self.assertIsNone(form_8300.form_of_cash(frappe._dict(payment_type="Receive", mode_of_payment=None)))
		self.assertEqual(
			form_8300.form_of_cash(frappe._dict(payment_type="Receive", us_form_of_cash="Cashier's check")),
			"Cashier's check",
		)

	def test_the_business_personal_property_list(self):
		"""SL-02: assets in service on January 1 by location and county, cost by year acquired."""
		from usa_compliance.us_state_and_local.report.business_personal_property import (
			business_personal_property as report,
		)

		rows = [
			frappe._dict(
				name="A1",
				location="_Test SL Shop",
				purchase_date="2024-05-01",
				available_for_use_date="2024-05-01",
				net_purchase_amount=1000,
				us_macrs_class="5-year",
				us_state="CO",
				us_county="Denver",
			),
			frappe._dict(
				name="A2",
				location="_Test SL Shop",
				purchase_date="2025-02-01",
				available_for_use_date="2025-02-01",
				net_purchase_amount=500,
				us_macrs_class="7-year",
				us_state="CO",
				us_county="Denver",
			),
			frappe._dict(
				name="A3",
				location="_Test SL Shop",
				purchase_date="2020-01-01",
				available_for_use_date="2020-01-01",
				net_purchase_amount=90000,
				us_macrs_class="39-year nonresidential real",
				us_state="CO",
				us_county="Denver",
			),
		]
		with patch.object(report, "assets", return_value=rows):
			columns, data, message = report.execute({"company": COMPANY, "year": 2026})
		self.assertEqual(
			data,
			[
				{
					"location": "_Test SL Shop",
					"county": "Denver",
					"state": "CO",
					"total": 1500.0,
					"y2024": 1000.0,
					"y2025": 500.0,
				}
			],
		)
		self.assertEqual([c["fieldname"] for c in columns][3:], ["y2024", "y2025", "total"])
		self.assertIsNone(message)

	@source("SRC-STL-07", "SRC-STL-08", "SRC-STL-09")
	def test_gross_receipts_of_washington_ohio_and_texas(self):
		"""SL-03: the stored rates of each state applied to the receipts of its classes."""
		current = {
			("WA", "Retailing"): 100000.0,
			("WA", "Service and other"): 50000.0,
			("OH", "Retailing"): 7000000.0,
			("TX", "Wholesaling"): 3000000.0,
		}
		prior = {("WA", "Service and other"): 2000000.0}
		with patch.object(
			gross_receipts, "receipts", side_effect=lambda company, year: current if year == 2026 else prior
		):
			rows = gross_receipts.state_rows(COMPANY, 2026)
		by = {(r["state"], r["revenue_class"]): r for r in rows}
		self.assertEqual(by[("WA", "Retailing")]["estimated_tax"], 471.0)
		self.assertEqual(by[("WA", "Service and other")]["rate"], 1.75)
		oh = next(r for r in rows if r["state"] == "OH" and r.get("estimated_tax") is not None)
		self.assertEqual((oh["gross_receipts"], oh["estimated_tax"]), (1000000.0, 2600.0))
		tx = next(r for r in rows if r["state"] == "TX" and r.get("note"))
		self.assertIn("Over the threshold", tx["note"])
		# Review 2 M1: the threshold is on the total revenue of the company (10.15 million)
		self.assertEqual(tx["gross_receipts"], 10150000.0)
		self.assertEqual(by[("TX", "Wholesaling")]["rate"], 0.375)

	def test_a_registration_for_franchise_and_withholding_tax(self):
		"""SL-04: a Tax Registration for a tax other than sales and use needs no sales tax account."""
		for tax_type in ("Franchise", "Withholding", "Corporate income", "Gross receipts"):
			doc = frappe.get_doc(
				{
					"doctype": "Tax Registration",
					"company": COMPANY,
					"state": "TX",
					"tax_type": tax_type,
					"registration_number": f"_SL-{tax_type}",
					"frequency": "Annual",
					"due_day": 15,
					"start_date": "2026-01-01",
				}
			).insert()
			self.assertEqual(doc.tax_type, tax_type)

	@source("SRC-IRS-24")
	def test_form_5472_for_a_foreign_owned_company(self):
		"""OTH-02: the report shows only for a 25% foreign-owned company, by related party and line."""
		from usa_compliance.us_information_returns.report.related_party_transactions import (
			related_party_transactions as report,
		)

		frappe.db.set_value("Company", COMPANY, "us_foreign_owned", 0)
		self.assertIn("25% or more", report.execute({"company": COMPANY, "year": 2026})[2])
		frappe.db.set_value("Company", COMPANY, "us_foreign_owned", 1)
		values = {("Customer", "_Test SL Parent"): {"received:stock": 1200.0, "received:total": 1200.0}}
		with patch.object(report, "amounts", return_value=values):
			data = report.execute({"company": COMPANY, "year": 2026})[1]
		self.assertEqual({r["line"]: r["amount"] for r in data}["9"], 1200.0)
		self.assertEqual({r["line"]: r["amount"] for r in data}["22"], 1200.0)
		self.assertEqual({r["line"] for r in data}, {"9", "10", "15", "22", "23", "24", "29", "36"})

	@source("SRC-IRS-94")
	def test_a_record_is_kept_for_its_retention_period(self):
		"""OTH-03: a cancelled invoice of 2026 is kept until the end of 2026 plus 1 + 3 years."""
		from usa_compliance import retention

		doc = frappe._dict(
			doctype="Sales Invoice", name="SINV-X", docstatus=2, company=COMPANY, posting_date="2026-06-30"
		)
		self.assertEqual(retention.keep_until(doc), getdate("2030-12-31"))
		with patch("usa_compliance.retention.getdate", side_effect=lambda d=None: getdate(d or "2030-06-30")):
			self.assertRaisesRegex(frappe.ValidationError, "keep it until", retention.check_delete, doc)
		with patch("usa_compliance.retention.getdate", side_effect=lambda d=None: getdate(d or "2031-01-01")):
			retention.check_delete(doc)
		write_off = frappe._dict(
			doctype="Journal Entry",
			name="JV-X",
			docstatus=2,
			company=COMPANY,
			posting_date="2026-06-30",
			voucher_type="Write Off Entry",
		)
		self.assertEqual(retention.keep_until(write_off), getdate("2034-12-31"))
		self.assertEqual(
			{r["document_group"]: r["years"] for r in retention.default_rules()},
			{
				"Income tax records": 3,
				"Bad debt and worthless securities": 7,
				"Employment tax records": 4,
				"Form 8300 records": 5,
			},
		)
