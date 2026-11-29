"""P05 (PP-01 to PP-03): Positive Pay check issue files on the core cheque model and core C5.

US-PP-01: the issue file in each public preset equals its golden file; a check voided after it was
in a file is a void record in the next file.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.tests.classes.context_managers import freeze_time

from usa_compliance.tests import ach_fixtures as fx
from usa_compliance.tests.payee_fixtures import payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_banking import positive_pay
from usa_compliance.us_banking.doctype.positive_pay_template.positive_pay_template import make_presets
from usa_compliance.usa_compliance.tests.test_checks import check_payment

FIRST_HORIZON = "First Horizon, fixed width"
HUNTINGTON = "Huntington, delimited"
SYNOVUS = "Synovus, delimited"
TRUIST = "Truist, fixed width"
FIRST_CITIZENS = "First Citizens, CSV"


def download(bank_file: str):
	from erpnext.accounts.doctype.bank_file.bank_file import download_bank_file

	download_bank_file(bank_file)


def bank_file_text(name: str) -> str:
	from erpnext.accounts.doctype.bank_file.bank_file import get_bank_file_content

	return get_bank_file_content(frappe.get_doc("Bank File", name))[1].decode("utf-8")


class TestPositivePay(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		set_area("enable_checks", True)
		make_presets()
		cls.bank_account, cls.ledger = fx.company_bank_account(
			"_T PP Company", us_check_stock="Pre-printed", us_positive_pay_template=FIRST_HORIZON
		)
		cls.book = make_cheque_book(cls.bank_account, "005001", "005030").name
		cls.payees = [fx.supplier(f"_Test PP Payee {n}") for n in ("One", "Two", "Three")]

	def pay(self, payee, amount, cheque_no):
		return check_payment(
			self.bank_account,
			self.ledger,
			self.book,
			payee,
			amount=amount,
			print_later=False,
			cheque_no=cheque_no,
			posting_date="2026-03-02",
		)

	@source("SRC-BNK-11")
	def test_each_preset_equals_its_golden_file_and_a_later_void_is_in_the_next_file(self):
		"""US-PP-01, PP-01, PP-03."""
		from erpnext.accounts.doctype.cheque.cheque_payment import cancel_cheque_payment

		payments = [
			self.pay(payee, amount, no)
			for payee, amount, no in zip(
				self.payees, (1250.50, 300, 75.25), ("005001", "005002", "005003"), strict=True
			)
		]
		records = positive_pay.next_records(self.bank_account)
		self.assertEqual(
			[(r["kind"], r["cheque_no"]) for r in records], [("Issue", f"00500{i}") for i in (1, 2, 3)]
		)
		first = frappe.get_doc("Positive Pay File", positive_pay.make_positive_pay_file(self.bank_account))
		self.assertEqual((first.issue_count, first.void_count, first.total_amount), (3, 0, 1625.75))
		self.assertEqual(bank_file_text(first.bank_file), fx.golden("positive_pay_first_horizon.txt"))
		self.assertEqual(first.sha256, frappe.db.get_value("Bank File", first.bank_file, "sha256"))
		bank = frappe.get_doc("Bank Account", self.bank_account)
		for template, golden in (
			(HUNTINGTON, "positive_pay_huntington.csv"),
			(SYNOVUS, "positive_pay_synovus.csv"),
			(TRUIST, "positive_pay_truist.txt"),
			(FIRST_CITIZENS, "positive_pay_first_citizens.csv"),
		):
			doc = frappe.get_doc("Positive Pay Template", template)
			if template == FIRST_CITIZENS:
				# Page 27: the bank code is mandatory, so a template without it makes no file
				self.assertRaisesRegex(
					frappe.ValidationError, "Bank Code", positive_pay.render, doc, bank, first.records
				)
				# The code First Citizens assigns to the account (its page 27: mandatory); fictitious
				doc.bank_code = "BC123456"
			text = positive_pay.render(doc, bank, first.records)
			self.assertEqual(text, fx.golden(golden), template)

		self.assertEqual(positive_pay.next_records(self.bank_account), [])
		download(first.bank_file)
		self.assertRaisesRegex(
			frappe.ValidationError, "No check", positive_pay.make_positive_pay_file, self.bank_account
		)

		# First Horizon: the date of a void record is the day of the void (its page 19)
		with freeze_time("2026-03-05 10:00:00"):
			cancel_cheque_payment(payments[1].name, "Void")
		second = frappe.get_doc("Positive Pay File", positive_pay.make_positive_pay_file(self.bank_account))
		self.assertEqual([(r.kind, r.cheque_no) for r in second.records], [("Void", "005002")])
		self.assertEqual(str(second.records[0].void_date), "2026-03-05")
		self.assertEqual(bank_file_text(second.bank_file), fx.golden("positive_pay_first_horizon_void.txt"))
		self.assertEqual(positive_pay.next_records(self.bank_account), [])
		download(second.bank_file)

		page = positive_pay.get_positive_pay(payee_company(), self.bank_account)
		self.assertEqual(len(page["files"]), 2)
		self.assertEqual(len([r for r in page["rows"] if r["file"]]), 4)

	def test_a_check_voided_before_any_file_is_never_sent(self):
		"""DEC-074: a spoiled or voided check that no file held is not reported."""
		from erpnext.accounts.doctype.cheque.cheque_payment import cancel_cheque_payment

		payment = self.pay(self.payees[0], 10, "005010")
		self.assertIn("005010", [r["cheque_no"] for r in positive_pay.next_records(self.bank_account)])
		cancel_cheque_payment(payment.name, "Void")
		self.assertNotIn("005010", [r["cheque_no"] for r in positive_pay.next_records(self.bank_account)])

	@source("SRC-BNK-11")
	def test_the_presets_come_only_from_the_public_specifications(self):
		"""PP-02: five presets, each row citing its page; other banks wait for owner step X1."""
		from usa_compliance.sources import load_data

		data = load_data("positive_pay_presets")["tables"]
		self.assertEqual(
			{p["bank"] for p in data["presets"]},
			{"Huntington", "Synovus", "First Horizon", "Truist", "First Citizens"},
		)
		for row in data["presets"] + data["fields"]:
			self.assertTrue(row["source"].startswith("SRC-BNK-11 "), row)
		fh = frappe.get_doc("Positive Pay Template", FIRST_HORIZON)
		self.assertEqual(max(r.start + r.length - 1 for r in fh.fields), 161)

	@source("SRC-BNK-11")
	def test_each_preset_installs_on_a_site_with_no_template(self):
		"""DEC-210: a fresh install makes every preset (a source tag longer than 140 characters stopped
		the insert); the same names come back, so the links of the bank accounts still hold."""
		from usa_compliance.sources import load_data

		frappe.db.delete("Positive Pay Template Field")
		frappe.db.delete("Positive Pay Template")
		make_presets()
		data = load_data("positive_pay_presets")["tables"]
		for preset in data["presets"]:
			doc = frappe.get_doc("Positive Pay Template", preset["title"])
			fields = [r for r in data["fields"] if r["preset"] == preset["preset"]]
			self.assertEqual([r.source for r in doc.fields], [r["source"] for r in fields], preset["preset"])

	@source("SRC-BNK-11")
	def test_the_truist_preset_makes_the_sample_of_the_truist_specification(self):
		"""US-PP-01, DEC-210: the values of the sample of the Truist page 2 give its two lines."""
		bank = frappe._dict(bank_account_no="123456789", us_routing_number="")
		records = [
			frappe._dict(
				kind=kind, cheque_no=no, amount=amount, cheque_date="2021-03-08", payee=payee, void_date=None
			)
			for kind, no, amount, payee in (
				("Issue", "55551", 986.32, "John Doe Enterprises"),
				("Void", "55552", 1165.75, "Jane Doe Enterprises"),
			)
		]
		text = positive_pay.render(frappe.get_doc("Positive Pay Template", TRUIST), bank, records)
		self.assertEqual(text, fx.golden("positive_pay_truist_bank_sample.txt"))

	def test_a_template_needs_the_check_fields_and_no_overlap(self):
		doc = frappe.copy_doc(frappe.get_doc("Positive Pay Template", FIRST_HORIZON))
		doc.template_name = "_Test PP Overlap"
		doc.fields[1].start = 5
		self.assertRaisesRegex(frappe.ValidationError, "overlaps", doc.insert)
		doc = frappe.copy_doc(frappe.get_doc("Positive Pay Template", HUNTINGTON))
		doc.template_name = "_Test PP No Amount"
		doc.fields = [r for r in doc.fields if r.field != "amount"]
		self.assertRaisesRegex(frappe.ValidationError, "amount", doc.insert)
		# Round 7 minor 4: the bank matches a check by its account number too (PP-01)
		doc = frappe.copy_doc(frappe.get_doc("Positive Pay Template", HUNTINGTON))
		doc.template_name = "_Test PP No Account"
		doc.fields = [r for r in doc.fields if r.field != "account_number"]
		self.assertRaisesRegex(frappe.ValidationError, "account_number", doc.insert)

	def test_the_send_rule_makes_the_file_each_business_day(self):
		"""Round 7 minor 3 (spec 6.2): the send rule of the bank account. Each business day makes
		the next file of the waiting checks; a weekend, or a file not yet downloaded, makes none."""
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		# An account of its own, so the files of the other tests are not in its way
		bank_account, ledger = fx.company_bank_account(
			"_T PP Send Rule", us_check_stock="Pre-printed", us_positive_pay_template=FIRST_HORIZON
		)
		book = make_cheque_book(bank_account, "007001", "007010").name

		def pay(amount, cheque_no):
			return check_payment(
				bank_account,
				ledger,
				book,
				self.payees[1],
				amount=amount,
				print_later=False,
				cheque_no=cheque_no,
				posting_date="2026-03-02",
			)

		def files():
			return frappe.db.count("Positive Pay File", {"bank_account": bank_account, "docstatus": 1})

		first = pay(70, "007001")
		with freeze_time("2026-03-09 06:00:00"):  # a Monday
			positive_pay.make_scheduled_files()
		self.assertEqual(files(), 0)  # Manual: the page makes the file

		frappe.db.set_value("Bank Account", bank_account, "us_positive_pay_send_rule", "Each business day")
		with freeze_time("2026-03-07 06:00:00"):  # a Saturday
			positive_pay.make_scheduled_files()
		self.assertEqual(files(), 0)
		with freeze_time("2026-03-09 06:00:00"):
			positive_pay.make_scheduled_files()
		self.assertEqual(files(), 1)
		self.assertEqual(positive_pay.next_records(bank_account), [])

		# The next check waits: no second file while the first is not downloaded
		pay(80, "007002")
		with freeze_time("2026-03-10 06:00:00"):
			positive_pay.make_scheduled_files()
		self.assertEqual(files(), 1)

		# Round 8 minor 2: a change of a bank field that the file does not read does not stop it
		frappe.db.set_value("Bank Account", bank_account, "us_ach_company_id", "9876543210")
		made = frappe.get_last_doc("Positive Pay File", {"bank_account": bank_account, "docstatus": 1})
		download(made.bank_file)

		# Round 8 minor 3: a disabled account gets no file for an issue, but one for a due void
		from erpnext.accounts.doctype.cheque.cheque_payment import cancel_cheque_payment

		frappe.db.set_value("Bank Account", bank_account, "disabled", 1)
		with freeze_time("2026-03-11 06:00:00"):
			positive_pay.make_scheduled_files()
		self.assertEqual(files(), 1)
		cancel_cheque_payment(first.name, "Void")
		with freeze_time("2026-03-12 06:00:00"):
			positive_pay.make_scheduled_files()
		self.assertEqual(files(), 2)

		# Round 8 minor 2: the account number that the file holds changed: cancel and make again
		latest = frappe.get_last_doc("Positive Pay File", {"bank_account": bank_account, "docstatus": 1})
		frappe.db.set_value("Bank Account", bank_account, "bank_account_no", "4440001111")
		self.assertRaisesRegex(frappe.ValidationError, "Cancel Positive Pay File", download, latest.bank_file)

	def test_only_a_reader_of_the_bank_account_makes_its_file(self):
		"""Round 7 minor 7: make_positive_pay_file checks read permission on the Bank Account."""
		user = fx.make_user("pp.no.bank.read@example.com", ["Accounts Manager"])
		other_bank, _ledger = fx.company_bank_account("_T PP Other Account")
		# A user permission on another bank account: this one is not readable for the user
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Bank Account", "for_value": other_bank}
		).insert(ignore_permissions=True)
		frappe.set_user(user)
		try:
			# Refused before the bank account and its checks are read
			with patch.object(positive_pay, "check_bank_account") as check:
				self.assertRaises(
					frappe.PermissionError, positive_pay.make_positive_pay_file, self.bank_account
				)
			check.assert_not_called()
		finally:
			frappe.set_user("Administrator")

	def test_positive_pay_is_for_a_us_company_with_checks_on(self):
		set_area("enable_checks", False)
		try:
			self.assertFalse(positive_pay.get_positive_pay(payee_company())["applies"])
			self.assertRaises(frappe.ValidationError, positive_pay.make_positive_pay_file, self.bank_account)
		finally:
			set_area("enable_checks", True)

	def test_the_sent_file_stays_and_its_checks_count_as_sent(self):
		"""A file whose Bank File may be at the bank cannot be cancelled, and a file cancelled after
		its download still counts: a later void of its checks goes in the next file."""
		from erpnext.accounts.doctype.cheque.cheque_payment import cancel_cheque_payment

		payments = [self.pay(self.payees[1], 20, "005015"), self.pay(self.payees[2], 30, "005016")]
		first = frappe.get_doc("Positive Pay File", positive_pay.make_positive_pay_file(self.bank_account))
		frappe.db.set_value("Bank File", first.bank_file, "status", "Downloaded")
		self.assertRaisesRegex(frappe.ValidationError, "cannot be cancelled", first.cancel)

		# Cancelled anyway (for example before this rule): its checks stay sent
		first.db_set("docstatus", 2)
		self.assertEqual(positive_pay.next_records(self.bank_account), [])
		cancel_cheque_payment(payments[0].name, "Void")
		self.assertEqual(
			[(r["kind"], r["cheque_no"]) for r in positive_pay.next_records(self.bank_account)],
			[("Void", "005015")],
		)
		download(
			frappe.db.get_value(
				"Positive Pay File", positive_pay.make_positive_pay_file(self.bank_account), "bank_file"
			)
		)

		# A file never downloaded can be cancelled; its checks are due again
		cancel_cheque_payment(payments[1].name, "Void")
		third = frappe.get_doc("Positive Pay File", positive_pay.make_positive_pay_file(self.bank_account))
		third.cancel()
		self.assertEqual(
			[(r["kind"], r["cheque_no"]) for r in positive_pay.next_records(self.bank_account)],
			[("Void", "005016")],
		)
		positive_pay.make_positive_pay_file(self.bank_account)

	def test_an_account_number_too_long_stops_a_fixed_width_file(self):
		template = frappe.get_doc("Positive Pay Template", FIRST_HORIZON)
		account = next(r for r in template.fields if r.field == "account_number")
		payee = next(r for r in template.fields if r.field == "payee")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"does not fit",
			positive_pay.fixed_value,
			"1" * (account.length + 1),
			account,
		)
		self.assertEqual(len(positive_pay.fixed_value("P" * (payee.length + 5), payee)), payee.length)

	def test_one_positive_pay_file_at_a_time_for_the_bank_account(self):
		self.pay(self.payees[0], 40, "005020")
		with patch.object(positive_pay, "lock_bank_account") as lock:
			name = positive_pay.make_positive_pay_file(self.bank_account)
		self.assertEqual(lock.call_args_list[0].args, (self.bank_account,))
		download(frappe.db.get_value("Positive Pay File", name, "bank_file"))

	def test_the_file_is_made_only_from_its_checks(self):
		"""Not by REST or import: the records are read from the checks, once each."""
		self.pay(self.payees[0], 50, "005025")
		record = {"cheque": None, "kind": "Issue", "cheque_no": "005025", "amount": 1, "payee": "Forged"}
		record["cheque"] = frappe.db.get_value("Cheque", {"cheque_no": "005025", "cheque_book": self.book})
		doc = frappe.get_doc(
			{"doctype": "Positive Pay File", "bank_account": self.bank_account, "records": [dict(record)]}
		)
		self.assertRaisesRegex(frappe.ValidationError, "Create next file", doc.insert)

		doc.flags.from_make_positive_pay_file = True
		doc.flags.ignore_links = True
		doc.append("records", dict(record))
		self.assertRaisesRegex(frappe.ValidationError, "twice", doc.insert)
		doc.records = doc.records[:1]
		doc.insert()
		self.assertEqual((doc.records[0].amount, doc.records[0].payee), (50, self.payees[0]))
		doc.delete()

	def test_a_check_number_must_be_digits(self):
		self.assertEqual(positive_pay.check_number_text("005001"), "5001")
		self.assertRaisesRegex(frappe.ValidationError, "not a number", positive_pay.check_number_text, "50A1")
		row = frappe._dict(field="check_number", title="Check Number", length=6)
		self.assertRaisesRegex(
			frappe.ValidationError, "more than", positive_pay.delimited_value, "1234567", row
		)

	def test_an_accounts_user_sees_the_checks_but_not_the_files(self):
		self.assertFalse(frappe.has_permission("Positive Pay File", "read", user=self.accounts_user()))
		frappe.set_user(self.accounts_user())
		try:
			page = positive_pay.get_positive_pay(payee_company(), self.bank_account)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(page["files"], [])
		self.assertTrue(page["applies"])

	def accounts_user(self):
		return fx.make_user("pp.accounts.user@example.com", ["Accounts User"])

	def test_the_unsent_file_goes_first_and_its_cancel_frees_its_records(self):
		"""A file never downloaded is downloaded or cancelled before the next one, so a void in it
		is never lost; its cancel deletes its Bank File and its records are due again."""
		self.pay(self.payees[2], 60, "005028")
		previous = frappe.get_last_doc(
			"Positive Pay File", {"bank_account": self.bank_account, "docstatus": 1}
		)
		self.assertEqual(frappe.db.get_value("Bank File", previous.bank_file, "status"), "Created")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"not downloaded yet",
			positive_pay.make_positive_pay_file,
			self.bank_account,
		)
		bank_file = previous.bank_file
		previous.cancel()
		self.assertFalse(frappe.db.exists("Bank File", bank_file))
		due = {r["cheque_no"] for r in positive_pay.next_records(self.bank_account)}
		self.assertTrue({r.cheque_no for r in previous.records} <= due)
		self.assertIn("005028", due)

	def test_a_template_tells_a_void_from_an_issue(self):
		for preset in (FIRST_HORIZON, HUNTINGTON, SYNOVUS):
			frappe.get_doc("Positive Pay Template", preset).validate()
		doc = frappe.copy_doc(frappe.get_doc("Positive Pay Template", HUNTINGTON))
		doc.template_name = "_Test PP No Record Type"
		doc.fields = [r for r in doc.fields if r.field != "record_type"]
		self.assertRaisesRegex(frappe.ValidationError, "record_type", doc.insert)
		doc = frappe.copy_doc(frappe.get_doc("Positive Pay Template", HUNTINGTON))
		doc.template_name = "_Test PP Same Codes"
		doc.void_code = doc.issue_code
		self.assertRaisesRegex(frappe.ValidationError, "differ", doc.insert)

	def make_other_account(self, name: str, first_no: str):
		"""A bank account of its own with one check issued, so the shared account keeps its files."""
		from erpnext.accounts.doctype.cheque_book.test_cheque_book import make_cheque_book

		account, ledger = fx.company_bank_account(
			name, us_check_stock="Pre-printed", us_positive_pay_template=FIRST_HORIZON
		)
		book = make_cheque_book(account, first_no, first_no[:-1] + "9").name
		check_payment(
			account,
			ledger,
			book,
			self.payees[0],
			amount=10,
			print_later=False,
			cheque_no=first_no,
			posting_date="2026-03-02",
		)
		return account

	def test_a_disabled_account_with_checks_due_stays_on_the_page(self):
		"""Round 6 minor 7: a void or an issue of a disabled account must still reach the bank."""
		account = self.make_other_account("_T PP Disabled", "007001")
		frappe.db.set_value("Bank Account", account, "disabled", 1)
		page = positive_pay.get_positive_pay(payee_company(), account)
		self.assertIn(account, page["bank_accounts"])
		self.assertEqual([r["cheque_no"] for r in page["rows"] if not r["file"]], ["007001"])

		download(
			frappe.db.get_value(
				"Positive Pay File", positive_pay.make_positive_pay_file(account), "bank_file"
			)
		)
		self.assertNotIn(account, positive_pay.get_positive_pay(payee_company())["bank_accounts"])

	def test_the_file_of_a_cancelled_positive_pay_file_is_not_downloaded(self):
		"""Round 6 minor 2: the download checks that its Positive Pay File is still submitted."""
		account = self.make_other_account("_T PP Cancelled", "008001")
		doc = frappe.get_doc("Positive Pay File", positive_pay.make_positive_pay_file(account))
		doc.db_set("docstatus", 2)  # cancelled in a way that left its Created Bank File
		self.assertRaisesRegex(frappe.ValidationError, "not submitted", download, doc.bank_file)
		doc.db_set("docstatus", 1)
		download(doc.bank_file)
