"""P06 (BNK-01 to BNK-04): bank data in. US-BNK-01 (a BAI2 statement with its balances and a paid
check that clears its cheque) and US-BNK-02 (an ACH return R03 reverses its payment and stops the
bank account; a change notice C01 becomes a pending bank detail change). Fictitious data, fixed
dates; the files are made in the tests."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.classes.context_managers import freeze_time
from frappe.utils import flt
from frappe.utils.file_manager import save_file

from usa_compliance.tests import ach_fixtures as fx
from usa_compliance.tests.payee_fixtures import payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_banking import returns, statements


def attach(name: str, content: str) -> str:
	return save_file(name, content, None, None, is_private=1).file_url


def returned_entry(entry: str) -> str:
	"""The entry as a bank returns it (SRC-BNK-05): the routing number of the ODFI (the first 8
	digits of the trace number) in positions 04-11, and the addenda indicator 1."""
	return entry[:3] + entry[79:87] + entry[11:78] + "1" + entry[79:]


def place(fields: dict, values: dict, first: str) -> str:
	"""A 94-character record: `first` at position 1, then each value at its (start, end)."""
	line = list(first.ljust(94))
	for field, value in values.items():
		start, end = fields[field]
		text = str(value).ljust(end - start + 1)[: end - start + 1]
		line[start - 1 : end] = list(text)
	return "".join(line)


class TestBAI2Statement(IntegrationTestCase):
	@source("SRC-BNK-06")
	def test_the_type_codes_come_from_the_bai2_source(self):
		codes = statements.bai2_type_codes()
		self.assertEqual(codes["010"]["balance"], "opening_ledger")
		self.assertEqual(codes["045"]["balance"], "closing_available")
		self.assertEqual((codes["475"]["transaction"], codes["475"]["cheque_paid"]), ("DB", True))
		self.assertEqual(codes["195"]["transaction"], "CR")

	@source("SRC-BNK-06")
	def test_a_bai2_statement_reads_its_balances_and_clears_cheque_004520(self):
		"""US-BNK-01."""
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		from usa_compliance.usa_compliance.tests.test_checks import check_payment

		set_area("enable_checks", True)
		bank, ledger = fx.company_bank_account("_T BAI2 Company", us_check_stock="Pre-printed")
		book = make_cheque_book(bank, "004501", "004530").name
		payment = check_payment(
			bank,
			ledger,
			book,
			fx.supplier("_Test BAI2 Payee"),
			amount=125.40,
			print_later=False,
			cheque_no="004520",
		)
		account_no = frappe.db.get_value("Bank Account", bank, "bank_account_no")
		lines = [
			"01,BANKID,PAYERCO,260305,0600,1,,,2/",
			"02,PAYERCO,BANKID,1,260304,2400,USD,2/",
			f"03,{account_no},USD,010,500000,,,015,487460,,,040,480000,,,045,475000,,/",
			"16,475,12540,0,B004520,004520,CHECK PAID/",
			"16,195,1000,0,B900001,,INCOMING WIRE/",
		]
		total = 500000 + 487460 + 480000 + 475000 + 12540 + 1000
		lines += [f"49,{total},4/", f"98,{total},1,6/", f"99,{total},1,8/"]
		doc = frappe.get_doc(
			{
				"doctype": "Bank Statement File",
				"bank_account": bank,
				"file": attach("march.bai", "\n".join(lines) + "\n"),
			}
		).insert()
		result = doc.import_statement()
		self.assertEqual((result["imported"], result["cheques_cleared"]), (2, 1))
		doc.reload()
		self.assertEqual(
			(doc.file_format, doc.opening_balance, doc.closing_balance, doc.closing_available_balance),
			("BAI2", 5000.0, 4874.6, 4750.0),
		)
		self.assertTrue(frappe.db.get_value("Payment Entry", payment.name, "clearance_date"))


class TestACHReturns(IntegrationTestCase):
	# Each class that runs these fixtures names its records apart
	PREFIX = "RET"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		# A schema change of an earlier test commits (L-010): names of this run never meet an older run
		cls.PREFIX = f"{cls.PREFIX}{frappe.generate_hash(length=5).upper()}"
		cls.company_bank, cls.ledger = fx.company_bank_account(f"_T ACH Return {cls.PREFIX}")
		cls.accounts, cls.invoices, payments = {}, {}, []
		for key, routing, account_no in (("R", "111111118", "7100100100"), ("C", "222222226", "7200200200")):
			party = fx.supplier(f"_Test ACH {cls.PREFIX} Supplier {key}")
			cls.accounts[key] = fx.party_bank_account(
				"Supplier", party, f"ACH-{cls.PREFIX}-{key}", routing, account_no
			)
			cls.invoices[key] = fx.bill(party, 310 if key == "R" else 120, f"RB-{cls.PREFIX}-{key}")
			payments.append(
				fx.ach_payment(
					f"_T-ACH-{cls.PREFIX}-{key}",
					cls.invoices[key],
					cls.company_bank,
					cls.ledger,
					cls.accounts[key],
				)
			)
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file, get_bank_file_content
		from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

		order = fx.payment_order(cls.company_bank, payments)
		with freeze_time("2026-03-03 10:00:00"):
			name = make_bank_file(order.name)
		download_bank_file(name)
		cls.file_lines = get_bank_file_content(frappe.get_doc("Bank File", name))[1].decode().splitlines()
		cls.traces = frappe.parse_json(frappe.db.get_value("Bank File", name, "us_ach_marks"))["traces"]

	def trace_of(self, key):
		return next(t for t, v in self.traces.items() if v["bank_account"] == self.accounts[key])

	def return_file(self, items) -> str:
		"""A return file of the bank: the header, each returned entry with its addenda, the trailer."""
		entry_fields = returns.entry_fields()
		lines = [self.file_lines[0], self.file_lines[1]]
		for trace, addenda, values in items:
			entry = next(l for l in self.file_lines if l.startswith("6") and l[79:94] == trace)
			lines.append(returned_entry(entry))
			layout = returns.addenda_fields(addenda)
			lines.append(
				place(
					layout,
					{
						"addenda_type_code": addenda,
						"original_entry_trace_number": trace,
						# The routing number of the payee moves to the addenda
						"original_receiving_dfi": entry[3:11],
						**values,
					},
					"7",
				)
			)
		self.assertTrue(all(len(l) == 94 for l in lines))
		self.assertTrue(entry_fields["amount"])
		return "\n".join([*lines, "8".ljust(94, "0"), "9".ljust(94, "0")]) + "\n"

	def process(self, content):
		doc = frappe.get_doc(
			{
				"doctype": "ACH Return",
				"bank_account": self.company_bank,
				"received_on": "2026-03-06",
				"file": attach("returns.ach", content),
			}
		).insert()
		doc.process_file()
		return doc.reload() or doc

	@source("SRC-BNK-05")
	def test_a_return_reverses_its_payment_and_a_change_waits_for_approval(self):
		"""US-BNK-02: R03 reverses the payment and stops the bank account; C01 is a pending change."""
		content = self.return_file(
			[
				(self.trace_of("R"), "99", {"return_reason_code": "R03"}),
				(self.trace_of("C"), "98", {"change_code": "C01", "corrected_data": "9998887776"}),
			]
		)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", self.invoices["R"], "outstanding_amount"), 0)
		doc = self.process(content)
		self.assertEqual(doc.status, "Processed")
		by_code = {row.code: row for row in doc.entries}
		self.assertEqual((by_code["R03"].status, by_code["R03"].document_type), ("Done", "Journal Entry"))
		self.assertEqual(by_code["R03"].code_name, "No Account / Unable to Locate Account")
		self.assertEqual(
			frappe.db.get_value("Purchase Invoice", self.invoices["R"], "outstanding_amount"), 310
		)
		self.assertEqual(
			frappe.db.get_value("Bank Account", self.accounts["R"], ["us_ach_state", "us_ach_return_code"]),
			("Returned", "R03"),
		)
		change = frappe.get_doc("Bank Detail Change", by_code["C01"].document)
		self.assertEqual(change.status, "Pending")
		self.assertIn("9998887776", [row.new_value for row in change.changes])
		# The corrected data of the entry keeps the last 4 characters only
		self.assertEqual(by_code["C01"].corrected_data, "******7776")

		# Final review 3 A-B2, 4 A-B1: the 1099 engine leaves out the reversal and the returned
		# payment, also when the return is in the next year (a payment of December returned in
		# January and paid again counts once, in the year of the payment that arrived)
		reversal = by_code["R03"].document
		payment = by_code["R03"].source_name
		company = frappe.db.get_value("Journal Entry", reversal, "company")
		self.assertIn(reversal, returns.payment_reversal_journals(company))
		self.assertIn(payment, returns.reversed_payment_entries(company))
		frappe.db.set_value("Journal Entry", reversal, "posting_date", "2027-01-05")
		self.assertIn(payment, returns.reversed_payment_entries(company))
		self.assertIn(reversal, returns.payment_reversal_journals(company))
		frappe.db.set_value("Journal Entry", reversal, "posting_date", "2026-03-06")

		# A stopped account gets no new file
		from usa_compliance.us_banking import nacha

		self.assertRaisesRegex(
			frappe.ValidationError,
			"returned an ACH entry",
			nacha.check_party_bank,
			self.accounts["R"],
			"Supplier",
			f"_Test ACH {self.PREFIX} Supplier R",
			False,
			None,
		)
		# The same file twice is refused
		self.assertRaisesRegex(frappe.ValidationError, "processed already", self.process, content)

	def test_an_unknown_trace_or_code_waits_for_review(self):
		doc = self.process(
			self.return_file([(self.trace_of("C"), "99", {"return_reason_code": "R99"})]).replace(
				self.trace_of("C"), self.trace_of("C")[:-3] + "999", 2
			)
		)
		self.assertEqual(doc.status, "Review")
		self.assertEqual(doc.entries[0].status, "Review")


def sales_invoice(customer: str, amount: float) -> str:
	company = payee_company()
	doc = frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": company,
			"customer": customer,
			"posting_date": "2026-03-02",
			"due_date": "2026-03-30",
			"set_posting_time": 1,
			"items": [
				{
					"item_name": "Test service",
					"description": "Test service",
					"qty": 1,
					"rate": amount,
					"uom": "Nos",
					"income_account": frappe.db.get_value(
						"Account", {"company": company, "root_type": "Income", "is_group": 0}
					),
				}
			],
		}
	).insert(ignore_permissions=True)
	doc.submit()
	return doc.name


def customer(name: str) -> str:
	if not frappe.db.exists("Customer", name):
		group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_group": group}).insert(
			ignore_permissions=True
		)
	return name


class TestLockbox(IntegrationTestCase):
	def test_lines_match_open_invoices_and_the_rest_wait_for_review(self):
		"""BNK-06: a matched line becomes a Payment Entry; a line that matches nothing waits."""
		set_area("enable_ach", True)
		bank, _ledger = fx.company_bank_account("_T Lockbox Company")
		buyer = customer("_Test Lockbox Customer")
		first, second = sales_invoice(buyer, 150), sales_invoice(buyer, 50)
		third = sales_invoice(buyer, 75)
		content = "\n".join(
			[
				"Payer,Check Number,Amount,Remittance",
				f'Lockbox Customer,1001,200.00,"{first}, {second}"',
				"Someone Else,1002,40.00,INV-NOT-OURS",
				f"Lockbox Customer,1003,70.00,{third}",
			]
		)
		doc = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach("lockbox.csv", content),
			}
		).insert()
		self.assertEqual(doc.match_lines(), {"matched": 1, "review": 2})
		doc.reload()
		self.assertEqual([row.status for row in doc.lines], ["Matched", "Review", "Review"])
		self.assertIn("invoices owe", doc.lines[2].note)
		self.assertEqual(doc.post_matched(), {"posted": 1})
		self.assertEqual(frappe.db.get_value("Sales Invoice", first, "outstanding_amount"), 0)
		self.assertEqual(frappe.db.get_value("Sales Invoice", second, "outstanding_amount"), 0)

		# The user names the customer of the short check: it pays the oldest open invoice in part
		doc.reload()
		doc.lines[2].customer = buyer
		doc.save()
		doc.match_lines()
		doc.reload()
		self.assertEqual(doc.lines[2].status, "Matched")
		doc.post_matched()
		self.assertEqual(frappe.db.get_value("Sales Invoice", third, "outstanding_amount"), 5)


class TestDepositsStep(IntegrationTestCase):
	def test_the_step_sends_checks_and_cash_to_undeposited_funds(self):
		"""DEP-01: checks and cash received default to Undeposited Funds for a US company."""
		from erpnext.accounts.doctype.bank_deposit.bank_deposit import get_receipt_account

		from usa_compliance.us_banking import deposits
		from usa_compliance.us_banking.checks import check_mode_of_payment

		company = payee_company()
		check_mode = check_mode_of_payment()
		state = deposits.save_deposits_step(company, 1)
		self.assertTrue(state["done"] and state["use_undeposited_funds"])
		self.assertIn(check_mode, state["held"])
		self.assertEqual(
			frappe.db.get_value("Account", state["account"], "account_type"), "Undeposited Funds"
		)
		self.assertEqual(get_receipt_account(check_mode, company), state["account"])
		state = deposits.save_deposits_step(company, 0)
		self.assertFalse(state["use_undeposited_funds"])
		self.assertNotEqual(get_receipt_account(check_mode, company), state["account"])


class TestACHReturnsReview(TestACHReturns):
	PREFIX = "RET2"
	"""Review P06-1: the same trace number in two files, a second return of one entry, dishonored
	returns, withheld tax, one request of an order, the release of an account, a file made before a
	return."""

	def send(self, key, amount, day):
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file, get_bank_file_content
		from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

		party = fx.supplier(f"_Test ACH {self.PREFIX} Second {key}")
		account = fx.party_bank_account(
			"Supplier", party, f"ACH-{self.PREFIX}-2{key}", "111111118", f"73{key}0300"
		)
		invoice = fx.bill(party, amount, f"RB2-{self.PREFIX}-{key}")
		payment = fx.ach_payment(
			f"_T-ACH-{self.PREFIX}-2{key}", invoice, self.company_bank, self.ledger, account
		)
		order = fx.payment_order(self.company_bank, [payment])
		with freeze_time(f"{day} 11:00:00"):
			name = make_bank_file(order.name)
		download_bank_file(name)
		lines = get_bank_file_content(frappe.get_doc("Bank File", name))[1].decode().splitlines()
		trace = next(
			t
			for t, v in frappe.parse_json(frappe.db.get_value("Bank File", name, "us_ach_marks"))[
				"traces"
			].items()
		)
		return invoice, account, lines, trace, name

	def return_of(self, lines, trace, code):
		layout = returns.addenda_fields("99")
		entry = next(l for l in lines if l.startswith("6") and l[79:94] == trace)
		addenda = place(
			layout,
			{
				"addenda_type_code": "99",
				"original_entry_trace_number": trace,
				"original_receiving_dfi": entry[3:11],
				"return_reason_code": code,
			},
			"7",
		)
		return (
			"\n".join(
				[
					lines[0],
					lines[1],
					returned_entry(entry),
					addenda,
					"8".ljust(94, "0"),
					"9".ljust(94, "0"),
				]
			)
			+ "\n"
		)

	def test_the_same_trace_in_two_files_reverses_the_right_payment_once(self):
		first_invoice, first_account, first_lines, first_trace, first_file = self.send("A", 310, "2026-03-09")
		second_invoice, second_account, second_lines, second_trace, _file = self.send("B", 310, "2026-03-10")
		self.assertEqual(first_trace, second_trace)  # each file counts its entries from one
		doc = self.process(self.return_of(first_lines, first_trace, "R03"))
		self.assertEqual((doc.entries[0].status, doc.entries[0].bank_file), ("Done", first_file))
		self.assertEqual(frappe.db.get_value("Purchase Invoice", first_invoice, "outstanding_amount"), 310)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", second_invoice, "outstanding_amount"), 0)
		self.assertEqual(frappe.db.get_value("Bank Account", second_account, "us_ach_state"), "None")

		# A second file with a return of the same entry is not reversed again
		again = self.process(self.return_of(first_lines, first_trace, "R02"))
		self.assertEqual(again.entries[0].status, "Review")
		self.assertIn("returned already", again.entries[0].action)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", first_invoice, "outstanding_amount"), 310)

		# A dishonored return is checked with the bank, not acted on
		dishonored = self.process(self.return_of(second_lines, second_trace, "R69"))
		self.assertEqual(dishonored.entries[0].status, "Review")
		self.assertEqual(frappe.db.get_value("Purchase Invoice", second_invoice, "outstanding_amount"), 0)

		# The account of the first payment: released by an Accounts Manager with a reason
		returns.release_returned_account(first_account, "The party confirmed the account number.")
		# Back to the state before the return (this account had no prenote)
		self.assertEqual(frappe.db.get_value("Bank Account", first_account, "us_ach_state"), "None")

	def test_a_file_made_before_a_return_of_its_account_goes_out_no_more(self):
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file

		_invoice, account, _lines, _trace, name = self.send("C", 45, "2026-03-11")
		frappe.db.set_value("Bank Account", account, "us_ach_state", "Returned")
		self.assertRaisesRegex(frappe.ValidationError, "returned an ACH entry", download_bank_file, name)

	def test_a_withheld_payment_reverses_the_net_and_the_tax(self):
		"""The bank paid the net (100 less 24 withheld): the reversal debits the bank with 76, takes
		back the 24 of tax and opens the invoice for 100."""
		from usa_compliance.tests.payee_fixtures import make_supplier
		from usa_compliance.us_payee_tax import withholding

		was_on = frappe.db.get_single_value("USA Compliance Settings", "enable_payee_tax")
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		try:
			party = make_supplier(f"_Test ACH {self.PREFIX} Withheld")
			account = fx.party_bank_account("Supplier", party, f"ACH-{self.PREFIX}-WH", "111111118", "7444")
			payment = fx.ach_payment(
				f"_T-ACH-{self.PREFIX}-WH",
				fx.bill(party, 100, f"RWH-{self.PREFIX}"),
				self.company_bank,
				self.ledger,
				account,
			)
		finally:
			set_area("enable_payee_tax", bool(was_on))
		rows, bank_amount = returns.reversal_rows({"entry": payment}, frappe._dict(party=party), self.ledger)
		self.assertEqual(bank_amount, 76)
		# The party is credited with the 100 it was paid; the 24 of tax is taken back (debited)
		self.assertEqual(sorted((r["debit"], r["credit"]) for r in rows), [(0.0, 100.0), (24.0, 0.0)])

	def test_a_payment_with_a_deduction_is_reversed_exactly(self):
		"""Review P06-4 B1: a payment of 105 for a bill of 100 with a deduction of 5 to an expense:
		the reversal credits the party 100 and the expense 5, and debits the bank 105."""
		party = fx.supplier(f"_Test ACH {self.PREFIX} Deduction")
		account = fx.party_bank_account("Supplier", party, f"ACH-{self.PREFIX}-DE", "111111118", "7888")
		payment = fx.ach_payment(
			f"_T-ACH-{self.PREFIX}-DE",
			fx.bill(party, 100, f"RDE-{self.PREFIX}"),
			self.company_bank,
			self.ledger,
			account,
			submit=False,
		)
		expense = frappe.db.get_value(
			"Account", {"company": payment.company, "root_type": "Expense", "is_group": 0}
		)
		payment.paid_amount = payment.received_amount = 105
		payment.append(
			"deductions",
			{
				"account": expense,
				"cost_center": frappe.get_cached_value("Company", payment.company, "cost_center"),
				"amount": -5,
			},
		)
		payment.save()
		payment.submit()
		rows, bank_amount = returns.reversal_rows({"entry": payment}, frappe._dict(party=party), self.ledger)
		self.assertEqual(bank_amount, payment.paid_amount)
		doc = frappe._dict(
			bank_account=self.company_bank, company=payment.company, received_on="2026-03-20", name="TEST"
		)
		row = frappe._dict(
			trace_number=f"T{self.PREFIX}", bank_file=f"BF{self.PREFIX}", code="R03", code_name="test"
		)
		reversal = returns.make_reversal(doc, row, {"entry": payment}, rows, bank_amount)
		# The payment and its reversal net to zero on every account and every party
		net = {}
		for voucher in (payment.name, reversal.name):
			for gl in frappe.get_all(
				"GL Entry",
				filters={"voucher_no": voucher, "is_cancelled": 0},
				fields=["account", "party", "debit", "credit"],
			):
				key = (gl.account, gl.party or "")
				net[key] = flt(net.get(key, 0) + gl.debit - gl.credit, 2)
		self.assertEqual({key: value for key, value in net.items() if value}, {})

	def test_a_returned_request_reverses_only_its_row(self):
		entry = frappe._dict(
			doctype="Journal Entry",
			accounts=[
				frappe._dict(
					account="Creditors - X",
					party="S1",
					reference_type="Purchase Invoice",
					reference_name="PI-A",
					debit_in_account_currency=300,
				),
				frappe._dict(
					account="Creditors - X",
					party="S1",
					reference_type="Purchase Invoice",
					reference_name="PI-B",
					debit_in_account_currency=200,
				),
			],
		)
		order_row = frappe._dict(
			supplier="S1", reference_doctype="Purchase Invoice", reference_name="PI-B", amount=200
		)
		rows, bank_amount = returns.reversal_rows(
			{"entry": entry, "order_row": order_row}, frappe._dict(party="S1"), "Bank - X"
		)
		self.assertEqual(
			(bank_amount, [(r["reference_name"], r["credit"]) for r in rows]), (200, [("PI-B", 200.0)])
		)


class TestLockboxReview(IntegrationTestCase):
	def test_a_lockbox_file_and_a_posted_check_are_taken_once(self):
		"""Review P06-1 major 5."""
		set_area("enable_ach", True)
		bank, _ledger = fx.company_bank_account("_T Lockbox Twice")
		buyer = customer("_Test Lockbox Twice Customer")
		invoice = sales_invoice(buyer, 60)
		content = f"Payer,Check Number,Amount,Remittance\nTwice,2001,60.00,{invoice}\n"
		first = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach("twice.csv", content),
			}
		).insert()
		first.match_lines()
		first.reload()
		first.post_matched()
		second = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach("twice-copy.csv", content),
			}
		).insert()
		self.assertRaisesRegex(frappe.ValidationError, "already", second.match_lines)
		other = sales_invoice(buyer, 60)
		third = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-06",
				"file": attach(
					"third.csv", f"Payer,Check Number,Amount,Remittance\nTwice,2001,60.00,{other}\n"
				),
			}
		).insert()
		third.match_lines()
		third.reload()
		self.assertEqual(third.lines[0].status, "Review")
		self.assertIn("was posted", third.lines[0].note)


class TestACHReturnsRoundTwo(TestACHReturnsReview):
	"""Review P06-2: an entry twice in one file, a prenote return of a party with a lowercase name,
	a delete or a status reset of a processed file, short records, the release of a prenoted account."""

	PREFIX = "RET3"

	def test_an_entry_twice_in_one_file_is_reversed_once(self):
		invoice, _account, lines, trace, _name = self.send("D", 210, "2026-03-12")
		one = self.return_of(lines, trace, "R03").splitlines()
		twice = "\n".join(one[:4] + one[2:4] + one[4:]) + "\n"
		doc = self.process(twice)
		self.assertEqual([row.status for row in doc.entries], ["Done", "Review"])
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount"), 210)

		# The processed file stays and stays processed; a new import of the entry does not reverse again
		self.assertRaisesRegex(frappe.ValidationError, "cannot be deleted", doc.delete)
		doc.status = "Draft"
		self.assertRaisesRegex(frappe.ValidationError, "changes only when it is processed", doc.save)
		frappe.db.set_value("ACH Return Entry", {"parent": doc.name}, "status", "Review")
		again = self.process(self.return_of(lines, trace, "R02"))
		self.assertEqual(again.entries[0].status, "Review")
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount"), 210)

	def test_a_prenote_return_of_a_lowercase_party_stops_the_account(self):
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file, get_bank_file_content

		from usa_compliance.us_banking import ach

		party = fx.supplier(f"_Test ach prenote {self.PREFIX.lower()} éte")
		number = str(int(frappe.generate_hash(length=8), 16))[:9]
		account = fx.party_bank_account("Supplier", party, f"ACH-{self.PREFIX}-PN", "111111118", number)
		with freeze_time("2026-03-13 10:00:00"):
			name = ach.make_prenote_file(self.company_bank, [account])
		download_bank_file(name)
		self.assertEqual(frappe.db.get_value("Bank Account", account, "us_ach_state"), "Prenote sent")
		lines = get_bank_file_content(frappe.get_doc("Bank File", name))[1].decode().splitlines()
		trace = next(
			iter(frappe.parse_json(frappe.db.get_value("Bank File", name, "us_ach_marks"))["traces"])
		)
		# The bank drops the spaces at the end of each record
		content = "\n".join(line.rstrip() for line in self.return_of(lines, trace, "R03").splitlines()) + "\n"
		doc = self.process(content)
		self.assertEqual(doc.entries[0].status, "Done", doc.entries[0].action)
		self.assertEqual(frappe.db.get_value("Bank Account", account, "us_ach_state"), "Returned")
		# The release gives the state back: the prenote still waits its days
		returns.release_returned_account(account, "The party gave the right account.")
		self.assertEqual(frappe.db.get_value("Bank Account", account, "us_ach_state"), "Prenote sent")


class TestBAI2Codes(IntegrationTestCase):
	@source("SRC-BNK-06")
	def test_non_monetary_and_customized_codes_are_known(self):
		codes = statements.bai2_type_codes()
		self.assertEqual(codes["890"]["transaction"], "NA")
		self.assertEqual(
			(codes["905"]["transaction"], codes["930"]["transaction"], codes["990"]["transaction"]),
			("NA", "CR", "DB"),
		)


class TestLockboxRoundTwo(IntegrationTestCase):
	def test_a_posted_import_stays_and_a_booked_check_is_not_posted_again(self):
		set_area("enable_ach", True)
		bank, _ledger = fx.company_bank_account("_T Lockbox Round Two")
		buyer = customer("_Test Lockbox Round Two Customer")
		number = frappe.generate_hash(length=6)
		invoice = sales_invoice(buyer, 45)
		doc = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach(
					"r2.csv", f"Payer,Check Number,Amount,Remittance\nR2,{number},45.00,{invoice}\n"
				),
			}
		).insert()
		doc.match_lines()
		doc.reload()
		doc.post_matched()
		doc.reload()
		self.assertRaisesRegex(frappe.ValidationError, "cannot be deleted", doc.delete)
		other = sales_invoice(buyer, 45)
		again = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-06",
				"file": attach(
					"r2b.csv", f"Payer,Check Number,Amount,Remittance\nR2,{number},45.00,{other}\n"
				),
			}
		).insert()
		again.match_lines()
		again.reload()
		self.assertEqual(again.lines[0].status, "Review")


class TestACHStateRoundThree(IntegrationTestCase):
	def test_the_ach_state_is_never_set_by_hand(self):
		"""Review P06-3 major 2: a save of the form or of the API cannot clear a returned stop."""
		set_area("enable_ach", True)
		suffix = frappe.generate_hash(length=5)
		account = fx.party_bank_account(
			"Supplier", fx.supplier(f"_Test ACH State {suffix}"), f"ACH-ST-{suffix}", "111111118", "7666"
		)
		frappe.db.set_value(
			"Bank Account", account, {"us_ach_state": "Returned", "us_ach_return_code": "R01"}
		)
		doc = frappe.get_doc("Bank Account", account)
		doc.us_ach_state = "Active"
		doc.save()
		self.assertEqual(frappe.db.get_value("Bank Account", account, "us_ach_state"), "Returned")


class TestRoundFour(TestACHReturnsReview):
	PREFIX = "RET4"

	def test_a_return_dated_before_its_payment_waits_for_review(self):
		"""Review P06-4 minor 5."""
		invoice, _account, lines, trace, _name = self.send("E", 55, "2026-03-14")
		doc = frappe.get_doc(
			{
				"doctype": "ACH Return",
				"bank_account": self.company_bank,
				"received_on": "2026-01-02",
				"file": attach("early.ach", self.return_of(lines, trace, "R03")),
			}
		).insert()
		doc.process_file()
		doc.reload()
		self.assertEqual(doc.entries[0].status, "Review")
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount"), 0)

	def test_a_read_lockbox_file_keeps_its_bank_account(self):
		"""Review P06-4 minor 6."""
		bank, _ledger = fx.company_bank_account(f"_T Lockbox {self.PREFIX}")
		other, _other_ledger = fx.company_bank_account(f"_T Lockbox Other {self.PREFIX}")
		buyer = customer("_Test Lockbox Round Four Customer")
		invoice = sales_invoice(buyer, 20)
		doc = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach(
					"r4.csv",
					f"Payer,Check Number,Amount,Remittance\nR4,{frappe.generate_hash(length=6)},20.00,{invoice}\n",
				),
			}
		).insert()
		doc.match_lines()
		doc.reload()
		doc.bank_account = other
		self.assertRaisesRegex(frappe.ValidationError, "keeps its file and its bank account", doc.save)


class TestRoundFive(TestACHReturnsReview):
	PREFIX = "RET5"

	def test_a_processed_return_is_not_processed_again_from_a_client_copy(self):
		"""Review P06-5 M2."""
		invoice, _account, lines, trace, _name = self.send("F", 65, "2026-03-16")
		doc = self.process(self.return_of(lines, trace, "R03"))
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount"), 65)
		copy = frappe.get_doc("ACH Return", doc.name)
		copy.status = "Draft"
		self.assertRaisesRegex(frappe.ValidationError, "processed already", copy.process_file)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount"), 65)

	def test_lockbox_lines_are_not_removed_or_changed_by_hand(self):
		"""Review P06-5 M1."""
		bank, _ledger = fx.company_bank_account(f"_T Lockbox {self.PREFIX}")
		buyer = customer("_Test Lockbox Round Five Customer")
		invoice = sales_invoice(buyer, 30)
		doc = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach("r5.csv", f"Payer,Check Number,Amount,Remittance\nR5,,30.00,{invoice}\n"),
			}
		).insert()
		doc.match_lines()
		doc.post_matched()
		doc.reload()
		self.assertEqual(doc.lines[0].status, "Posted")
		doc.lines[0].amount = 300
		doc.save()
		self.assertEqual(frappe.db.get_value("Lockbox Import Line", doc.lines[0].name, "amount"), 30)
		doc.reload()
		doc.set("lines", [])
		self.assertRaisesRegex(frappe.ValidationError, "not added or removed", doc.save)


class TestLockboxRoundSix(IntegrationTestCase):
	"""Review P06-6: two imports of one check, lines given at insert, two lines for one invoice,
	a customer change."""

	def lockbox(self, bank, content, name):
		return frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach(name, content),
			}
		).insert()

	def test_two_imports_of_one_check_post_it_once(self):
		set_area("enable_ach", True)
		suffix = frappe.generate_hash(length=5)
		bank, _ledger = fx.company_bank_account(f"_T Lockbox R6 {suffix}")
		buyer = customer(f"_Test Lockbox R6 {suffix}")
		invoice = sales_invoice(buyer, 80)
		number = frappe.generate_hash(length=6)
		line = f"R6,{number},80.00,{invoice}"
		first = self.lockbox(bank, f"Payer,Check Number,Amount,Remittance\n{line}\n", "r6a.csv")
		second = self.lockbox(bank, f"Payer,Check Number,Amount,Remittance\n{line} \n", "r6b.csv")
		first.match_lines()
		second.match_lines()
		self.assertEqual(first.post_matched(), {"posted": 1})
		self.assertEqual(second.post_matched(), {"posted": 0})
		second.reload()
		self.assertEqual(second.lines[0].status, "Review")

	def test_lines_given_at_insert_are_never_kept(self):
		set_area("enable_ach", True)
		bank, _ledger = fx.company_bank_account("_T Lockbox R6 Insert")
		doc = frappe.get_doc(
			{
				"doctype": "Lockbox Import",
				"bank_account": bank,
				"deposit_date": "2026-03-05",
				"file": attach("r6c.csv", "Payer,Check Number,Amount,Remittance\n"),
				"lines": [
					{
						"payer": "X",
						"amount": 5000,
						"status": "Matched",
						"customer": customer("_Test Lockbox R6 Insert"),
					}
				],
			}
		).insert()
		self.assertEqual(doc.lines, [])

	def test_two_lines_for_one_invoice_and_a_changed_customer_go_to_review(self):
		set_area("enable_ach", True)
		suffix = frappe.generate_hash(length=5)
		bank, _ledger = fx.company_bank_account(f"_T Lockbox R6b {suffix}")
		buyer = customer(f"_Test Lockbox R6b {suffix}")
		other = customer(f"_Test Lockbox R6c {suffix}")
		invoice = sales_invoice(buyer, 40)
		content = f"Payer,Check Number,Amount,Remittance\nA,{suffix}1,40.00,{invoice}\nB,{suffix}2,40.00,{invoice}\n"
		doc = self.lockbox(bank, content, "r6d.csv")
		doc.match_lines()
		doc.reload()
		self.assertEqual([row.status for row in doc.lines], ["Matched", "Review"])
		doc.lines[0].customer = other
		doc.save()
		self.assertEqual(doc.lines[0].status, "Review")
