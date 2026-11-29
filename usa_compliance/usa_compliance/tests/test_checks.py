"""P04 (CHK-01 to CHK-14): US checks on the core cheque model (PR #61363 with C3 and C4).

Core tests cover the generic parts (test_cheque, test_cheque_book, test_cheque_layout). These tests
cover the US rules and the requirement scenarios US-CHK-01 to US-CHK-06 with a US company.
"""

import os

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.payee_fixtures import make_bill, make_profile, make_supplier, payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_banking import checks

GOLDEN_MICR = os.path.join(
	os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "tests", "golden", "2026", "micr_line.txt"
)
ROUTING = "123456780"  # fictitious, test only
ON_US = "1234567890"
MODE = "_Test US Check"


def us_bank_account(name="_Test US Check Bank", check_stock="Blank"):
	from erpnext.accounts.doctype.account.test_account import create_account

	company = payee_company()
	abbr = frappe.get_cached_value("Company", company, "abbr")
	parent = frappe.db.get_value(
		"Account", {"company": company, "account_type": "Bank", "is_group": 1}
	) or frappe.db.get_value("Account", {"company": company, "account_name": "Bank Accounts", "is_group": 1})
	account = create_account(account_name=name, account_type="Bank", company=company, parent_account=parent)
	if not frappe.db.exists("Bank", "_Test US Bank"):
		frappe.get_doc({"doctype": "Bank", "bank_name": "_Test US Bank"}).insert()
	bank_account = frappe.db.get_value("Bank Account", {"account": account})
	if not bank_account:
		bank_account = (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": f"{name} {abbr}",
					"bank": "_Test US Bank",
					"is_company_account": 1,
					"company": company,
					"account": account,
					"us_routing_number": ROUTING,
					"us_check_stock": check_stock,
					"us_micr_on_us": ON_US,
				}
			)
			.insert()
			.name
		)
	return bank_account, account


def check_mode():
	if not frappe.db.exists("Mode of Payment", MODE):
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": MODE, "type": "Bank"}).insert()
	frappe.db.set_value("Mode of Payment", MODE, "requires_cheque_book", 1)
	return MODE


def check_payment(
	bank_account,
	ledger,
	book,
	supplier,
	amount=500,
	print_later=True,
	cheque_no=None,
	posting_date="2026-03-02",
):
	from usa_compliance.tests.payee_fixtures import pay

	payment = pay(
		make_bill(payee_company(), supplier, amount, posting_date=posting_date), posting_date=posting_date
	)
	payment.update(
		{
			"paid_from": ledger,
			"bank_account": bank_account,
			"mode_of_payment": check_mode(),
			"cheque_book": book,
			"print_later": int(print_later),
			"reference_no": cheque_no,
		}
	)
	payment.insert()
	payment.submit()
	return payment


class TestUSChecks(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		set_area("enable_checks", True)
		set_area("enable_payee_tax", True)
		cls.company = payee_company()
		cls.bank_account, cls.ledger = us_bank_account()
		cls.book = make_cheque_book(cls.bank_account, "004501", "004530").name
		cls.supplier = make_supplier("_Test Check Payee")
		make_profile(cls.supplier)

	def pay(self, **args):
		return check_payment(self.bank_account, self.ledger, self.book, self.supplier, **args)

	@source("SRC-BNK-16", "SRC-BNK-17")
	def test_micr_line_equals_the_golden_string(self):
		"""US-CHK-05, DEC-212: the MICR line of a test account, one character for each position."""
		with open(GOLDEN_MICR, encoding="utf-8") as fh:
			golden = fh.read().rstrip("\n")
		line = checks.micr_line("004517", ROUTING, ON_US)
		self.assertEqual(line, golden)

		def at(first: int, last: int) -> str:
			# Position n is the character n - 14 from the right end (the line ends at position 14)
			return line[len(line) - last + 13 : len(line) - first + 14]

		self.assertEqual(at(33, 43), f"⑆{ROUTING}⑆")
		self.assertEqual(at(44, 44), " ")
		self.assertEqual(at(14, 14), "⑈")
		self.assertEqual(at(45, 52), "⑈004517⑈")
		# A longer check number or on-us field never moves the routing field
		longer = checks.micr_line("12345678", ROUTING, "123-4567-890")
		self.assertEqual(longer[len(longer) - 43 + 13 : len(longer) - 33 + 14], f"⑆{ROUTING}⑆")
		self.assertTrue(longer.endswith("123⑉4567⑉890⑈"))

	@source("SRC-BNK-16", "SRC-BNK-17")
	def test_the_on_us_field_fits_positions_14_to_32_and_holds_micr_characters(self):
		# 18 characters and the closing symbol fill 14 to 32; "⑈1⑈" fills 45 to 47
		full = checks.micr_line("1", ROUTING, "1" * 18)
		self.assertEqual(len(full), 47 - 14 + 1)
		self.assertTrue(full.endswith(f"⑆{ROUTING}⑆{'1' * 18}⑈"))
		for bad in ("1" * 19, "12AB34", "12²34"):
			self.assertRaises(frappe.ValidationError, checks.micr_line, "1", ROUTING, bad)
		self.assertRaises(frappe.ValidationError, checks.micr_line, "1", "12345678", ON_US)
		for cheque_no in ("A1", "1" * 19, "\uff11\uff12"):  # the last: full-width digits
			self.assertRaises(frappe.ValidationError, checks.micr_line, cheque_no, ROUTING, ON_US)
		# The field given with its closing symbol prints one symbol; spaces around the number go
		self.assertEqual(
			checks.micr_line(" 004517 ", ROUTING, f"{ON_US}⑈"), checks.micr_line("004517", ROUTING, ON_US)
		)
		# 18 digits of check number end at position 64, 1/8 inch from the left edge of the check
		self.assertEqual(len(checks.micr_line("1" * 18, ROUTING, ON_US)), 64 - 14 + 1)
		# An on-us field with no number is refused
		for empty in ("⑈", " ⑈ ", "-"):
			self.assertRaises(frappe.ValidationError, checks.micr_line, "1", ROUTING, empty)
		# The face of the layout sets the last position: Letter 64, A4 62, a wallet cheque 46
		letter = frappe._dict(cheque_size="Letter", layout="Voucher, cheque on top")
		a4 = frappe._dict(cheque_size="A4", layout="Voucher, cheque on top")
		wallet = frappe._dict(cheque_size="Letter", layout="Wallet")
		self.assertEqual([checks.last_position(t) for t in (letter, a4, wallet)], [64, 62, 46])
		self.assertRaisesRegex(
			frappe.ValidationError, "ends at position 46", checks.micr_line, "1", ROUTING, ON_US, 46
		)
		self.assertRaises(frappe.ValidationError, checks.micr_line, "1" * 17, ROUTING, ON_US, 62)
		bank = frappe.get_doc("Bank Account", self.bank_account)
		bank.us_micr_on_us = "12AB34"
		self.assertRaises(frappe.ValidationError, bank.save)

	@source("SRC-BNK-16", "SRC-BNK-17", "SRC-BNK-18")
	def test_blank_stock_prints_the_micr_line_and_the_stale_text(self):
		from erpnext.accounts.doctype.cheque_print_template.cheque_layout import cheque_values

		payment = self.pay(print_later=False, cheque_no="004501")
		template = frappe._dict(layout="Voucher, cheque on top", printer_offsets=[])
		values = cheque_values(frappe.get_doc("Payment Entry", payment.name), template)
		self.assertEqual(values["micr_line"], checks.micr_line("004501", ROUTING, ON_US))
		self.assertEqual(values["void_text"], "Void after 6 months")
		# Position 14 ends 5/16 + 13/8 inch from the right edge; the characters stand 3/16 inch above
		# the bottom; one character is 1/8 inch: the font is 751/1000 em wide
		css = values["micr_css"]
		self.assertIn("bottom: 0.1875in; right: 1.9375in;", css)
		self.assertIn("font-size: 0.16644in; line-height: 1em;", css)
		self.assertIn("white-space: pre;", css)
		self.assertTrue(values["micr_font"].startswith("data:font/otf;base64,"))
		# The print view is a copy: the hook builds no MICR line, so a bad number cannot stop it
		self.assertEqual(
			checks.cheque_print_context(frappe.get_doc("Payment Entry", payment.name), template, copy=True),
			{"void_text": "Void after 6 months"},
		)

	def test_print_later_jam_and_reissue(self):
		"""US-CHK-01: print 3 checks, the second jams: it becomes Cancelled (Spoiled), its payment gets
		the next number."""
		from erpnext.accounts.doctype.cheque.cheque_payment import issue_cheques, spoil_cheques
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		account, ledger = us_bank_account("_Test US Check Bank Jam")
		book = make_cheque_book(account, "007001", "007010").name
		payments = [check_payment(account, ledger, book, self.supplier) for _ in range(3)]
		issued = issue_cheques([p.name for p in payments])
		numbers = [row["cheque_no"] for row in issued]
		self.assertEqual(len(set(numbers)), 3)
		new = spoil_cheques([payments[1].name])[0]
		old = frappe.get_doc("Cheque", issued[1]["cheque"])
		self.assertEqual((old.status, old.cancellation_reason), ("Cancelled", "Spoiled"))
		self.assertGreater(int(new["cheque_no"]), max(int(n) for n in numbers))
		from usa_compliance.us_banking.page.print_checks.print_checks import get_print_queue

		# The reissued payment waits in the queue with its new number, ready to print (review P04-2)
		rows = get_print_queue(self.company, account)["rows"]
		jammed = next(r for r in rows if r.name == payments[1].name)
		self.assertEqual(jammed.cheque_no, new["cheque_no"])

	def test_a_number_is_used_once_in_each_bank_account(self):
		"""US-CHK-03: the same number on the same bank account is refused; on another bank account it is
		allowed."""
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		self.pay(print_later=False, cheque_no="004510")
		self.assertRaises(frappe.ValidationError, self.pay, print_later=False, cheque_no="004510")
		other_account, other_ledger = us_bank_account("_Test US Check Bank Two")
		other_book = make_cheque_book(other_account, "004510", "004512").name
		payment = check_payment(
			other_account, other_ledger, other_book, self.supplier, print_later=False, cheque_no="004510"
		)
		self.assertEqual(payment.reference_no, "004510")

	def test_gap_alert_names_a_skipped_number(self):
		"""US-CHK-06: number 004517 Available below issued 004522 shows in the gap alert."""
		from usa_compliance.us_banking.report.check_register import check_register

		self.pay(print_later=False, cheque_no="004522")
		_columns, _rows, message, _chart, _summary = check_register.execute(
			{"company": self.company, "bank_account": self.bank_account, "as_on": "2026-03-10"}
		)
		self.assertIn("004517", message)

	@source("SRC-BNK-13")
	def test_stale_and_aging_follow_the_six_months(self):
		from usa_compliance.us_banking.report.check_register import check_register

		self.assertFalse(checks.is_stale("2026-01-15", "2026-07-15"))
		self.assertTrue(checks.is_stale("2026-01-15", "2026-07-16"))
		self.pay(print_later=False, cheque_no="004525", posting_date="2026-01-15")
		_c, rows, _m, _ch, _s = check_register.execute(
			{
				"company": self.company,
				"bank_account": self.bank_account,
				"view": "Stale",
				"as_on": "2026-08-01",
			}
		)
		row = next(r for r in rows if r["cheque_no"] == "004525")
		self.assertEqual((row["check_status"], row["aging"]), ("Stale", "More than 180"))

	@source("SRC-BNK-13")
	def test_a_stop_payment_reminder_comes_before_it_lapses(self):
		self.pay(print_later=False, cheque_no="004528")
		cheque = frappe.get_doc("Cheque", f"{self.book}-004528")
		cheque.stop_payment("2026-03-01", "Lost in the mail", 30)
		self.assertEqual(str(checks.stop_lapses_on("2026-03-01")), "2026-09-01")
		manager = "_test_check_manager@example.com"
		if not frappe.db.exists("User", manager):
			frappe.get_doc(
				{"doctype": "User", "email": manager, "first_name": "Checks", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		from usa_compliance.tests.utils import make_company

		make_company("_Test Checks Other Co", abbr="_TCO")
		other_manager = "_test_check_manager_other@example.com"
		if not frappe.db.exists("User", other_manager):
			frappe.get_doc(
				{"doctype": "User", "email": other_manager, "first_name": "Other", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
			frappe.get_doc(
				{
					"doctype": "User Permission",
					"user": other_manager,
					"allow": "Company",
					"for_value": "_Test Checks Other Co",
				}
			).insert(ignore_permissions=True)
		manual = frappe.get_doc(
			{
				"doctype": "ToDo",
				"allocated_to": "Administrator",
				"reference_type": "Cheque",
				"reference_name": cheque.name,
				"description": "Call the vendor about this check",
			}
		).insert(ignore_permissions=True)
		checks.remind_stop_payments("2026-08-24")  # 8 days before the lapse: not yet
		self.assertFalse(
			frappe.db.exists("ToDo", {"reference_name": cheque.name, "role": "Accounts Manager"})
		)
		checks.remind_stop_payments("2026-08-27")  # a missed day still reminds
		checks.remind_stop_payments("2026-08-28")  # an open To Do is not repeated
		todos = frappe.get_all(
			"ToDo",
			{"reference_type": "Cheque", "reference_name": cheque.name, "role": "Accounts Manager"},
			pluck="allocated_to",
		)
		self.assertIn(manager, todos)
		self.assertNotIn(other_manager, todos)  # it may not read a check of another company
		self.assertEqual(len(todos), len(set(todos)))
		# A renewal gives a new lapse date and a new reminder; the old one closes (review P04-4)
		cheque.reload()
		cheque.stop_payment("2026-08-28", "Renewed with the bank", 0)
		checks.remind_stop_payments("2026-08-29")  # the old reminder closes at once
		self.assertFalse(
			frappe.db.exists("ToDo", {"reference_name": cheque.name, "status": "Open", "date": "2026-09-01"})
		)
		checks.remind_stop_payments("2027-02-22")
		new = frappe.get_all(
			"ToDo",
			{
				"reference_type": "Cheque",
				"reference_name": cheque.name,
				"allocated_to": manager,
				"status": "Open",
			},
			pluck="date",
		)
		self.assertEqual([str(d) for d in new], ["2027-02-28"])
		# A hand-made To Do on the check is not the job's: it stays open (review P04-6)
		self.assertEqual(frappe.db.get_value("ToDo", manual.name, "status"), "Open")

	def test_blank_stock_needs_the_routing_number(self):
		doc = frappe.get_doc("Bank Account", self.bank_account)
		doc.us_routing_number = "12345"
		self.assertRaisesRegex(frappe.ValidationError, "9 digits", doc.save)
		doc.reload()
		doc.us_micr_on_us = ""
		self.assertRaisesRegex(frappe.ValidationError, "MICR on-us", doc.save)


class TestChecksSetupStep(IntegrationTestCase):
	def test_the_checks_step_makes_the_book_and_the_us_layout(self):
		set_area("enable_checks", True)
		company = payee_company()
		bank_account, _ledger = us_bank_account("_Test US Check Bank Setup", check_stock="")
		result = checks.save_checks_step(company, bank_account, "Blank", "1001", ROUTING, ON_US)
		self.assertEqual(result["template"], checks.US_TEMPLATE)
		self.assertTrue(
			frappe.db.exists(
				"Cheque Book",
				{"bank_account": bank_account, "cheque_start_no": "001001", "cheque_end_no": "002000"},
			)
		)
		self.assertEqual(frappe.db.get_value("Bank Account", bank_account, "auto_cheque_book"), 1)
		self.assertEqual(frappe.db.get_value("Cheque Print Template", checks.US_TEMPLATE, "unit"), "in")
		self.assertTrue(checks.checks_state(company)["done"])
		# A site with a company outside the US keeps its shared Check mode (review P04-1)
		from usa_compliance.tests.utils import make_company

		make_company("_Test Checks India Co", country="India", abbr="_TCI")
		self.assertEqual(checks.check_mode_of_payment(), checks.US_CHECK_MODE)
		self.assertEqual(
			frappe.db.get_value("Mode of Payment", checks.US_CHECK_MODE, "requires_cheque_book"), 1
		)
