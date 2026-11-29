"""P05 (ACH-01 to ACH-07, SEC-01 to SEC-04): NACHA files of payment runs on core C5, C6 and C7.

Core tests cover the bank file, the bank detail change and the payment approval in general. These
tests cover the US rules with a US company, and the scenarios US-ACH-01 to US-ACH-04.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.classes.context_managers import freeze_time

from usa_compliance.tests import ach_fixtures as fx
from usa_compliance.tests.payee_fixtures import payee_company
from usa_compliance.tests.utils import (
	clear_tax_year_values,
	make_company,
	set_area,
	set_tax_year_value,
	source,
)
from usa_compliance.us_banking import ach, controls, nacha

APPROVER = "ach.approver@example.com"
PREPARER = "ach.preparer@example.com"


def bank_file_text(name: str) -> str:
	from erpnext.accounts.doctype.bank_file.bank_file import get_bank_file_content

	return get_bank_file_content(frappe.get_doc("Bank File", name))[1].decode("ascii")


def make_file(order) -> str:
	from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

	return bank_file_text(make_bank_file(order.name))


class TestRoutingNumber(IntegrationTestCase):
	@source("SRC-BNK-09")
	def test_the_check_digit_refuses_a_wrong_number(self):
		"""US-ACH-02 (ACH-01): 3(d1+d4+d7) + 7(d2+d5+d8) + (d3+d6+d9) is a multiple of 10."""
		for good in ("123456780", "111111118", "444444442"):
			self.assertTrue(ach.is_valid_routing_number(good), good)
		for bad in ("123456789", "12345678", "1234567890", "12345678A", ""):
			self.assertFalse(ach.is_valid_routing_number(bad), bad)
		self.assertRaisesRegex(
			frappe.ValidationError, "check digit", ach.validate_routing_number, "123456789"
		)

	def test_a_bank_account_with_a_wrong_routing_number_is_refused(self):
		set_area("enable_ach", True)
		party = fx.supplier("_Test ACH Wrong Routing")
		doc = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "ACH-WRONG",
				"bank": fx.bank(),
				"party_type": "Supplier",
				"party": party,
				"us_routing_number": "123456789",
				"bank_account_no": "1",
				"us_account_type": "Checking",
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "check digit", doc.insert)
		company_bank, _ledger = fx.company_bank_account("_T ACH Routing Co")
		company = frappe.get_doc("Bank Account", company_bank)
		company.us_routing_number = "123456789"
		self.assertRaisesRegex(frappe.ValidationError, "check digit", company.save)

	def test_the_routing_number_of_a_party_is_its_branch_code(self):
		"""DEC-069: the US field of a party account goes to Branch Code, which core C6 controls."""
		set_area("enable_ach", True)
		party = fx.supplier("_Test ACH Mirror")
		name = fx.party_bank_account("Supplier", party, "ACH-MIRROR", "111111118", "42")
		self.assertEqual(frappe.db.get_value("Bank Account", name, "branch_code"), "111111118")
		doc = frappe.get_doc("Bank Account", name)
		doc.us_routing_number = "222222226"
		doc.save()
		self.assertEqual(
			frappe.db.get_value("Bank Account", name, ["branch_code", "us_routing_number"]),
			("222222226", "222222226"),
		)


class TestNachaFile(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		cls.company_bank, cls.ledger = fx.company_bank_account()
		cls.accounts, cls.payments = {}, []
		for key, routing, account_no, kind, amount in (
			("A", "111111118", "1111222233", "Checking", 1250.50),
			("B", "222222226", "2222333344", "Savings", 300),
			("C", "333333334", "3333444455", "Checking", 75.25),
		):
			party = fx.supplier(f"_Test ACH Supplier {key}")
			cls.accounts[key] = fx.party_bank_account(
				"Supplier", party, f"ACH-{key}", routing, account_no, kind
			)
			invoice = fx.bill(party, amount, f"B-{ord(key) - 64}01")
			cls.payments.append(
				fx.ach_payment(
					f"_T-ACH-PE-{ord(key) - 64}", invoice, cls.company_bank, cls.ledger, cls.accounts[key]
				)
			)

	@source("SRC-BNK-01")
	def test_three_payments_equal_the_golden_file(self):
		"""US-ACH-01: 94 characters a line, a multiple of 10 lines, entry hash and totals, golden."""
		order = fx.payment_order(self.company_bank, self.payments)
		with freeze_time("2026-03-02 10:00:00"):
			text = make_file(order)
		lines = text.splitlines()
		self.assertTrue(all(len(line) == 94 for line in lines))
		self.assertEqual(len(lines) % 10, 0)
		self.assertEqual(lines[-1][21:31], "0066666666")
		self.assertEqual(text, fx.golden("nacha_3_payments.txt"))
		# A second file of the order is refused by core C5
		from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

		self.assertRaises(frappe.ValidationError, make_bank_file, order.name)

	@source("SRC-BNK-01")
	def test_prenotes_equal_the_golden_file_and_mark_the_accounts(self):
		"""ACH-05: zero entries with codes 23 and 33, padded with lines of 9s; the state Prenote sent."""
		emp = fx.employee()
		emp_account = fx.party_bank_account("Employee", emp, "ACH-EMP", "444444442", "5555666677", "Savings")
		with freeze_time("2026-03-04 10:00:00"):
			name = ach.make_prenote_file(self.company_bank, [self.accounts["A"], emp_account])
		self.assertEqual(bank_file_text(name), fx.golden("nacha_prenote.txt"))
		# The state changes when the file leaves, on its download
		self.assertNotEqual(frappe.db.get_value("Bank Account", emp_account, "us_ach_state"), "Prenote sent")
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file

		download_bank_file(name)
		self.assertEqual(
			frappe.db.get_value("Bank Account", emp_account, ["us_ach_state", "us_prenote_date"]),
			("Prenote sent", frappe.utils.getdate("2026-03-04")),
		)

	@source("SRC-BNK-01")
	def test_a_live_entry_too_soon_after_a_prenote_is_flagged_not_blocked(self):
		"""ACH-05: three business days after the prenote; then the account is Active."""
		name = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Prenoted"), "ACH-PRE", "333333334", "61"
		)
		frappe.db.set_value(
			"Bank Account", name, {"us_ach_state": "Prenote sent", "us_prenote_date": "2026-03-05"}
		)
		account = frappe.get_doc("Bank Account", name)
		# Thursday 5 March + 3 business days = Tuesday 10 March
		self.assertEqual(str(ach.prenote_ready_on("2026-03-05")), "2026-03-10")
		self.assertTrue(ach.prenote_flag(account, "2026-03-09"))
		self.assertIsNone(ach.prenote_flag(account, "2026-03-10"))
		ach.mark_live_entry(name, "2026-03-10")
		self.assertEqual(frappe.db.get_value("Bank Account", name, "us_ach_state"), "Active")

	def test_a_live_entry_makes_the_account_active_only_when_the_file_is_downloaded(self):
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file
		from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

		account = self.accounts["C"]
		frappe.db.set_value(
			"Bank Account", account, {"us_ach_state": "Prenote sent", "us_prenote_date": "2026-01-05"}
		)
		invoice = fx.bill("_Test ACH Supplier C", 15, "B-1101")
		payment = fx.ach_payment("_T-ACH-PE-11", invoice, self.company_bank, self.ledger, account)
		order = fx.payment_order(self.company_bank, [payment])
		with freeze_time("2026-03-16 10:00:00"):
			name = make_bank_file(order.name)
		self.assertEqual(frappe.db.get_value("Bank Account", account, "us_ach_state"), "Prenote sent")
		download_bank_file(name)
		self.assertEqual(frappe.db.get_value("Bank Account", account, "us_ach_state"), "Active")

	def test_a_new_account_number_needs_a_new_prenote(self):
		name = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Renumbered"), "ACH-REN", "222222226", "62"
		)
		frappe.db.set_value("Bank Account", name, "us_ach_state", "Active")
		doc = frappe.get_doc("Bank Account", name)
		doc.bank_account_no = "63"
		doc.save()
		self.assertEqual(frappe.db.get_value("Bank Account", name, "us_ach_state"), "None")

	@source("SRC-BNK-01")
	def test_a_balanced_file_carries_the_offset_entry(self):
		"""ACH-04: the offset debit of the company account; service class 200; debits equal credits."""
		bank, ledger = fx.company_bank_account("_T ACH Balanced", us_ach_balanced=1)
		invoice = fx.bill("_Test ACH Supplier A", 40, "B-401")
		payment = fx.ach_payment("_T-ACH-PE-4", invoice, bank, ledger, self.accounts["A"])
		with freeze_time("2026-03-09 09:00:00"):
			lines = make_file(fx.payment_order(bank, [payment])).splitlines()
		self.assertEqual(lines[1][1:4], "200")
		entries = [line for line in lines if line.startswith("6")]
		self.assertEqual([e[1:3] for e in entries], ["22", "27"])
		self.assertEqual(entries[1][12:29].strip(), fx.COMPANY_ACCOUNT_NO)
		control = next(line for line in lines if line.startswith("8"))
		self.assertEqual(control[20:32], control[32:44])
		self.assertEqual(control[20:32], "000000004000")

	def test_wages_are_ppd_payroll_and_bills_are_ccd_plus(self):
		"""ACH-03."""
		self.assertEqual(nacha.default_entry_class("Employee", []), "PPD")
		self.assertEqual(nacha.description_of("Employee", "PPD", False, salary=True), "PAYROLL")
		# An expense claim or advance to an employee is no payroll
		self.assertEqual(nacha.description_of("Employee", "PPD", False), "PAYMENT")
		self.assertEqual(nacha.default_entry_class("Supplier", [("B-1", 10)]), "CCD+")
		self.assertEqual(nacha.default_entry_class("Supplier", []), "CCD")
		self.assertEqual(nacha.description_of("Customer", "WEB", True), "PURCHASE")
		text = nacha.remittance_text([(f"BILL-{i:04d}", 1) for i in range(20)])
		self.assertLessEqual(len(text), 80)
		self.assertTrue(text.endswith("MORE"))

	@source("SRC-BNK-01")
	def test_the_hash_and_addenda_lengths_come_from_the_layout(self):
		"""Round 6 minor 3: the code reads the field lengths of data/nacha_layout.json."""
		import copy

		self.assertEqual(nacha.field_length("batch_control", "entry_hash"), 10)
		self.assertEqual(nacha.addenda_text_length(), 80)
		tables = copy.deepcopy(nacha.layout())
		for row in tables["fields"]:
			if (row["record"], row["field"]) == ("addenda", "payment_related_information"):
				row["length"] = 40
		with patch.object(nacha, "layout", return_value=tables):
			text = nacha.remittance_text([(f"BILL-{i:04d}", 1) for i in range(20)])
			self.assertLessEqual(len(text), 40)
			self.assertTrue(text.endswith("MORE"))
			self.assertEqual(nacha.addenda_text_length(), 40)

	def test_same_day_ach_checks_the_limit_and_the_cut_off(self):
		"""ACH-06: US Tax Year Value same_day_ach_limit and the cut-off time of the bank account."""
		clear_tax_year_values("same_day_ach_limit")
		set_tax_year_value("same_day_ach_limit", 1000, effective_from="2026-01-01")
		bank = frappe.get_doc("Bank Account", self.company_bank)
		file = nacha.NachaFile(payee_company(), bank, "2026-03-02 10:00:00")
		self.assertEqual(str(nacha.effective_date("2026-03-02", True, 100000, file)), "2026-03-02")
		self.assertRaisesRegex(
			frappe.ValidationError, "at most", nacha.effective_date, "2026-03-02", True, 100001, file
		)
		late = nacha.NachaFile(payee_company(), bank, "2026-03-02 15:00:00")
		self.assertRaisesRegex(
			frappe.ValidationError, "cut-off", nacha.effective_date, "2026-03-02", True, 100, late
		)
		# A normal entry posted in the past settles on the next business day
		self.assertEqual(str(nacha.effective_date("2026-02-27", False, 100, file)), "2026-03-03")

	@source("SRC-BNK-01", "SRC-BNK-14", "SRC-BNK-15")
	def test_ctx_carries_the_820_in_80_character_addenda(self):
		"""ACH-06, DEC-211: CTX entry with the number of addenda (55-58) and the receiver name (59-74),
		each addenda 80 characters, the STP 820 segments N1*PR with the payer EIN and RMR*IV."""
		from frappe.utils.password import set_encrypted_password

		set_encrypted_password("Company", payee_company(), "04-5550009", "us_ein")
		invoice = fx.bill("_Test ACH Supplier B", 64.10, "B-501")
		payment = fx.ach_payment(
			"_T-ACH-PE-5",
			invoice,
			self.company_bank,
			self.ledger,
			self.accounts["B"],
			us_ach_entry_class="CTX",
		)
		with freeze_time("2026-03-10 09:00:00"):
			lines = make_file(fx.payment_order(self.company_bank, [payment])).splitlines()
		self.assertEqual(lines[1][50:53], "CTX")
		entry = next(line for line in lines if line.startswith("6"))
		addenda = [line for line in lines if line.startswith("7")]
		self.assertEqual(int(entry[54:58]), len(addenda))
		self.assertEqual(entry[58:74].rstrip(), "_TEST ACH SUPPLI")
		self.assertEqual(entry[74:76], "  ")
		self.assertGreater(len(addenda), 1)
		message = "".join(a[3:83] for a in addenda).rstrip()
		self.assertTrue(message.startswith("ISA*") and "ST*820*0001" in message, message)
		self.assertIn(f"N1*PR*{nacha.ascii_text(payee_company())}*24*045550009\\", message)
		self.assertIn("RMR*IV*B-501**64.10\\", message)
		self.assertEqual([int(a[83:87]) for a in addenda], list(range(1, len(addenda) + 1)))

		# The STP 820 needs the payer's tax ID (N104 mandatory): no EIN stops the file
		other = fx.ach_payment(
			"_T-ACH-PE-14",
			fx.bill("_Test ACH Supplier B", 12.00, "B-502"),
			self.company_bank,
			self.ledger,
			self.accounts["B"],
			us_ach_entry_class="CTX",
		)
		with patch("usa_compliance.us_information_returns.filing.company_ein", return_value=""):
			with freeze_time("2026-03-10 09:30:00"):
				self.assertRaisesRegex(
					frappe.ValidationError, "EIN", make_file, fx.payment_order(self.company_bank, [other])
				)

	def test_the_file_pays_only_an_enabled_account_of_the_party(self):
		"""The generator checks again what core checks: the account is the party's and enabled, and
		no bank detail change holds it."""
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import (
			PaymentOnHoldError,
			request_bank_detail_change,
		)

		order = fx.payment_order(self.company_bank, [self.payments[0]], submit=False)
		bank = frappe.get_doc("Bank Account", self.company_bank)
		account = self.accounts["A"]

		frappe.db.set_value("Bank Account", account, "disabled", 1)
		try:
			self.assertRaisesRegex(frappe.ValidationError, "disabled", nacha.make_nacha_file, order, bank)
		finally:
			frappe.db.set_value("Bank Account", account, "disabled", 0)

		order.references[0].bank_account = self.accounts["B"]
		self.assertRaisesRegex(frappe.ValidationError, "belongs to", nacha.make_nacha_file, order, bank)
		order.references[0].bank_account = self.company_bank
		self.assertRaisesRegex(frappe.ValidationError, "company account", nacha.make_nacha_file, order, bank)

		order.references[0].bank_account = account
		change = request_bank_detail_change(account, {"bank_account_no": "1111222299"})
		try:
			self.assertRaises(PaymentOnHoldError, nacha.make_nacha_file, order, bank)
		finally:
			frappe.delete_doc("Bank Detail Change", change.name, force=True)

	def test_the_file_pays_no_cheque_payment_and_only_dollars(self):
		order = fx.payment_order(self.company_bank, [self.payments[0]], submit=False)
		bank = frappe.get_doc("Bank Account", self.company_bank)
		payment = self.payments[0].name
		frappe.db.set_value("Payment Entry", payment, "print_later", 1)
		try:
			self.assertRaisesRegex(
				frappe.ValidationError, "paid by cheque", nacha.make_nacha_file, order, bank
			)
		finally:
			frappe.db.set_value("Payment Entry", payment, "print_later", 0)
		currency = frappe.db.get_value("Payment Entry", payment, "paid_from_account_currency")
		frappe.db.set_value("Payment Entry", payment, "paid_from_account_currency", "EUR")
		try:
			self.assertRaisesRegex(frappe.ValidationError, "US dollars", nacha.make_nacha_file, order, bank)
		finally:
			frappe.db.set_value("Payment Entry", payment, "paid_from_account_currency", currency)

	def test_a_prenote_goes_only_to_an_enabled_account_without_a_pending_change(self):
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import (
			PaymentOnHoldError,
			request_bank_detail_change,
		)

		name = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Prenote Held"), "ACH-PH", "111111118", "71"
		)
		bank = frappe.get_doc("Bank Account", self.company_bank)
		frappe.db.set_value("Bank Account", name, "disabled", 1)
		self.assertRaisesRegex(frappe.ValidationError, "disabled", nacha.build_prenote_file, bank, [name])
		frappe.db.set_value("Bank Account", name, "disabled", 0)
		request_bank_detail_change(name, {"bank_account_no": "72"})
		self.assertRaises(PaymentOnHoldError, nacha.build_prenote_file, bank, [name])

	def test_a_prenote_file_is_checked_again_at_download_and_its_marks_are_fixed(self):
		"""Round 6 minors 1 and 2: the ACH marks never change (core hook bank_file_fixed_fields), and
		the download checks each prenote account again (core hook bank_file_download_checks)."""
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import (
			PaymentOnHoldError,
			request_bank_detail_change,
		)
		from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file

		name = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Prenote Later"), "ACH-PL", "111111118", "81"
		)
		bank_file = ach.make_prenote_file(self.company_bank, [name])
		doc = frappe.get_doc("Bank File", bank_file)
		doc.us_ach_marks = frappe.as_json({"prenote": [self.accounts["A"]], "prenote_date": "2026-03-04"})
		self.assertRaisesRegex(frappe.ValidationError, "Only the status", doc.save)

		frappe.db.set_value("Bank Account", name, "disabled", 1)
		self.assertRaisesRegex(frappe.ValidationError, "disabled", download_bank_file, bank_file)
		frappe.db.set_value("Bank Account", name, "disabled", 0)
		change = request_bank_detail_change(name, {"bank_account_no": "82"})
		self.assertRaises(PaymentOnHoldError, download_bank_file, bank_file)
		frappe.delete_doc("Bank Detail Change", change.name, force=True, ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Bank File", bank_file, "status"), "Created")
		download_bank_file(bank_file)
		self.assertEqual(frappe.db.get_value("Bank Account", name, "us_ach_state"), "Prenote sent")

	def test_a_prenote_file_never_marks_an_account_changed_after_the_file(self):
		"""Round 7 minor 1: core refuses the download when a prenote account changed after the file
		was made (the Bank File holds a hash of its bank details), so no mark reaches that account."""
		from erpnext.accounts.doctype.bank_file.bank_file import BankDetailsChangedError, download_bank_file

		name = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Prenote Changed"), "ACH-PC", "111111118", "85"
		)
		bank_file = ach.make_prenote_file(self.company_bank, [name])
		doc = frappe.get_doc("Bank Account", name)
		doc.bank_account_no = "86"
		doc.save()
		self.assertRaises(BankDetailsChangedError, download_bank_file, bank_file)
		self.assertEqual(frappe.db.get_value("Bank Account", name, "us_ach_state"), "None")
		self.assertEqual(frappe.db.get_value("Bank File", bank_file, "status"), "Created")

	def test_an_employee_is_paid_only_to_a_controlled_bank_account(self):
		"""Round 7 minor 2 (DEC-136): the Bank Account record, which core C6 controls, is the only
		source of the account number in a file; the free fields Bank A/C No. and IBAN of the
		Employee are never read."""
		emp = fx.employee("_T-ACH-EMP-2", "_Test ACH Second Employee")
		frappe.db.set_value("Employee", emp, {"bank_ac_no": "99990000", "iban": "GB00TEST"})
		account = fx.party_bank_account("Employee", emp, "ACH-EMP2", "444444442", "7777888899")
		name = ach.make_prenote_file(self.company_bank, [account])
		text = bank_file_text(name)
		self.assertIn("7777888899", text)
		self.assertNotIn("99990000", text)

	def test_the_party_routing_number_is_only_the_branch_code(self):
		"""DEC-069: core C6 controls Branch Code, not the US field of a party account."""
		account = frappe.get_doc("Bank Account", self.accounts["A"])
		account.us_routing_number = "222222226"
		self.assertEqual(ach.party_routing_number(account), "111111118")

	def test_an_account_number_too_long_stops_the_file(self):
		spec = next(f for f in nacha.fields_of("entry") if f["field"] == "dfi_account_number")
		self.assertEqual(nacha.fit("1" * spec["length"], spec), "1" * spec["length"])
		self.assertRaisesRegex(frappe.ValidationError, "Check the bank account", nacha.fit, "1" * 18, spec)
		# A name is cut to fit
		name = next(f for f in nacha.fields_of("entry") if f["field"] == "receiving_individual_company_name")
		self.assertEqual(len(nacha.fit("N" * 40, name)), name["length"])

	def test_a_file_id_modifier_is_never_used_twice_on_a_day(self):
		"""The counter on the bank account goes on even when a file of the day is deleted."""
		bank = frappe.get_doc("Bank Account", self.company_bank)
		first = nacha.NachaFile(payee_company(), bank, "2026-03-12 10:00:00").file_id_modifier()
		second = nacha.NachaFile(payee_company(), bank, "2026-03-12 11:00:00").file_id_modifier()
		next_day = nacha.NachaFile(payee_company(), bank, "2026-03-13 10:00:00").file_id_modifier()
		self.assertEqual((first, second, next_day), ("A", "B", "A"))

	def test_the_page_hides_the_bank_file_from_an_accounts_user(self):
		from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

		invoice = fx.bill("_Test ACH Supplier C", 12, "B-1001")
		payment = fx.ach_payment("_T-ACH-PE-10", invoice, self.company_bank, self.ledger, self.accounts["C"])
		order = fx.payment_order(self.company_bank, [payment])
		with freeze_time("2026-03-13 10:00:00"):
			make_bank_file(order.name)
		user = fx.make_user("ach.page.user@example.com", ["Accounts User"])
		frappe.set_user(user)
		try:
			data = controls.get_payment_runs(payee_company(), state="File made")
		finally:
			frappe.set_user("Administrator")
		row = next(r for r in data["rows"] if r["name"] == order.name)
		self.assertEqual((row["state"], row["bank_file"], row["bank_file_status"]), ("File made", None, None))

	def test_one_file_at_a_time_for_the_bank_account(self):
		"""The row of the company bank account is locked before the File ID Modifier is counted."""
		bank = frappe.get_doc("Bank Account", self.company_bank)
		with patch.object(nacha, "lock_bank_account") as lock:
			nacha.NachaFile(payee_company(), bank, "2026-03-02 10:00:00")
		lock.assert_called_once_with(self.company_bank)

	def test_a_backup_withheld_payment_sends_the_net_amount(self):
		"""P03 backup withholding deducts 24% on the payment: the bank pays the net, so the entry
		sends the net and a row with the gross amount is refused."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import make_payment_order

		from usa_compliance.tests.payee_fixtures import make_supplier
		from usa_compliance.us_payee_tax import withholding

		was_on = frappe.db.get_single_value("USA Compliance Settings", "enable_payee_tax")
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		try:
			party = make_supplier("_Test ACH Backup Withheld")
			account = fx.party_bank_account("Supplier", party, "ACH-BWH", "111111118", "7777")
			payment = fx.ach_payment(
				"_T-ACH-PE-9", fx.bill(party, 100, "B-901"), self.company_bank, self.ledger, account
			)
		finally:
			set_area("enable_payee_tax", bool(was_on))
		self.assertEqual((payment.paid_amount, payment.paid_amount_after_tax), (100, 76))

		order = make_payment_order(payment.name)
		order.update({"company_bank_account": self.company_bank, "posting_date": "2026-03-02"})
		self.assertEqual(order.references[0].amount, 76)
		order.insert()
		order.submit()
		# Another day than the golden file, which needs the first File ID Modifier of its day
		with freeze_time("2026-03-11 10:00:00"):
			entry = next(line for line in make_file(order).splitlines() if line.startswith("6"))
		self.assertEqual(entry[29:39], "0000007600")

		order.references[0].amount = 100
		bank = frappe.get_doc("Bank Account", self.company_bank)
		self.assertRaisesRegex(
			frappe.ValidationError, "after its deducted taxes", nacha.make_nacha_file, order, bank
		)

	def test_an_inward_payment_request_is_never_in_a_file(self):
		request = frappe._dict(name="PR-TEST", payment_request_type="Inward")
		with patch.object(nacha.frappe, "get_doc", return_value=request):
			self.assertRaisesRegex(
				frappe.ValidationError,
				"pays out only",
				nacha.order_entry,
				None,
				frappe._dict(payment_request="PR-TEST"),
				None,
			)

	def test_an_entry_never_settles_on_a_weekend_and_same_day_is_today_only(self):
		bank = frappe.get_doc("Bank Account", self.company_bank)
		file = nacha.NachaFile(payee_company(), bank, "2026-03-02 10:00:00")
		# Saturday 7 March settles on Monday 9 March
		self.assertEqual(str(nacha.effective_date("2026-03-07", False, 100, file)), "2026-03-09")
		# Same Day ACH with a later posting date is a normal entry of that date
		self.assertEqual(str(nacha.effective_date("2026-03-04", True, 100, file)), "2026-03-04")

	def test_the_payment_runs_page_counts_every_state_and_pages_one_tab(self):
		fx.payment_order(self.company_bank, [self.payments[1]], submit=False)
		data = controls.get_payment_runs(payee_company(), state="Draft")
		self.assertEqual(
			data["counts"]["Draft"],
			frappe.db.count("Payment Order", {"company": payee_company(), "docstatus": 0}),
		)
		self.assertTrue(data["rows"])
		self.assertEqual({r["state"] for r in data["rows"]}, {"Draft"})
		self.assertEqual(data["matching"], data["counts"]["Draft"])

	def test_the_payment_runs_page_reaches_each_page_of_a_tab(self):
		"""Round 7 minor 5: the page sends the first row it wants (`start`), and the server sends the
		next page of the tab from it."""
		import os

		fx.payment_order(self.company_bank, [self.payments[0]], submit=False)
		fx.payment_order(self.company_bank, [self.payments[2]], submit=False)
		with patch.object(controls, "PAGE_LENGTH", 1):
			first = controls.get_payment_runs(payee_company(), state="Draft", start=0)
			second = controls.get_payment_runs(payee_company(), state="Draft", start=1)
		self.assertGreaterEqual(first["matching"], 2)
		self.assertEqual((len(first["rows"]), len(second["rows"]), first["page_length"]), (1, 1, 1))
		self.assertNotEqual(first["rows"][0]["name"], second["rows"][0]["name"])

		page = os.path.join(os.path.dirname(controls.__file__), "page", "payment_runs", "payment_runs.vue")
		with open(page) as f:
			source = f.read()
		self.assertIn("start: start.value", source)
		self.assertIn("data-pages", source)

	def test_the_payment_runs_page_offers_a_new_file_after_a_bank_change(self):
		"""Round 8 minor 1: a run whose file never left and holds old bank details can get a new file."""
		from erpnext.accounts.doctype.payment_order.payment_order import make_bank_file

		party = fx.supplier("_Test ACH Stale File")
		account = fx.party_bank_account("Supplier", party, "ACH-SF", "111111118", "95")
		invoice = fx.bill(party, 40, "B-1901")
		payment = fx.ach_payment("_T-ACH-PE-19", invoice, self.company_bank, self.ledger, account)
		order = fx.payment_order(self.company_bank, [payment])
		with freeze_time("2026-03-16 10:00:00"):
			make_bank_file(order.name)

		def row():
			data = controls.get_payment_runs(payee_company(), state="File made")
			return next(r for r in data["rows"] if r["name"] == order.name)

		self.assertFalse(row()["file_stale"])
		frappe.db.set_value("Bank Account", account, "bank_account_no", "96")
		self.assertTrue(row()["file_stale"])
		# Round 9 minor 1: a run that gets its file again shows its red flags and its approval
		with patch.object(controls, "red_flags", return_value=[{"kind": "test", "blocks": True}]):
			stale = row()
		self.assertEqual(stale["flags"], [{"kind": "test", "blocks": True}])
		self.assertIn("needs_approval", stale)
		with freeze_time("2026-03-16 10:00:00"):
			make_bank_file(order.name)
		self.assertFalse(row()["file_stale"])

	@source("SRC-BNK-05")
	def test_a_change_notice_becomes_a_pending_change(self):
		"""SEC-01: a notice C01 from the bank is a pending Bank Detail Change; payments wait."""
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import get_payment_hold

		party = fx.supplier("_Test ACH Noticed")
		name = fx.party_bank_account("Supplier", party, "ACH-NOC", "333333334", "64")
		self.assertRaisesRegex(
			frappe.ValidationError, "check digit", ach.record_change_notice, name, "C02", routing_number="1"
		)
		self.assertRaises(frappe.ValidationError, ach.record_change_notice, name, "C05")
		change = ach.record_change_notice(name, "C01", account_number="3333444466")
		self.assertEqual((change.status, change.source), ("Pending", "ACH change notice C01"))
		self.assertEqual(change.changes[0].fieldname, "bank_account_no")
		self.assertEqual(get_payment_hold("Supplier", party).name, change.name)

	def test_red_flags_of_a_payment_run(self):
		"""SEC-03: shared account, first payment, recent bank change; a pending change blocks."""
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import request_bank_detail_change

		party = fx.supplier("_Test ACH Shared")
		shared = fx.party_bank_account("Supplier", party, "ACH-SHARED", "111111118", "1111222233")
		invoice = fx.bill(party, 10, "B-601")
		payment = fx.ach_payment("_T-ACH-PE-6", invoice, self.company_bank, self.ledger, shared)
		order = fx.payment_order(self.company_bank, [payment], submit=False)
		kinds = {f["kind"] for f in controls.red_flags(order, "2026-03-02")}
		self.assertIn("shared_party", kinds)
		self.assertIn("first_payment", kinds)
		self.assertNotIn("hold", kinds)
		change = request_bank_detail_change(shared, {"bank_account_no": "77"})
		flags = controls.red_flags(order, "2026-03-02")
		self.assertTrue(any(f["kind"] == "hold" and f["blocks"] for f in flags))
		change.db_set(
			{"status": "Approved", "approved_on": "2026-02-20 10:00:00", "hold_until": "2026-02-20"}
		)
		self.assertIn("bank_change", {f["kind"] for f in controls.red_flags(order, "2026-03-02")})

	def test_the_payment_runs_page_lists_the_runs(self):
		"""SEC-02: the page shows the state, the approval hint and the flags."""
		order = fx.payment_order(self.company_bank, [self.payments[0]], submit=False)
		data = controls.get_payment_runs(payee_company())
		row = next(r for r in data["rows"] if r["name"] == order.name)
		self.assertEqual(row["state"], "Draft")
		self.assertIn("No approval rule", row["approval"]["text"])
		set_area("enable_ach", False)
		try:
			self.assertFalse(controls.get_payment_runs(payee_company())["applies"])
		finally:
			set_area("enable_ach", True)

	def test_the_review_report_counts_a_run_by_its_live_approval(self):
		from erpnext.accounts.doctype.payment_order.payment_order import approve_payment_order

		from usa_compliance.us_banking.report.payment_controls_review.payment_controls_review import execute

		company_bank, ledger = fx.company_bank_account("_T ACH Review Live Co")
		party = fx.supplier("_Test ACH Supplier H")
		account = fx.party_bank_account("Supplier", party, "ACH-H", "333333334", "4343")
		payment = fx.ach_payment("_T-ACH-PE-13", fx.bill(party, 35, "B-1301"), company_bank, ledger, account)
		rule = frappe.get_doc(
			{
				"doctype": "Payment Approval Rule",
				"company": payee_company(),
				"bank_account": company_bank,
				"approver_role": "Payment Approver",
				"approvals_required": "1",
			}
		).insert(ignore_permissions=True)
		order = fx.payment_order(company_bank, [payment], posting_date="2026-07-01")
		frappe.set_user(fx.make_user(APPROVER, ["Accounts Manager", "Payment Approver"]))
		try:
			approve_payment_order(order.name)
		finally:
			frappe.set_user("Administrator")
		frappe.db.set_value("Bank Account", account, "bank_account_no", "4344")

		_columns, rows = execute(
			{"company": payee_company(), "from_date": "2026-07-01", "to_date": "2026-07-01"}
		)
		finding = next(r for r in rows if r["control"] == "Payment runs submitted")["finding"]
		self.assertIn("0 approved", finding)
		self.assertIn("1 waiting", finding)
		# The other tests of the class read the review with no rule in force
		rule.db_set("disabled", 1)

	def test_the_review_report_lists_each_control(self):
		"""SEC-04."""
		from usa_compliance.us_banking.report.payment_controls_review.payment_controls_review import execute

		_columns, rows = execute(
			{"company": payee_company(), "from_date": "2026-01-01", "to_date": "2026-12-31"}
		)
		controls_listed = {r["control"] for r in rows}
		self.assertIn("Payment approval rules in force", controls_listed)
		self.assertIn("Changes approved without a call-back", controls_listed)
		self.assertEqual(
			next(r for r in rows if r["control"] == "Payment approval rules in force")["status"], "Review"
		)

	def test_an_accounts_user_runs_the_review_with_what_the_user_may_read(self):
		"""Round 6 minor 4: permission-aware reads; bank detail changes of this company only."""
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import request_bank_detail_change

		from usa_compliance.us_banking.report.payment_controls_review import payment_controls_review as review

		ours = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Review Ours"), "ACH-RO", "111111118", "91"
		)
		theirs_party = fx.supplier("_Test ACH Review Theirs")
		theirs = fx.party_bank_account("Supplier", theirs_party, "ACH-RT", "111111118", "92")
		# The other party has ledger entries in another company only
		other_company = make_company("_Test ACH Other Co", abbr="_TAOC")
		frappe.get_doc(
			{
				"doctype": "GL Entry",
				"company": other_company,
				"party_type": "Supplier",
				"party": theirs_party,
				"posting_date": "2026-05-04",
				"account": frappe.get_cached_value("Company", other_company, "default_payable_account"),
			}
		).db_insert()
		with freeze_time("2026-05-04 10:00:00"):
			ours_change = request_bank_detail_change(ours, {"bank_account_no": "93"}).name
			theirs_change = request_bank_detail_change(theirs, {"bank_account_no": "94"}).name
		changes = frappe.get_all(
			"Bank Detail Change", {"name": ("in", [ours_change, theirs_change])}, ["name", "bank_account"]
		)
		self.assertEqual([c.name for c in review.company_changes(payee_company(), changes)], [ours_change])

		user = fx.make_user("ach.review.user@example.com", ["Accounts User"])
		frappe.set_user(user)
		try:
			_columns, rows = review.execute(
				{"company": payee_company(), "from_date": "2026-05-04", "to_date": "2026-05-04"}
			)
		finally:
			frappe.set_user("Administrator")
		by_control = {r["control"]: r for r in rows}
		self.assertEqual(by_control["Bank files made"]["status"], review.NOT_SHOWN)
		self.assertEqual(by_control["Positive Pay files made"]["status"], review.NOT_SHOWN)
		self.assertEqual(by_control["Bank detail changes"]["count"], 1)

	def test_the_page_and_the_review_say_which_runs_they_leave_out(self):
		"""Round 6 minor 6: the live approval is worked out for a limited number of runs."""
		from usa_compliance.us_banking.report.payment_controls_review import payment_controls_review as review

		company_bank, ledger = fx.company_bank_account("_T ACH Limit Co")
		party = fx.supplier("_Test ACH Supplier L")
		account = fx.party_bank_account("Supplier", party, "ACH-L", "111111118", "4545")
		for n in (1, 2):
			payment = fx.ach_payment(
				f"_T-ACH-PE-L{n}", fx.bill(party, 10 + n, f"B-L0{n}"), company_bank, ledger, account
			)
			fx.payment_order(company_bank, [payment], posting_date="2026-08-03")
		with patch.object(controls, "LIVE_LIMIT", 1):
			data = controls.get_payment_runs(payee_company(), bank_account=company_bank)
		self.assertEqual(data["not_sorted"], 1)
		self.assertEqual(data["counts"]["Needs approval"] + data["counts"]["Ready"], 1)
		self.assertEqual(data["total"], 2)

		with patch.object(review, "RUN_LIMIT", 1):
			_columns, rows = review.execute(
				{"company": payee_company(), "from_date": "2026-08-03", "to_date": "2026-08-03"}
			)
		submitted = next(r for r in rows if r["control"] == "Payment runs submitted")
		self.assertEqual(submitted["count"], 2)
		self.assertIn("1 more are not", submitted["finding"])
		self.assertEqual(submitted["status"], review.REVIEW)


class TestBankDetailChangeHold(IntegrationTestCase):
	def test_a_bank_change_holds_the_payment_until_approval_and_hold(self):
		"""US-ACH-03: the new routing number waits for a second user; payments wait for the hold."""
		from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import (
			PaymentOnHoldError,
			approve_bank_detail_change,
		)

		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		company_bank, ledger = fx.company_bank_account("_T ACH Hold Co")
		party = fx.supplier("_Test ACH Supplier D")
		account = fx.party_bank_account("Supplier", party, "ACH-D", "111111118", "8888")
		approver = fx.make_user(APPROVER, ["Accounts Manager", "Payment Approver"])
		fx.set_bank_detail_control(True, hold_days=3)
		try:
			doc = frappe.get_doc("Bank Account", account)
			doc.us_routing_number = "222222226"
			doc.save()
			self.assertEqual(
				frappe.db.get_value("Bank Account", account, ["branch_code", "us_routing_number"]),
				("111111118", "111111118"),
			)
			change = frappe.get_last_doc("Bank Detail Change", {"bank_account": account})
			self.assertEqual(
				[(r.fieldname, r.new_value) for r in change.changes], [("branch_code", "222222226")]
			)
			payment = fx.ach_payment(
				"_T-ACH-PE-7", fx.bill(party, 20, "B-701"), company_bank, ledger, account, submit=False
			)
			with freeze_time("2026-03-02 10:00:00"):
				self.assertRaises(PaymentOnHoldError, payment.submit)
				frappe.set_user(approver)
				try:
					change = frappe.get_doc("Bank Detail Change", change.name)
					change.callback_done = 1
					change.save()
					approve_bank_detail_change(change.name)
				finally:
					frappe.set_user("Administrator")
				self.assertEqual(
					frappe.db.get_value("Bank Account", account, "us_routing_number"), "222222226"
				)
				self.assertRaises(PaymentOnHoldError, frappe.get_doc("Payment Entry", payment.name).submit)
			with freeze_time("2026-03-06 10:00:00"):
				frappe.get_doc("Payment Entry", payment.name).submit()
		finally:
			fx.set_bank_detail_control(False)

	def test_only_a_system_manager_saves_the_setup_step(self):
		"""Core keeps the control at permission level 1 for a System Manager (M3, round 2)."""
		user = fx.make_user("ach.setup.manager@example.com", ["Accounts Manager"])
		frappe.set_user(user)
		try:
			self.assertRaisesRegex(
				frappe.PermissionError,
				"Only a",
				ach.save_payment_controls_step,
				payee_company(),
				1,
				3,
			)
		finally:
			frappe.set_user("Administrator")

	def test_the_setup_step_is_done_when_saved_with_the_control_off(self):
		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		frappe.db.set_single_value("USA Compliance Settings", "payment_controls_saved", 0)
		self.assertFalse(ach.payment_controls_state()["done"])
		state = ach.save_payment_controls_step(payee_company(), 0, 0)
		self.assertEqual((state["done"], state["control"], state["hold_days"]), (True, False, 0))

	def test_the_setup_step_turns_on_the_control(self):
		"""SEC-01: the guided setup step turns on the control of core C6 (on by default in the step)."""
		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		try:
			state = ach.save_payment_controls_step(payee_company(), 1, 3)
			self.assertTrue(state["control"])
			self.assertEqual(frappe.db.get_single_value("Accounts Settings", "bank_detail_hold_days"), 3)
		finally:
			fx.set_bank_detail_control(False)


class TestPaymentApproval(IntegrationTestCase):
	def test_a_run_prepared_and_approved_by_one_user_is_refused(self):
		"""US-ACH-04 (core C7 with the page of the app): the preparer cannot approve; no file before."""
		from erpnext.accounts.doctype.payment_approval_rule.payment_approval_rule import PaymentApprovalError
		from erpnext.accounts.doctype.payment_order.payment_order import approve_payment_order, make_bank_file

		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		company_bank, ledger = fx.company_bank_account("_T ACH Approval Co")
		party = fx.supplier("_Test ACH Supplier E")
		account = fx.party_bank_account("Supplier", party, "ACH-E", "333333334", "9999")
		payment = fx.ach_payment("_T-ACH-PE-8", fx.bill(party, 30, "B-801"), company_bank, ledger, account)
		frappe.get_doc(
			{
				"doctype": "Payment Approval Rule",
				"company": payee_company(),
				"approver_role": "Payment Approver",
				"approvals_required": "1",
			}
		).insert(ignore_permissions=True)
		preparer = fx.make_user(PREPARER, ["Accounts Manager", "Payment Approver"])
		approver = fx.make_user(APPROVER, ["Accounts Manager", "Payment Approver"])
		frappe.set_user(preparer)
		try:
			order = fx.payment_order(company_bank, [payment])
			self.assertFalse(controls.approval_hint(order)["can_approve"])
			self.assertRaises(PaymentApprovalError, approve_payment_order, order.name)
		finally:
			frappe.set_user("Administrator")
		self.assertRaisesRegex(frappe.ValidationError, "needs an approval", make_bank_file, order.name)
		frappe.set_user(approver)
		try:
			self.assertTrue(
				controls.approval_hint(frappe.get_doc("Payment Order", order.name))["can_approve"]
			)
			self.assertEqual(approve_payment_order(order.name), "Approved")
		finally:
			frappe.set_user("Administrator")
		with freeze_time("2026-03-02 10:00:00"):
			self.assertTrue(make_file(frappe.get_doc("Payment Order", order.name)).startswith("101"))

	def test_the_tabs_follow_the_approval_the_server_sees(self):
		"""An approval that no longer holds (the paid bank details changed) puts the run back in
		Needs approval, on its row and in the tab counts."""
		from erpnext.accounts.doctype.payment_order.payment_order import approve_payment_order

		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		company_bank, ledger = fx.company_bank_account("_T ACH Tabs Co")
		party = fx.supplier("_Test ACH Supplier G")
		account = fx.party_bank_account("Supplier", party, "ACH-G", "333333334", "4242")
		payment = fx.ach_payment("_T-ACH-PE-12", fx.bill(party, 25, "B-1201"), company_bank, ledger, account)
		frappe.get_doc(
			{
				"doctype": "Payment Approval Rule",
				"company": payee_company(),
				"bank_account": company_bank,
				"approver_role": "Payment Approver",
				"approvals_required": "1",
			}
		).insert(ignore_permissions=True)
		order = fx.payment_order(company_bank, [payment])
		frappe.set_user(fx.make_user(APPROVER, ["Accounts Manager", "Payment Approver"]))
		try:
			approve_payment_order(order.name)
		finally:
			frappe.set_user("Administrator")
		ready = controls.get_payment_runs(payee_company(), company_bank, state="Ready")
		self.assertIn(order.name, [r["name"] for r in ready["rows"]])

		frappe.db.set_value("Bank Account", account, "bank_account_no", "4243")
		waiting = controls.get_payment_runs(payee_company(), company_bank, state="Needs approval")
		self.assertIn(order.name, [r["name"] for r in waiting["rows"]])
		self.assertEqual(waiting["counts"]["Ready"], 0)


class TestCustomerDebits(IntegrationTestCase):
	def test_a_debit_needs_an_active_authorization(self):
		"""ACH-07: CCD, PPD or WEB debits only with the customer's authorization, until it is revoked."""
		set_area("enable_ach", True)
		fx.set_bank_detail_control(False)
		group = "_Test ACH Customer Group"
		if not frappe.db.exists("Customer Group", group):
			frappe.get_doc(
				{"doctype": "Customer Group", "customer_group_name": group, "parent_customer_group": ""}
			).insert(ignore_permissions=True)
		customer = frappe.db.get_value("Customer", {"customer_name": "_Test ACH Customer"}) or (
			frappe.get_doc(
				{"doctype": "Customer", "customer_name": "_Test ACH Customer", "customer_group": group}
			)
			.insert(ignore_permissions=True)
			.name
		)
		account = fx.party_bank_account("Customer", customer, "ACH-CUST", "111111118", "123")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"no active ACH Authorization",
			nacha.authorization_for,
			"Customer",
			customer,
			account,
			"2026-03-02",
		)
		auth = frappe.get_doc(
			{
				"doctype": "ACH Authorization",
				"customer": customer,
				"bank_account": account,
				"entry_class": "WEB",
				"payment_type": "Recurring",
				"authorized_on": "2026-01-15",
				"document": "/private/files/test-authorization.pdf",
			}
		).insert(ignore_permissions=True)
		found = nacha.authorization_for("Customer", customer, account, "2026-03-02")
		self.assertEqual((found.name, found.payment_type_code), (auth.name, "R"))
		auth.db_set("payment_type", None)
		self.assertRaisesRegex(
			frappe.ValidationError,
			f"{auth.name}.*no Payment Type",
			nacha.authorization_for,
			"Customer",
			customer,
			account,
			"2026-03-02",
		)
		auth.payment_type = None
		self.assertRaisesRegex(frappe.ValidationError, "needs its Payment Type", auth.save)
		auth.reload()
		auth.db_set("payment_type", "Recurring")
		auth.revoked_on = "2026-03-01"
		auth.save()
		self.assertEqual(auth.status, "Revoked")
		self.assertRaises(
			frappe.ValidationError, nacha.authorization_for, "Customer", customer, account, "2026-03-02"
		)
		supplier_account = fx.party_bank_account(
			"Supplier", fx.supplier("_Test ACH Supplier F"), "ACH-F", "111111118", "5"
		)
		# A prenote to an account with a debit authorization is a debit prenote (28)
		debit_account = fx.party_bank_account("Customer", customer, "ACH-CUST2", "111111118", "124")
		frappe.get_doc(
			{
				"doctype": "ACH Authorization",
				"customer": customer,
				"bank_account": debit_account,
				"entry_class": "CCD",
				"authorized_on": "2026-01-15",
				"document": "/private/files/test-authorization-2.pdf",
			}
		).insert(ignore_permissions=True)
		company_bank, _ledger = fx.company_bank_account("_T ACH Debit Prenote Co")
		_filename, content, _created, _traces = nacha.build_prenote_file(
			frappe.get_doc("Bank Account", company_bank), [debit_account], "2026-03-04 10:00:00"
		)
		lines = content.decode().splitlines()
		self.assertEqual(lines[1][1:4], "225")
		self.assertEqual(next(line for line in lines if line.startswith("6"))[1:3], "28")
		auth2 = frappe.copy_doc(auth)
		auth2.bank_account = supplier_account
		self.assertRaisesRegex(frappe.ValidationError, "not a bank account of customer", auth2.insert)
