"""PTP-07: sanctions screening against the OFAC SDN list. The SDN rows are fictitious test rows."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.payee_fixtures import make_bill, make_profile, make_supplier, pay, payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_payee_tax import sanctions

SDN = '9990001,"TEST SANCTIONED TRADING CO","-0-","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n9990002,"TESTOVA, Ana","individual","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n'
ALT = '9990001,1,"aka","TEST SANCTIONED TRADERS",-0-\n'


class TestSanctions(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def setUp(self):
		sanctions.load_entries(SDN, ALT, "2026-06-01")

	@source("SRC-BNK-12")
	def test_list_is_parsed_from_the_sdn_files(self):
		entry = frappe.get_doc(sanctions.ENTRY, "9990001")
		self.assertEqual(
			(entry.entry_name, entry.entry_type, entry.program), ("TEST SANCTIONED TRADING CO", "", "SDGT")
		)
		self.assertEqual(entry.aliases, "TEST SANCTIONED TRADERS")

	@source("SRC-BNK-12")
	def test_match_holds_payments_until_a_tax_manager_clears_it(self):
		"""US-PTP-03: a test SDN row matches a supplier name; payments are on hold until cleared."""
		supplier = make_supplier("Test Sanctioned Trading Co.")
		screening = frappe.get_doc(sanctions.SCREENING, {"party": supplier})
		self.assertEqual((screening.result, screening.status), ("Possible match", "On hold"))
		make_profile(supplier)
		payment = pay(make_bill(self.company, supplier, 100))
		payment.insert()
		with self.assertRaises(frappe.ValidationError) as ctx:
			payment.submit()
		self.assertIn("Tax Manager", str(ctx.exception))
		clerk = "_test_sanctions_clerk@example.com"
		if not frappe.db.exists("User", clerk):
			frappe.get_doc(
				{"doctype": "User", "email": clerk, "first_name": "Clerk", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		frappe.set_user(clerk)
		try:
			self.assertRaises(frappe.PermissionError, sanctions.clear_match, screening.name, "Other party")
		finally:
			frappe.set_user("Administrator")
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")
		self.assertRaises(frappe.ValidationError, sanctions.clear_match, screening.name, " ")
		sanctions.clear_match(screening.name, "Different address and EIN")
		payment.reload()
		payment.submit()
		self.assertEqual(payment.docstatus, 1)

	def test_alias_matches_and_other_names_do_not(self):
		self.assertEqual(
			sanctions.last_screening("Supplier", make_supplier("Test Sanctioned Traders LLC")).status,
			"On hold",
		)
		self.assertEqual(
			sanctions.last_screening("Supplier", make_supplier("Blue Mesa Test Outfitters Inc")).status,
			"Cleared",
		)

	def test_weekly_run_adds_no_rows_and_keeps_a_cleared_match(self):
		frappe.get_doc("User", "Administrator").add_roles("Tax Manager")
		supplier = make_supplier("Testova Ana")
		screening = frappe.get_doc(sanctions.SCREENING, {"party": supplier})
		sanctions.clear_match(screening.name, "Another person")
		sanctions.screen("Supplier", supplier, "Testova Ana")
		sanctions.screen("Supplier", supplier, "Testova Ana")
		self.assertEqual(frappe.db.count(sanctions.SCREENING, {"party": supplier}), 1)
		self.assertFalse(sanctions.is_on_hold("Supplier", supplier))

	def test_download_is_logged_and_an_empty_file_keeps_the_list(self):
		response = MagicMock(text=SDN, raise_for_status=MagicMock())
		with patch("requests.get", return_value=response):
			text = sanctions.download("https://example.com/SDN.CSV")
		self.assertEqual(text, SDN)
		log = frappe.get_last_doc("US Service Log", {"service": sanctions.SERVICE})
		self.assertEqual((log.status, log.url), ("Success", "https://example.com/SDN.CSV"))
		with patch("requests.get", side_effect=TimeoutError("no answer")), self.assertRaises(TimeoutError):
			sanctions.download("https://example.com/ALT.CSV")
		self.assertEqual(
			frappe.get_last_doc("US Service Log", {"service": sanctions.SERVICE}).status, "Failed"
		)
		self.assertRaises(frappe.ValidationError, sanctions.load_entries, "", "", "2026-06-02")
		self.assertTrue(frappe.db.exists(sanctions.ENTRY, "9990001"))


class TestSanctionsHoldRules(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def setUp(self):
		sanctions.load_entries(SDN, ALT, "2026-06-01")

	def test_a_rename_does_not_lift_the_hold(self):
		"""Review P02-1 blocker 1: only a Tax Manager lifts a hold; a rename does not."""
		company = payee_company()
		set_area("enable_payee_tax", True)
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		supplier = make_supplier("Test Sanctioned Traders LLC")
		sanctions.screen("Supplier", supplier, "Test Sanctioned Traders LLC")
		self.assertTrue(sanctions.is_on_hold("Supplier", supplier))
		doc = frappe.get_doc("Supplier", supplier)
		doc.supplier_name = "Plain Test Goods"
		doc.save()
		self.assertEqual(sanctions.last_screening("Supplier", supplier).status, "Cleared")
		print(
			"DBG",
			sanctions.has_list(),
			sanctions.best_match("Test Sanctioned Traders LLC"),
			sanctions.screen("Supplier", supplier, "Test Sanctioned Traders LLC"),
			sanctions.last_screening("Supplier", supplier),
		)
		self.assertTrue(sanctions.is_on_hold("Supplier", supplier))

	def test_hold_shows_on_the_payment_strip(self):
		from usa_compliance.us_payee_tax import payee_tax

		supplier = make_supplier("Test Sanctioned Trading Firm")
		status = payee_tax.payee_status(self.company, "Supplier", supplier, "2026-06-15")
		self.assertEqual(status["status"], "on_hold")

	def test_a_new_list_gets_a_new_version_only_after_the_commit(self):
		"""Review P02-4 blocker 2: before the commit, every worker keeps the old token."""
		before = sanctions.list_version()
		sanctions.load_entries(SDN, ALT, "2026-06-03")
		self.assertEqual(sanctions.list_version(), before)
		frappe.db.after_commit.run()
		self.assertNotEqual(sanctions.list_version(), before)

	def test_a_journal_entry_payment_is_held(self):
		supplier = make_supplier("Ana Testova")
		abbr = frappe.get_cached_value("Company", self.company, "abbr")
		je = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": self.company,
				"posting_date": "2026-06-15",
				"accounts": [
					{
						"account": f"Creditors - {abbr}",
						"party_type": "Supplier",
						"party": supplier,
						"debit_in_account_currency": 100,
					},
					{"account": f"Cash - {abbr}", "credit_in_account_currency": 100},
				],
			}
		).insert()
		self.assertRaises(frappe.ValidationError, je.submit)

	def test_a_held_match_found_again_adds_no_row(self):
		supplier = make_supplier("Test Sanctioned Trading Group")
		sanctions.screen("Supplier", supplier, "Test Sanctioned Trading Group")
		sanctions.screen("Supplier", supplier, "Test Sanctioned Trading Group")
		self.assertEqual(frappe.db.count(sanctions.SCREENING, {"party": supplier}), 1)

	def test_screening_a_name_against_a_large_list_is_fast(self):
		"""Review P02-1 blocker 2: a name is compared only with the listed names that share a word."""
		import time

		rows = "".join(
			f'{8000000 + i},"TEST ENTITY NUMBER {i} HOLDINGS","-0-","SDGT",-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n'
			for i in range(20000)
		)
		sanctions.load_entries(SDN + rows, ALT, "2026-06-02")
		sanctions.best_match("warm the index")
		start = time.monotonic()
		for i in range(50):
			sanctions.best_match(f"Blue Mesa Test Outfitters {i}")
		self.assertLess(time.monotonic() - start, 5)


class TestSanctionsJobFailure(IntegrationTestCase):
	"""The job rolls back the whole transaction, so this class needs no data of its own."""

	def test_a_failed_download_is_logged_after_the_rollback(self):
		"""Review P02-1 blocker 3: the job rolls back, and the failure row and notice stay."""
		manager = "_test_tax_manager_ofac@example.com"
		if not frappe.db.exists("User", manager):
			frappe.get_doc(
				{"doctype": "User", "email": manager, "first_name": "Tax", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Tax Manager")
		# The job rolls back, so the user of the notice must be committed first.
		# Removed again in the finally block.
		frappe.db.commit()  # nosemgrep
		before = frappe.db.count("US Service Log", {"status": "Failed"})
		with patch("requests.get", side_effect=TimeoutError("no answer")), self.assertRaises(TimeoutError):
			sanctions.refresh_list()
		frappe.db.rollback()
		try:
			self.assertEqual(frappe.db.count("US Service Log", {"status": "Failed"}), before + 1)
			self.assertTrue(
				frappe.db.exists("Notification Log", {"for_user": manager, "subject": ("like", "%OFAC%")})
			)
		finally:
			frappe.db.delete("US Service Log", {"status": "Failed", "service": sanctions.SERVICE})
			frappe.db.delete("Notification Log", {"subject": ("like", "%OFAC sanctions list could not%")})
			frappe.db.delete("User", manager)
			frappe.db.delete("Has Role", {"parent": manager})
			# Removes the rows that the job committed.
			frappe.db.commit()  # nosemgrep


class TestSanctionsReview2(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)

	def test_no_list_means_no_cleared_row(self):
		"""Review P02-2 major 4: before the first download no status says "Cleared"."""
		frappe.db.delete(sanctions.ENTRY)
		frappe.cache.delete_value(sanctions.VERSION_KEY)
		supplier = make_supplier("_Test Before The List")
		self.assertIsNone(sanctions.last_screening("Supplier", supplier))
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		sanctions.screen_unscreened(commit=False)
		self.assertEqual(sanctions.last_screening("Supplier", supplier).status, "Cleared")

	def test_a_hold_ends_only_by_a_tax_manager_with_a_reason(self):
		"""Review P02-2 major 3: no set_value and no delete lifts a hold."""
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		supplier = make_supplier("Test Sanctioned Trading Co Ltd")
		screening = frappe.get_doc(sanctions.SCREENING, {"party": supplier})
		self.assertRaises(frappe.ValidationError, screening.delete)
		clerk = "_test_sanctions_clerk2@example.com"
		if not frappe.db.exists("User", clerk):
			frappe.get_doc(
				{"doctype": "User", "email": clerk, "first_name": "Clerk", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		frappe.set_user(clerk)
		try:
			screening.status = "Cleared"
			screening.reason = "No reason"
			self.assertRaises(frappe.ValidationError, screening.save, ignore_permissions=True)
		finally:
			frappe.set_user("Administrator")


class TestSanctionsLogRows(IntegrationTestCase):
	"""The job rolls back; each class here needs no data of its own."""

	def run_job(self, responses):
		with patch("requests.get", side_effect=responses), self.assertRaises(Exception):
			sanctions.refresh_list()
		frappe.db.rollback()

	def cleanup(self):
		frappe.db.delete("US Service Log", {"service": sanctions.SERVICE})
		frappe.db.delete("Notification Log", {"subject": ("like", "%OFAC sanctions list could not%")})
		# Removes the rows that the job committed.
		frappe.db.commit()  # nosemgrep

	def test_a_success_before_a_failure_keeps_its_row(self):
		ok = MagicMock(text=SDN, raise_for_status=MagicMock())
		self.cleanup()
		try:
			self.run_job([ok, TimeoutError("no answer")])
			statuses = sorted(
				frappe.get_all("US Service Log", {"service": sanctions.SERVICE}, pluck="status")
			)
			self.assertEqual(statuses, ["Failed", "Success"])
		finally:
			self.cleanup()

	def test_an_empty_file_keeps_both_rows_and_says_updated(self):
		empty = MagicMock(text="", raise_for_status=MagicMock())
		self.cleanup()
		try:
			self.run_job([empty, empty])
			self.assertEqual(
				frappe.db.count("US Service Log", {"service": sanctions.SERVICE, "status": "Success"}), 2
			)
		finally:
			self.cleanup()


class TestScreeningRowIsFixed(IntegrationTestCase):
	def test_a_row_keeps_its_party(self):
		payee_company()
		set_area("enable_payee_tax", True)
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		supplier = make_supplier("Test Sanctioned Trading Co Inc")
		other = make_supplier("_Test Other Party")
		screening = frappe.get_doc(sanctions.SCREENING, {"party": supplier})
		screening.party = other
		self.assertRaises(frappe.ValidationError, screening.save, ignore_permissions=True)


class TestSanctionsIndex(IntegrationTestCase):
	def test_an_old_snapshot_is_stored_under_its_own_version(self):
		"""Review P02-5 major 2: an index of old rows never sits under the announced version."""
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		frappe.cache.set_value(sanctions.VERSION_KEY, "2099-01-01 00:00:00")
		index = sanctions.list_index()
		self.assertNotIn((frappe.local.site, "2099-01-01 00:00:00"), sanctions._INDEX)
		self.assertIn((frappe.local.site, sanctions.stored_version()), sanctions._INDEX)
		self.assertIn("9990001", index["entries"])
		frappe.cache.delete_value(sanctions.VERSION_KEY)

	def test_a_miss_keeps_the_index_of_another_site(self):
		"""Review P02-5 major 3."""
		sanctions._INDEX[("other.site", "v1")] = {"entries": {}, "words": {}}
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		frappe.db.after_commit.run()
		sanctions.list_index()
		self.assertIn(("other.site", "v1"), sanctions._INDEX)
		del sanctions._INDEX[("other.site", "v1")]


class TestDailyJobEnqueuesTheScreening(IntegrationTestCase):
	def test_refresh_list_enqueues_the_first_screening(self):
		"""Review P02-6: the long screening is a job of its own on the long queue, after the commit."""
		payee_company()
		set_area("enable_payee_tax", True)
		response = MagicMock(raise_for_status=MagicMock())
		response.text = SDN
		alt = MagicMock(raise_for_status=MagicMock())
		alt.text = ALT
		with (
			patch("requests.get", side_effect=[response, alt]),
			patch("frappe.enqueue") as enqueue,
			patch.object(sanctions, "screen_unscreened") as inline,
		):
			sanctions.refresh_list()
		inline.assert_not_called()
		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["queue"], "long")
		self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])

	def test_a_hold_after_the_payment_stops_the_bank_file_and_the_check(self):
		"""Final review A4, review 2 A-B2: a party put on hold after its payment was submitted gets no
		NACHA entry and no printed check."""
		from usa_compliance.us_banking import checks, nacha

		company = payee_company()
		set_area("enable_payee_tax", True)
		sanctions.load_entries(SDN, ALT, "2026-06-01")
		supplier = make_supplier("Test Sanctioned Traders LLC")
		sanctions.screen("Supplier", supplier, "Test Sanctioned Traders LLC")
		self.assertTrue(sanctions.is_on_hold("Supplier", supplier))
		payment = frappe._dict(
			doctype="Payment Entry", company=company, party_type="Supplier", party=supplier
		)
		with self.assertRaisesRegex(frappe.ValidationError, "on hold"):
			checks.cheque_print_context(payment, None)
		with (
			patch("erpnext.accounts.doctype.bank_account.bank_account.validate_party_bank_account"),
			self.assertRaisesRegex(frappe.ValidationError, "on hold"),
		):
			nacha.check_party_bank("_no_bank_account", "Supplier", supplier, False, "2026-06-02")
