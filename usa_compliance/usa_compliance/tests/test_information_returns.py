"""INF-01 to INF-05: the 1099 engine. Tests make their own payees, bills, payments and thresholds."""

import csv
import io
import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from freezegun import freeze_time

from usa_compliance.tests.payee_fixtures import (
	give_company_ein_and_address,
	make_bill,
	make_profile,
	make_supplier,
	pay,
	payee_company,
)
from usa_compliance.tests.utils import clear_tax_year_values, set_area, set_tax_year_value, source
from usa_compliance.us_information_returns import engine
from usa_compliance.us_payee_tax import withholding

NEC = "1099-NEC 1a Nonemployee compensation"
RENTS = "1099-MISC 1 Rents"


def set_thresholds():
	keys = ["1099_threshold:1099-NEC:1a", "1099_threshold:1099-MISC:1", "backup_withholding_rate"]
	clear_tax_year_values(*keys)
	for year, nec in ((2025, 600), (2026, 2000)):
		set_tax_year_value("1099_threshold:1099-NEC:1a", nec, tax_year=year)
		set_tax_year_value("1099_threshold:1099-MISC:1", nec, tax_year=year)
	set_tax_year_value("backup_withholding_rate", 24, effective_from="2024-03-01", value_type="Percent")


def bill_with_box(company, supplier, amount, posting_date, box=None, account_box=None):
	name = make_bill(company, supplier, amount, posting_date=posting_date)
	if box or account_box:
		item = frappe.get_all("Purchase Invoice Item", {"parent": name}, ["name", "expense_account"])[0]
		if box:
			frappe.db.set_value("Purchase Invoice Item", item.name, "us_1099_box", box)
		if account_box:
			frappe.db.set_value("Account", item.expense_account, "us_1099_box", account_box)
	return name


def pay_on(bill, posting_date, mode=None):
	payment = pay(bill, posting_date=posting_date)
	if mode:
		payment.mode_of_payment = mode
	payment.insert()
	payment.submit()
	return payment


def result(company, year, party, form="1099-NEC"):
	rows = [r for r in engine.results(company, year) if r["party"] == party and r["form"] in (form, None)]
	return rows[0] if rows else None


class TestEngine(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		give_company_ein_and_address(cls.company)
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()

	def setUp(self):
		set_thresholds()

	@source("SRC-IRS-03")
	def test_threshold_of_each_tax_year(self):
		"""US-INF-01: $1,500 in 2025 and $1,500 in 2026 to one supplier: a form for 2025, none for 2026."""
		supplier = make_supplier("_Test 1099 Years")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		pay_on(bill_with_box(self.company, supplier, 1500, "2025-05-01", box=NEC), "2025-05-10")
		pay_on(bill_with_box(self.company, supplier, 1500, "2026-05-01", box=NEC), "2026-05-10")
		self.assertEqual(result(self.company, 2025, supplier)["status"], engine.STATUS_READY)
		self.assertEqual(result(self.company, 2026, supplier)["status"], engine.STATUS_BELOW)

	def test_card_payment_is_excluded(self):
		"""US-INF-02: payment by card excluded, by check included."""
		card = "_Test Card Mode"
		if not frappe.db.exists("Mode of Payment", card):
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": card,
					"type": "General",
					"us_payment_kind": engine.CARD,
				}
			).insert()
		supplier = make_supplier("_Test 1099 Card")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		pay_on(bill_with_box(self.company, supplier, 3000, "2026-03-01", box=NEC), "2026-03-05", mode=card)
		pay_on(bill_with_box(self.company, supplier, 2500, "2026-04-01", box=NEC), "2026-04-05")
		row = result(self.company, 2026, supplier)
		self.assertEqual((row["amounts"]["1a"], row["card_amount"]), (2500, 3000))

	def test_a_discount_is_not_paid_to_the_payee(self):
		"""Final review A2: a bill of 3,000 paid with 2,940 and a discount of 60 reports 2,940."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		supplier = make_supplier("_Test 1099 Discount")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		bill = bill_with_box(self.company, supplier, 3000, "2026-05-01", box=NEC)
		payment = get_payment_entry("Purchase Invoice", bill)
		payment.posting_date = payment.reference_date = "2026-05-05"
		payment.reference_no = "TEST-DISCOUNT"
		payment.paid_amount = payment.received_amount = 2940
		payment.append(
			"deductions",
			{
				"account": frappe.get_cached_value("Company", self.company, "write_off_account")
				or frappe.get_cached_value("Company", self.company, "round_off_account"),
				"cost_center": frappe.get_cached_value("Company", self.company, "cost_center"),
				# A discount on a payment to a supplier is a negative deduction in ERPNext
				"amount": -60,
			},
		)
		payment.insert()
		payment.submit()
		self.assertEqual(result(self.company, 2026, supplier)["amounts"]["1a"], 2940)

	def test_a_payment_of_a_journal_entry_is_reported(self):
		"""Final review 2 A-B1: a Payment Entry against a Journal Entry (opening payables) is on the
		1099 in the default box."""
		supplier = make_supplier("_Test 1099 Opening")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		payable = frappe.get_cached_value("Company", self.company, "default_payable_account")
		expense = frappe.get_cached_value(
			"Company", self.company, "default_expense_account"
		) or frappe.db.get_value("Account", {"company": self.company, "root_type": "Expense", "is_group": 0})
		cost_center = frappe.get_cached_value("Company", self.company, "cost_center")
		entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": self.company,
				"posting_date": "2026-02-01",
				"accounts": [
					{"account": expense, "debit_in_account_currency": 4000, "cost_center": cost_center},
					{
						"account": payable,
						"party_type": "Supplier",
						"party": supplier,
						"credit_in_account_currency": 4000,
						"cost_center": cost_center,
					},
				],
			}
		)
		entry.insert()
		entry.submit()
		bank = frappe.get_cached_value(
			"Company", self.company, "default_cash_account"
		) or frappe.db.get_value("Account", {"company": self.company, "account_type": "Cash", "is_group": 0})
		payment = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Pay",
				"company": self.company,
				"posting_date": "2026-06-05",
				"party_type": "Supplier",
				"party": supplier,
				"paid_from": bank,
				"paid_to": payable,
				"paid_amount": 4000,
				"received_amount": 4000,
				"reference_no": "TEST-OPENING",
				"reference_date": "2026-06-05",
				"references": [
					{
						"reference_doctype": "Journal Entry",
						"reference_name": entry.name,
						"allocated_amount": 4000,
					}
				],
			}
		)
		payment.insert()
		payment.submit()
		self.assertEqual(sum(result(self.company, 2026, supplier)["amounts"].values()), 4000)

	def test_payment_date_decides_the_year(self):
		"""US-INF-03: bill dated 12/28/2025, paid 01/03/2026: the amount is in 2026."""
		supplier = make_supplier("_Test 1099 Cash Basis")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		pay_on(bill_with_box(self.company, supplier, 2400, "2025-12-28", box=NEC), "2026-01-03")
		self.assertIsNone(result(self.company, 2025, supplier))
		self.assertEqual(result(self.company, 2026, supplier)["amounts"]["1a"], 2400)

	def test_line_box_overrides_the_account_box(self):
		"""INF-02: each expense account has a default box; a bill line overrides it."""
		supplier = make_supplier("_Test 1099 Boxes")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		pay_on(bill_with_box(self.company, supplier, 2500, "2026-02-01", account_box=RENTS), "2026-02-05")
		pay_on(bill_with_box(self.company, supplier, 2100, "2026-02-02", box=NEC), "2026-02-06")
		self.assertEqual(result(self.company, 2026, supplier, "1099-MISC")["amounts"], {"1": 2500})
		self.assertEqual(result(self.company, 2026, supplier, "1099-NEC")["amounts"], {"1a": 2100})

	def test_backup_withholding_gives_a_form_at_any_amount(self):
		"""US-INF-04: no TIN: 24% withheld, a form at any amount (here an exception: no W-9)."""
		supplier = make_supplier("_Test 1099 No TIN")
		pay_on(bill_with_box(self.company, supplier, 500, "2026-06-01", box=NEC), "2026-06-05")
		row = result(self.company, 2026, supplier)
		self.assertEqual((row["amounts"]["1a"], row["withheld"]), (500, 120))
		self.assertEqual(row["status"], engine.STATUS_EXCEPTION)

	def test_a_card_payment_withholds_nothing(self):
		"""Final review 3 A-B1: a payment by card to a payee with no TIN withholds nothing (the card
		company reports it on Form 1099-K)."""
		card = "_Test Card Mode"
		if not frappe.db.exists("Mode of Payment", card):
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": card,
					"type": "General",
					"us_payment_kind": engine.CARD,
				}
			).insert()
		supplier = make_supplier("_Test 1099 Card No TIN")
		payment = pay_on(
			bill_with_box(self.company, supplier, 500, "2026-06-01", box=NEC), "2026-06-05", mode=card
		)
		self.assertFalse(payment.tax_withholding_entries)
		self.assertFalse(
			frappe.db.exists(
				"Tax Withholding Entry",
				{"parent": payment.name, "tax_withholding_category": withholding.BACKUP_CATEGORY},
			)
		)


def ready_payee(company, name, amount=2500, posting_date="2026-03-01"):
	supplier = make_supplier(name, email=f"{frappe.scrub(name)}@example.com")
	make_profile(
		supplier,
		address_line1="1 Test Way",
		city="Denver",
		state="CO",
		pincode="80202",
		legal_name=f"{name} LLC",
	)
	pay_on(bill_with_box(company, supplier, amount, posting_date, box=NEC), posting_date)
	return supplier


class TestFiling(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		give_company_ein_and_address(cls.company)
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")

	def setUp(self):
		set_thresholds()

	def test_lock_freezes_ready_forms_and_counts_exceptions(self):
		"""INF-07: lock takes the Ready forms; an exception stays out and is counted."""
		from usa_compliance.us_information_returns import filing

		ready = ready_payee(self.company, "_Test Lock Ready")
		no_w9 = make_supplier("_Test Lock No W-9")
		pay_on(bill_with_box(self.company, no_w9, 2500, "2026-03-02", box=NEC), "2026-03-03")
		result = filing.lock_year(self.company, 2026)
		self.assertGreaterEqual(result["added"], 1)
		self.assertGreaterEqual(result["exceptions"], 1)
		record = frappe.get_doc(filing.RECORD, {"party": ready, "tax_year": 2026})
		self.assertEqual((record.form, json.loads(record.boxes)), ("1099-NEC", {"1a": 2500.0}))
		self.assertEqual(frappe.db.get_value(filing.YEAR, result["filing_year"], "status"), "Locked")
		self.assertFalse(frappe.db.exists(filing.RECORD, {"party": no_w9, "tax_year": 2026}))

	def test_an_unused_form_follows_the_books_after_the_lock(self):
		"""Final review A1, A6: a locked form that is not used yet is removed when its payment is
		cancelled and takes a new payee name; the export refuses a file that the books no longer
		support until the year is locked again."""
		from usa_compliance.us_information_returns import filing

		renamed = ready_payee(self.company, "_Test Lock Renamed")
		dropped = ready_payee(self.company, "_Test Lock Dropped")
		give_company_ein_and_address(self.company)
		filing.lock_year(self.company, 2026)
		self.assertTrue(frappe.db.exists(filing.RECORD, {"party": dropped, "tax_year": 2026}))
		for name in frappe.get_all("Payment Entry", {"party": dropped, "docstatus": 1}, pluck="name"):
			frappe.get_doc("Payment Entry", name).cancel()
		profile = frappe.get_doc("Payee Tax Profile", {"party": renamed})
		profile.db_set("legal_name", "Lock Renamed New LLC")
		# Other digits of the TIN with the same last 4 (review 2 A-M1)
		from frappe.utils.password import get_decrypted_password, set_encrypted_password

		old_tin = get_decrypted_password("Payee Tax Profile", profile.name, "tin")
		new_tin = "9" + old_tin[1:]
		set_encrypted_password("Payee Tax Profile", profile.name, new_tin, "tin")
		with self.assertRaisesRegex(frappe.ValidationError, "Lock the year again"):
			filing.export_iris_csv(self.company, 2026, "1099-NEC")
		# The workbench keeps the Lock button for these changes (final review 6 A-B1)
		import importlib

		workbench = importlib.import_module(
			"usa_compliance.us_information_returns.page.1099_workbench.1099_workbench"
		)
		self.assertGreaterEqual(workbench.get_workbench(self.company, 2026)["pending"], 2)
		result = filing.lock_year(self.company, 2026)
		self.assertGreaterEqual(result["removed"], 1)
		self.assertFalse(frappe.db.exists(filing.RECORD, {"party": dropped, "tax_year": 2026}))
		record = frappe.db.get_value(filing.RECORD, {"party": renamed, "tax_year": 2026}, "name")
		self.assertEqual(frappe.db.get_value(filing.RECORD, record, "legal_name"), "Lock Renamed New LLC")
		self.assertEqual(get_decrypted_password(filing.RECORD, record, "tin"), new_tin)

	def test_a_rejected_form_the_books_no_longer_support_is_left_out(self):
		"""Final review 4 A-M1: a rejected form whose payment was cancelled is not filed again and
		does not stop the export of the other forms."""
		from usa_compliance.us_information_returns import filing

		kept = ready_payee(self.company, "_Test Reject Kept")
		gone = ready_payee(self.company, "_Test Reject Gone")
		give_company_ein_and_address(self.company)
		filing.lock_year(self.company, 2026)
		rejected = frappe.db.get_value(filing.RECORD, {"party": gone, "tax_year": 2026}, "name")
		frappe.db.set_value(filing.RECORD, rejected, "status", "Rejected")
		for name in frappe.get_all("Payment Entry", {"party": gone, "docstatus": 1}, pluck="name"):
			frappe.get_doc("Payment Entry", name).cancel()
		with patch.object(
			filing, "limits", return_value={"forms_per_submission": 100, "records_per_file": 250}
		):
			names = filing.export_iris_csv(self.company, 2026, "1099-NEC")
		filed = {row.form_record for name in names for row in frappe.get_doc(filing.SUBMISSION, name).records}
		self.assertNotIn(rejected, filed)
		self.assertIn(frappe.db.get_value(filing.RECORD, {"party": kept, "tax_year": 2026}, "name"), filed)
		# A lock withdraws it (review 5 A-M1): the IRS holds no form of it
		filing.lock_year(self.company, 2026)
		self.assertEqual(frappe.db.get_value(filing.RECORD, rejected, "status"), "Withdrawn")

	def test_a_zero_correction_gives_the_state_rows_to_the_new_form(self):
		"""Final review 5 A-B1: a 1099-MISC filed with state rows and corrected to zero (a wrong form
		type) gives the state rows to the 1099-NEC of the payee."""
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test Zero State")
		filing.lock_year(self.company, 2026)
		year = frappe.get_doc(filing.YEAR, {"company": self.company, "tax_year": 2026})
		record = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		state = [{"state": "CO", "state_id": "", "income": 2500.0, "tax": 100.0}]
		record.db_set({"form": "1099-MISC", "status": "Sent", "state_rows": json.dumps(state)})
		profile = record.payee_profile
		row = {
			"party": supplier,
			"form": "1099-NEC",
			"status": engine.STATUS_READY,
			"profile": profile,
			"amounts": {"1a": 2500.0},
			"withheld": 0.0,
			"state_rows": state,
		}
		with patch.object(engine, "results", return_value=[dict(row)]):
			refresh, _remove, _exceptions = filing.changes(year)
		# The MISC is Sent with state rows: the NEC gets none
		self.assertEqual([r["state_rows"] for r, _record in refresh if r["form"] == "1099-NEC"], [[]])
		zero = frappe.get_doc(
			{
				**{k: v for k, v in record.as_dict().items() if k not in ("name", "creation", "modified")},
				"doctype": filing.RECORD,
				"original": record.name,
				"version": 2,
				"correction_kind": "Zero",
				"state_rows": json.dumps([{**state[0], "income": 0.0, "tax": 0.0}]),
				"status": "Ready",
			}
		).insert(ignore_permissions=True)
		record.db_set("status", "Corrected")
		with patch.object(engine, "results", return_value=[dict(row)]):
			refresh, _remove, _exceptions = filing.changes(year)
		self.assertEqual([r["state_rows"] for r, _record in refresh if r["form"] == "1099-NEC"], [state])
		self.assertTrue(zero.name)

	@source("SRC-IRS-90", "SRC-IRS-15")
	def test_iris_csv_follows_the_template_and_the_limits(self):
		"""INF-08: the CSV has the columns of the template; a submission holds at most 100 forms."""
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test CSV Payee")
		give_company_ein_and_address(self.company)
		filing.lock_year(self.company, 2026)
		with patch.object(
			filing, "limits", return_value={"forms_per_submission": 100, "records_per_file": 250}
		):
			names = filing.export_iris_csv(self.company, 2026, "1099-NEC")
		submission = frappe.get_doc(filing.SUBMISSION, names[0])
		content = frappe.get_doc("File", {"file_url": submission.file}).get_content()
		rows = list(csv.reader(io.StringIO(content)))
		template, provisional = filing.template("1099-NEC", 2026)
		self.assertEqual(rows[0], [c["name"] for c in template["columns"]])
		self.assertTrue(provisional, "no TY2026 template is stored (X12)")
		self.assertIn("X12", submission.template_note)
		name_col = rows[0].index("Recipient Business or Entity Name Line 1")
		match = next(r for r in rows[1:] if r[name_col] == "Test CSV Payee LLC")
		row = dict(zip(rows[0], match, strict=True))
		self.assertEqual(
			(
				row["Form Type"],
				row["Tax Year"],
				row["Box 1 - Nonemployee Compensation"],
				row["Recipient TIN Type"],
			),
			("1099-NEC", "2026", "2500.00", "EIN"),
		)
		self.assertEqual(row["Recipient Taxpayer ID Number"], "04-5550001")
		self.assertTrue(supplier)

	def test_export_names_the_missing_payer_data(self):
		from usa_compliance.us_information_returns import filing

		ready_payee(self.company, "_Test CSV No Address")
		for link in frappe.get_all(
			"Dynamic Link",
			{"link_doctype": "Company", "link_name": self.company, "parenttype": "Address"},
			pluck="name",
		):
			frappe.db.delete("Dynamic Link", link)
		filing.lock_year(self.company, 2026)
		with self.assertRaises(frappe.ValidationError) as ctx:
			filing.export_iris_csv(self.company, 2026, "1099-NEC")
		self.assertIn("Payer Address Line 1", str(ctx.exception))

	def test_correction_is_a_new_version_and_keeps_the_original(self):
		"""US-INF-06: a corrected amount after filing makes a new version; the original keeps its receipt."""
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test Correction Payee")
		filing.lock_year(self.company, 2026)
		original = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		original.db_set({"status": "Accepted", "receipt_id": "TEST-RECEIPT-1"})
		new = frappe.get_doc(
			filing.RECORD, filing.correct_record(original.name, "Amount", json.dumps({"1a": 2600}))
		)
		original.reload()
		self.assertEqual((new.version, new.original, new.correction_kind), (2, original.name, "Amount"))
		self.assertEqual(json.loads(new.boxes), {"1a": 2600.0})
		self.assertEqual((original.status, original.receipt_id), ("Corrected", "TEST-RECEIPT-1"))
		self.assertEqual(new.record_id, original.record_id)


class TestCopyB(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		give_company_ein_and_address(cls.company)
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")

	def setUp(self):
		set_thresholds()

	@source("SRC-IRS-01", "SRC-IRS-05")
	def test_copy_b_carries_the_substitute_texts(self):
		"""INF-09: Copy B has the title, OMB number, legend and boxes; the payer TIN in full."""
		from usa_compliance.us_information_returns import copy_b, filing

		supplier = ready_payee(self.company, "_Test Copy B Payee")
		filing.lock_year(self.company, 2026)
		record = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		frappe.db.set_value("Company", self.company, "us_ein", "04-5550009")
		html = frappe.get_print(filing.RECORD, record.name, print_format="US 1099 Copy B")
		for text in (
			"Copy B",
			"For Recipient",
			"OMB No. 1545-0116",
			"1a Nonemployee compensation",
			"This is important tax information",
			# Pub 1099 (2026) p.18: the substitute carries the instructions of the official form.
			"Instructions for Recipient",
			"Box 1a. Shows your total nonemployee compensation.",
		):
			self.assertIn(text, html)
		self.assertIn("***0001", html)
		self.assertTrue(
			copy_b.copy_b_context(record)["texts"]["legend"].startswith("This is important tax information")
		)

	@source("SRC-IRS-05")
	def test_email_only_after_consent_with_the_disclosures(self):
		"""Pub 1099: electronic Copy B only for a consent given after the disclosures; the page is
		posted until October 15 of the next year."""

		from usa_compliance.us_information_returns import copy_b, filing

		supplier = ready_payee(self.company, "_Test E-Delivery Payee")
		filing.lock_year(self.company, 2026)
		record = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		self.assertEqual(copy_b.furnish(record.name)["furnished_by"], "Mail")
		frappe.db.set_value(
			"Payee Tax Profile",
			record.payee_profile,
			{"e_delivery_consent": 1, "e_delivery_disclosure": copy_b.DISCLOSURE_VERSION},
		)
		# DEC-052: a consent given to another company does not count.
		frappe.db.set_value("Payee Tax Profile", record.payee_profile, "e_delivery_company", "_Test Other Co")
		self.assertEqual(copy_b.furnish(record.name)["furnished_by"], "Mail")
		frappe.db.set_value("Payee Tax Profile", record.payee_profile, "e_delivery_company", self.company)
		with patch.object(frappe, "sendmail") as sendmail:
			self.assertEqual(copy_b.furnish(record.name)["furnished_by"], "Email")
		token = sendmail.call_args.kwargs["message"].split("token=")[1].split('"')[0]
		with freeze_time("2027-10-15"):
			self.assertEqual(copy_b.record_of_token(token).name, record.name)
		with freeze_time("2027-10-16"):
			self.assertIsNone(copy_b.record_of_token(token))
		self.assertEqual(str(copy_b.posted_until(2026)), "2027-10-15")

	@source("SRC-IRS-05")
	def test_each_required_disclosure_has_a_text(self):
		from usa_compliance.us_information_returns import copy_b

		items = copy_b.disclosure_items()
		self.assertEqual(len(items), 7)
		self.assertTrue(all(item["text"] for item in items))


class TestReports(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		give_company_ein_and_address(cls.company)
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()

	def setUp(self):
		set_thresholds()

	@source("SRC-IRS-07")
	def test_945_report_by_month(self):
		"""US-INF-04: the backup withholding is in the Form 945 report, line 2."""
		from usa_compliance.us_information_returns.report.form_945_backup_withholding import (
			form_945_backup_withholding as report,
		)

		supplier = make_supplier("_Test 945 Payee")
		pay_on(bill_with_box(self.company, supplier, 500, "2026-06-01", box=NEC), "2026-06-05")
		_columns, data, _message, _chart, summary = report.execute(
			{"company": self.company, "tax_year": 2026}
		)
		june = next(r for r in data if r["month"].startswith("June"))
		self.assertGreaterEqual(june["backup_withholding"], 120)
		self.assertIn("line 2", summary[0]["label"])

	def test_1099_k_difference_stays_open_until_explained(self):
		"""US-INF-08: 1099-K of $38,410 against books of $36,950: $1,460 shown until explained."""
		mode = "_Test Processor Mode"
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": mode, "type": "General"}
			).insert()
		from usa_compliance.us_information_returns.doctype.us_1099_k_statement import (
			us_1099_k_statement as statement,
		)

		with patch.object(statement, "books_amount", return_value=36950):
			doc = frappe.get_doc(
				{
					"doctype": "US 1099-K Statement",
					"company": self.company,
					"tax_year": 2026,
					"processor": "Test Processor",
					"mode_of_payment": mode,
					"gross_amount": 38410,
				}
			).insert()
			self.assertEqual((doc.difference, doc.status), (1460, "Open"))
			doc.explanation = "Refunds and processor fees"
			doc.save()
			self.assertEqual(doc.status, "Explained")

	@source("SRC-IRS-08")
	def test_1042s_rows_for_a_foreign_payee(self):
		"""INF-15: a payee with a W-8 in effect is in the 1042-S data with its codes, not on a 1099."""
		from usa_compliance.us_information_returns import form_1042s

		supplier = make_supplier("_Test Foreign 1042-S")
		make_profile(
			supplier,
			form="W-8BEN-E",
			tin=None,
			tin_type=None,
			signed_on="2026-01-05",
			w8_country="Germany",
			income_code_1042s="17 Compensation for independent personal services",
			ch3_exemption_code="04 Exempt or reduced withholding under tax treaty",
			address_line1="Musterstrasse 1",
			city="Berlin",
			state="Berlin",
			pincode="10115",
		)
		pay_on(bill_with_box(self.company, supplier, 3000, "2026-04-01", box=NEC), "2026-04-05")
		row = next(r for r in form_1042s.rows(self.company, 2026) if r["party"] == supplier)
		self.assertEqual(
			(row["income_code"], row["gross_income"], row["ch3_exemption"], row["status_code"]),
			("17", 3000, "04", "15"),
		)
		self.assertEqual(result(self.company, 2026, supplier)["status"], engine.STATUS_EXCLUDED)
		# Review P03-1 M9: a 10-digit identifier, the agent codes of Appendix C, no empty required column.
		text, _provisional = form_1042s.csv_text(self.company, 2026, [row])
		line = next(csv.DictReader(io.StringIO(text)))
		self.assertRegex(line["Unique Form Identifier"], r"^\d{10}$")
		self.assertEqual(
			line["Unique Form Identifier"], form_1042s.unique_form_identifier(2026, row["profile"])
		)
		self.assertEqual((line["Ch. 3 status code"], line["Ch. 4 status code"]), ("15", "02"))
		self.assertEqual(form_1042s.missing_required(text), [])


class TestMigration(IntegrationTestCase):
	def test_qbo_vendor_flag_maps_to_report_on_form_1099(self):
		"""LOC-08: the QBO "1099 vendor" flag maps to "Report on Form 1099"."""
		from usa_compliance import migration

		self.assertEqual(migration.qbo_vendor_fields({"Vendor1099": True}), {"us_report_1099": 1})
		self.assertEqual(migration.qbo_vendor_fields({}), {"us_report_1099": 0})
		supplier = make_supplier("_Test QBO Vendor", report_1099=0)
		name = migration.save_qbo_tax_id(
			supplier, {"TaxIdentifier": "04-5550011", "CompanyName": "Test QBO Vendor Inc"}
		)
		self.assertEqual(frappe.db.get_value("Payee Tax Profile", name, "tin_masked"), "**-***0011")

	def test_core_flags_are_copied_and_the_core_field_goes(self):
		"""US-INF-07: 5 suppliers with irs_1099 = 1 have "Report on Form 1099" after the copy."""
		from frappe.custom.doctype.custom_field.custom_field import create_custom_field

		from usa_compliance import install

		if not frappe.db.has_column("Supplier", "irs_1099"):
			create_custom_field(
				"Supplier",
				{
					"fieldname": "irs_1099",
					"fieldtype": "Check",
					"label": "IRS 1099",
					"insert_after": "tax_id",
				},
			)
		frappe.defaults.clear_default(install.COPIED_1099_KEY)
		suppliers = [make_supplier(f"_Test MIG-01 Supplier {i}", report_1099=0) for i in range(5)]
		for name in suppliers:
			frappe.db.set_value("Supplier", name, "irs_1099", 1)
		install.copy_core_1099_flags()
		self.assertEqual([frappe.db.get_value("Supplier", s, "us_report_1099") for s in suppliers], [1] * 5)
		self.assertFalse(frappe.db.exists("Custom Field", {"dt": "Supplier", "fieldname": "irs_1099"}))
		self.assertTrue(frappe.db.get_default(install.CORE_1099_FIELD_KEY))

	def test_a_site_that_copied_before_loses_the_core_field_and_its_hidden_setter(self):
		"""Review P03-1: a site where an earlier version copied the flags (and hid the field) still
		loses the core field once, and the old hidden property setter goes."""
		from frappe.custom.doctype.custom_field.custom_field import create_custom_field
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		from usa_compliance import install

		if not frappe.db.exists("Custom Field", {"dt": "Supplier", "fieldname": "irs_1099"}):
			create_custom_field(
				"Supplier",
				{
					"fieldname": "irs_1099",
					"fieldtype": "Check",
					"label": "IRS 1099",
					"insert_after": "tax_id",
				},
			)
		make_property_setter("Supplier", "irs_1099", "hidden", 1, "Check", validate_fields_for_doctype=False)
		frappe.db.set_default(install.COPIED_1099_KEY, "1")
		frappe.defaults.clear_default(install.CORE_1099_FIELD_KEY)
		install.copy_core_1099_flags()
		self.assertFalse(frappe.db.exists("Custom Field", {"dt": "Supplier", "fieldname": "irs_1099"}))
		self.assertFalse(
			frappe.db.exists("Property Setter", {"doc_type": "Supplier", "field_name": "irs_1099"})
		)
		self.assertNotIn("hidden", frappe.parse_json(frappe.db.get_default(install.CORE_1099_FIELD_KEY)))


class TestWorkbenchPage(IntegrationTestCase):
	def test_workbench_is_a_frappe_ui_page_island_with_no_page_script(self):
		# DEC-050: an app page is a Vue island; a page script beside it would no longer run.
		import os

		folder = frappe.get_module_path("US Information Returns", "page", "1099_workbench")
		with open(os.path.join(folder, "1099_workbench.json")) as fh:
			self.assertEqual(json.load(fh)["type"], "Frappe UI")
		self.assertTrue(os.path.exists(os.path.join(folder, "1099_workbench.island.js")))
		self.assertTrue(os.path.exists(os.path.join(folder, "1099_workbench.vue")))
		self.assertNotIn("1099_workbench.js", os.listdir(folder))
		self.assertNotIn("1099_workbench.css", os.listdir(folder))


class TestReviewRoundOne(IntegrationTestCase):
	"""The fixes of review round P03-1 (phase-reports-usa/P03.md)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from usa_compliance.tests.utils import make_company

		cls.company = make_company("_Test 1099 Round One Co", abbr="_T1R")
		give_company_ein_and_address(cls.company, "04-5550301")
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")

	def setUp(self):
		set_thresholds()

	def test_a_box_with_no_threshold_is_an_exception_not_an_error(self):
		"""B1: only boxes with a sourced threshold are offered; an old line with another box is an
		Exception, and the other payees still load."""
		from usa_compliance.us_information_returns import boxes

		golden = "1099-NEC 3 Excess golden parachute payments"
		self.assertNotIn(golden, boxes.box_options())
		self.assertIn(NEC, boxes.box_options())
		odd = make_supplier("_Test 1099 Odd Box")
		make_profile(odd, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		bill = make_bill(self.company, odd, 2500, posting_date="2026-02-01")
		item = frappe.get_all("Purchase Invoice Item", {"parent": bill}, pluck="name")[0]
		frappe.db.set_value("Purchase Invoice Item", item, "us_1099_box", golden)
		pay_on(bill, "2026-02-05")
		normal = ready_payee(self.company, "_Test 1099 Normal Box")
		row = result(self.company, 2026, odd)
		self.assertEqual(row["status"], engine.STATUS_EXCEPTION)
		self.assertIn("No 1099 threshold", row["reason"])
		self.assertEqual(result(self.company, 2026, normal)["status"], engine.STATUS_READY)

	def test_a_payment_for_a_line_with_no_box_is_an_exception(self):
		"""M5: a payment is never dropped in silence."""
		supplier = make_supplier("_Test 1099 No Box")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		pay_on(make_bill(self.company, supplier, 4000, posting_date="2026-02-01"), "2026-02-05")
		rows = [r for r in engine.results(self.company, 2026) if r["party"] == supplier]
		self.assertEqual([r["status"] for r in rows], [engine.STATUS_EXCEPTION])
		self.assertIn("no 1099 box", rows[0]["reason"])

	def test_lock_needs_the_company_ein(self):
		"""M7: a lock keeps the payer TIN, so it needs the EIN."""
		from frappe.utils.password import remove_encrypted_password

		from usa_compliance.tests.utils import make_company
		from usa_compliance.us_information_returns import filing

		company = make_company("_Test 1099 No EIN Co", abbr="_T1N")
		remove_encrypted_password("Company", company, "us_ein")
		with self.assertRaises(frappe.ValidationError) as ctx:
			filing.lock_year(company, 2026)
		self.assertIn("Set the EIN", str(ctx.exception))

	def test_only_a_tax_manager_reads_the_files_with_full_tins(self):
		"""B2: the IRIS CSV (on the submission) and the 1042-S CSV (on the filing year) hold full TINs."""
		user = "_test_1099_accounts_manager@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "Accounts", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager", "Accounts User")
		for doctype in ("IRIS Submission", "US 1099 Filing Year"):
			self.assertFalse(frappe.has_permission(doctype, "read", user=user), doctype)
		self.assertTrue(frappe.has_permission("IRIS Submission", "read", user="Administrator"))

	def test_irs_result_files_the_forms_and_a_second_export_takes_none_twice(self):
		"""B3, M4, M11: the receipt and result reach the forms; the year is Filed; a form in a
		submission is not exported again until the submission is deleted."""
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test 1099 Result Payee", posting_date="2026-03-01")
		year = filing.lock_year(self.company, 2026)["filing_year"]
		first = filing.export_iris_csv(self.company, 2026, "1099-NEC")
		with self.assertRaises(frappe.ValidationError):
			filing.export_iris_csv(self.company, 2026, "1099-NEC")
		frappe.delete_doc(filing.SUBMISSION, first[0])
		submission = frappe.get_doc(
			filing.SUBMISSION, filing.export_iris_csv(self.company, 2026, "1099-NEC")[0]
		)
		submission.submit()
		submission.record_irs_result("Accepted", "TEST-RECEIPT-9")
		record = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		self.assertEqual((record.status, record.receipt_id), ("Accepted", "TEST-RECEIPT-9"))
		self.assertEqual(frappe.db.get_value(filing.YEAR, year, "status"), "Filed")

	def test_a_refund_from_the_supplier_lowers_the_amount(self):
		"""Review P03-1: a debit note refunded by the supplier lowers the box of the original bill."""
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		supplier = make_supplier("_Test 1099 Refund")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		bill = bill_with_box(self.company, supplier, 3000, "2026-03-01", box=NEC)
		pay_on(bill, "2026-03-05")
		debit_note = make_return_doc("Purchase Invoice", bill)
		debit_note.posting_date = debit_note.bill_date = "2026-04-01"
		debit_note.set_posting_time = 1
		debit_note.items[0].rate = 1000
		debit_note.insert(ignore_permissions=True)
		debit_note.submit()
		pay_on(debit_note.name, "2026-04-05")
		row = result(self.company, 2026, supplier)
		self.assertEqual(row["amounts"]["1a"], 2000)

	@source("SRC-IRS-06")
	def test_1096_total_takes_the_listed_boxes(self):
		"""M8: box 5 of Form 1096 adds only the boxes that its instructions list (DEC-054)."""
		from usa_compliance.sources import load_data
		from usa_compliance.us_information_returns.copy_b import total_boxes_of

		data = load_data("form_1096")
		self.assertTrue({"1a", "3"} <= total_boxes_of(data, "1099-NEC"))
		self.assertNotIn("1b", total_boxes_of(data, "1099-NEC"))
		self.assertNotIn("2", total_boxes_of(data, "1099-INT"))
		self.assertNotIn("12", total_boxes_of(data, "1099-MISC"))

	def test_a_corrected_form_has_no_copy_b_link(self):
		"""The old link of a corrected form shows nothing."""
		from usa_compliance.us_information_returns import copy_b, filing

		supplier = ready_payee(self.company, "_Test 1099 Corrected Link")
		filing.lock_year(self.company, 2026)
		record = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		record.db_set("copy_b_token_hash", copy_b.token_hash("test-token"))
		with freeze_time("2027-01-15"):
			self.assertEqual(copy_b.record_of_token("test-token").name, record.name)
			record.db_set("status", "Corrected")
			self.assertIsNone(copy_b.record_of_token("test-token"))


class TestReviewRoundTwo(IntegrationTestCase):
	"""The fixes of review round P03-2 (phase-reports-usa/P03.md)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from usa_compliance.tests.utils import make_company

		cls.company = make_company("_Test 1099 Round Two Co", abbr="_T2R")
		give_company_ein_and_address(cls.company, "04-5550401")
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")

	def setUp(self):
		set_thresholds()

	def test_a_line_with_no_box_keeps_every_form_of_the_payee_out_of_the_lock(self):
		"""Blocker of round 2: no form is locked with a part of the amount."""
		from usa_compliance.us_information_returns import filing

		supplier = make_supplier("_Test 1099 Part Box")
		make_profile(supplier, address_line1="1 Test Way", city="Denver", state="CO", pincode="80202")
		pay_on(bill_with_box(self.company, supplier, 5000, "2026-02-01", box=NEC), "2026-02-05")
		pay_on(make_bill(self.company, supplier, 3000, posting_date="2026-02-02"), "2026-02-06")
		rows = [r for r in engine.results(self.company, 2026) if r["party"] == supplier]
		self.assertEqual({r["status"] for r in rows}, {engine.STATUS_EXCEPTION})
		filing.lock_year(self.company, 2026)
		self.assertFalse(frappe.db.exists(filing.RECORD, {"party": supplier}))

	def test_a_filed_year_takes_a_late_form_and_cancel_keeps_accepted_forms(self):
		"""A late original form is locked on a Filed year; a submission with accepted forms is not
		cancelled; a rejected form is exported again."""
		from usa_compliance.us_information_returns import filing

		first = ready_payee(self.company, "_Test 1099 Filed First", posting_date="2026-03-01")
		year = filing.lock_year(self.company, 2026)["filing_year"]
		submission = frappe.get_doc(
			filing.SUBMISSION, filing.export_iris_csv(self.company, 2026, "1099-NEC")[0]
		)
		submission.submit()
		submission.record_irs_result("Accepted", "TEST-RECEIPT-21")
		self.assertEqual(frappe.db.get_value(filing.YEAR, year, "status"), "Filed")
		self.assertRaises(frappe.ValidationError, submission.cancel)

		late = ready_payee(self.company, "_Test 1099 Filed Late", posting_date="2026-04-01")
		self.assertEqual(filing.lock_year(self.company, 2026)["added"], 1)
		self.assertEqual(frappe.db.get_value(filing.YEAR, year, "status"), "Locked")
		late_submission = frappe.get_doc(
			filing.SUBMISSION, filing.export_iris_csv(self.company, 2026, "1099-NEC")[0]
		)
		self.assertEqual(
			[r.form_record for r in late_submission.records],
			[frappe.db.get_value(filing.RECORD, {"party": late})],
		)
		late_submission.submit()
		late_submission.record_irs_result("Rejected", "TEST-RECEIPT-22")
		again = filing.export_iris_csv(self.company, 2026, "1099-NEC")
		self.assertEqual(len(again), 1)
		self.assertEqual(frappe.db.get_value(filing.RECORD, {"party": first}, "status"), "Accepted")

	def test_a_correction_records_its_portal_filing(self):
		"""INF-10: the correction keeps its own receipt ID."""
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test 1099 Portal Correction")
		filing.lock_year(self.company, 2026)
		original = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		original.db_set({"status": "Accepted", "receipt_id": "TEST-RECEIPT-23"})
		new = filing.correct_record(original.name, "Zero")
		filing.record_portal_filing(new, "TEST-RECEIPT-24", "Accepted")
		self.assertEqual(
			frappe.db.get_value(filing.RECORD, new, ["status", "receipt_id"]), ("Accepted", "TEST-RECEIPT-24")
		)

	def test_an_old_b_notice_with_no_company_applies_to_each_company(self):
		from usa_compliance.us_payee_tax import payee_tax

		supplier = make_supplier("_Test 1099 Old B-Notice")
		doc = frappe.get_doc("Payee Tax Profile", make_profile(supplier))
		doc.append("b_notices", {"company": self.company, "received_on": "2026-10-01", "kind": "First"})
		doc.save()
		frappe.db.set_value("US B-Notice", doc.b_notices[0].name, "company", None)
		doc.reload()
		self.assertEqual(len(payee_tax.open_b_notices(doc, self.company)), 1)

	def test_1042s_gross_includes_lines_with_no_box(self):
		from usa_compliance.us_information_returns import form_1042s

		supplier = make_supplier("_Test 1042-S No Box")
		make_profile(
			supplier,
			form="W-8BEN-E",
			tin=None,
			tin_type=None,
			signed_on="2026-01-05",
			w8_country="Germany",
			income_code_1042s="12 Other royalties (for example, copyright, software, broadcasting, endorsement payments)",
			ch3_exemption_code="04 Exempt or reduced withholding under tax treaty",
		)
		pay_on(make_bill(self.company, supplier, 20000, posting_date="2026-05-01"), "2026-05-05")
		row = next(r for r in form_1042s.rows(self.company, 2026) if r["party"] == supplier)
		self.assertEqual(row["gross_income"], 20000)

	def test_a_goods_vendor_with_no_w9_is_not_due_at_any_amount(self):
		"""Backup withholding for no TIN is for 1099 payees only."""
		supplier = make_supplier("_Test 1099 Goods Vendor", report_1099=0)
		make_profile(supplier, tin=None, signed_on=None)
		pay_on(make_bill(self.company, supplier, 300, posting_date="2026-05-01"), "2026-05-05")
		self.assertFalse([r for r in engine.results(self.company, 2026) if r["party"] == supplier])

	def test_the_export_splits_at_the_forms_limit(self):
		"""INF-08: a submission holds at most the forms of the limit."""
		from usa_compliance.us_information_returns import filing

		ready_payee(self.company, "_Test 1099 Split One", posting_date="2026-06-01")
		ready_payee(self.company, "_Test 1099 Split Two", posting_date="2026-06-02")
		filing.lock_year(self.company, 2026)
		with patch.object(
			filing, "limits", return_value={"forms_per_submission": 1, "records_per_file": 250}
		):
			made = filing.export_iris_csv(self.company, 2026, "1099-NEC")
		self.assertGreaterEqual(len(made), 2)
		self.assertTrue(all(len(frappe.get_doc(filing.SUBMISSION, s).records) == 1 for s in made))


class TestReviewRoundThree(IntegrationTestCase):
	"""The fixes of review round P03-3 (phase-reports-usa/P03.md)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from usa_compliance.tests.utils import make_company

		cls.company = make_company("_Test 1099 Round Three Co", abbr="_T3R")
		give_company_ein_and_address(cls.company, "04-5550501")
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")

	def setUp(self):
		set_thresholds()

	def test_a_rejected_form_goes_into_one_new_submission_and_an_old_cancel_leaves_it(self):
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test 1099 Rejected Once")
		filing.lock_year(self.company, 2026)
		first = frappe.get_doc(filing.SUBMISSION, filing.export_iris_csv(self.company, 2026, "1099-NEC")[0])
		first.submit()
		first.record_irs_result("Rejected", "TEST-RECEIPT-31")
		second = filing.export_iris_csv(self.company, 2026, "1099-NEC")
		with self.assertRaises(frappe.ValidationError):
			filing.export_iris_csv(self.company, 2026, "1099-NEC")
		frappe.get_doc(filing.SUBMISSION, second[0]).submit()
		first.reload()
		first.cancel()
		record = frappe.get_doc(filing.RECORD, {"party": supplier})
		self.assertEqual((record.status, record.submission), ("Sent", second[0]))

	def test_a_lock_refreshes_a_form_that_nothing_used_yet(self):
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test 1099 Late December", amount=2500)
		filing.lock_year(self.company, 2026)
		pay_on(bill_with_box(self.company, supplier, 400, "2026-12-20", box=NEC), "2026-12-28")
		filing.lock_year(self.company, 2026)
		names = frappe.get_all(filing.RECORD, {"party": supplier}, pluck="name")
		self.assertEqual(len(names), 1)
		self.assertEqual(json.loads(frappe.db.get_value(filing.RECORD, names[0], "boxes")), {"1a": 2900.0})

	def test_a_zero_correction_zeroes_the_state_rows(self):
		from usa_compliance.us_information_returns import filing

		supplier = ready_payee(self.company, "_Test 1099 Zero States")
		filing.lock_year(self.company, 2026)
		original = frappe.get_doc(filing.RECORD, {"party": supplier, "tax_year": 2026})
		original.db_set(
			{
				"status": "Accepted",
				"state_rows": json.dumps([{"state": "CA", "state_id": "", "income": 2500.0, "tax": 175.0}]),
			}
		)
		new = filing.correct_record(original.name, "Zero")
		rows = json.loads(frappe.db.get_value(filing.RECORD, new, "state_rows"))
		self.assertEqual([(r["state"], r["income"], r["tax"]) for r in rows], [("CA", 0.0, 0.0)])

	def test_the_payee_signs_a_w9_while_an_old_b_notice_waits_for_its_company(self):
		from usa_compliance.us_payee_tax import w9_portal

		supplier = make_supplier("_Test 1099 W-9 Old Notice")
		doc = frappe.get_doc("Payee Tax Profile", make_profile(supplier))
		doc.append("b_notices", {"company": self.company, "received_on": "2026-10-01", "kind": "First"})
		doc.save()
		frappe.db.set_value("US B-Notice", doc.b_notices[0].name, "company", None)
		request = frappe._dict(party_type="Supplier", party=supplier, company=self.company)
		w9_portal.save_profile(request, {"legal_name": "Old Notice LLC", "signed_on": "2026-11-01"}, 0)
		self.assertEqual(frappe.db.get_value("Payee Tax Profile", doc.name, "legal_name"), "Old Notice LLC")
