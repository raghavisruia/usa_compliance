"""PTP-03: the W-9 request link and its web form."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from freezegun import freeze_time

from usa_compliance.tests.payee_fixtures import TEST_SSN, make_supplier, payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_payee_tax import w9_portal
from usa_compliance.us_payee_tax.doctype.w_9_request import w_9_request


def new_request(supplier: str) -> str:
	"""Insert a request and return the token of its link (the email holds it)."""
	with patch.object(frappe, "sendmail") as sendmail:
		doc = frappe.get_doc(
			{
				"doctype": "W-9 Request",
				"party_type": "Supplier",
				"party": supplier,
				"email": "payee@example.com",
				"company": payee_company(),
			}
		)
		doc.insert(ignore_permissions=True)
	message = sendmail.call_args.kwargs["message"]
	return message.split("token=")[1].split('"')[0]


def sign(token: str, **values):
	frappe.local.request_ip = "192.0.2.10"
	args = {
		"token": token,
		"legal_name": "Test Payee Person",
		"tin_value": TEST_SSN,
		"tin_type": "SSN",
		"classification": "Individual/sole proprietor",
		"address_line1": "100 Test Street",
		"city": "Denver",
		"state": "CO",
		"pincode": "80202",
		"signed_name": "Test Payee Person",
		"certified": 1,
		"e_delivery_consent": 1,
		**values,
	}
	return (
		w9_portal.submit_w9.__wrapped__(**args)
		if hasattr(w9_portal.submit_w9, "__wrapped__")
		else w9_portal.submit_w9(**args)
	)


class TestW9Request(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		payee_company()
		set_area("enable_payee_tax", True)

	@source("SRC-IRS-09")
	def test_sign_fills_the_profile_and_the_link_works_once(self):
		"""US-PTP-02: sign, the profile is filled, the link is refused after use."""
		supplier = make_supplier("_Test W9 Sign")
		with freeze_time("2026-06-01 10:00:00"):
			token = new_request(supplier)
			sign(token)
		profile = frappe.get_doc("Payee Tax Profile", {"party": supplier})
		self.assertEqual((profile.form, profile.tin_masked, profile.state), ("W-9", "***-**-0001", "CO"))
		self.assertEqual((profile.e_delivery_consent, str(profile.signed_on)), (1, "2026-06-01"))
		# DEC-052: the consent is given to the company that requested the W-9.
		self.assertEqual(profile.e_delivery_company, payee_company())
		self.assertFalse(profile.backup_withholding)
		request = frappe.get_doc("W-9 Request", {"party": supplier})
		self.assertEqual(
			(request.status, request.signed_profile, request.signed_ip),
			("Signed", profile.name, "192.0.2.10"),
		)
		self.assertNotIn(token, request.token_hash)
		with freeze_time("2026-06-02"), self.assertRaises(frappe.PermissionError):
			sign(token)

	def test_link_is_refused_after_30_days(self):
		supplier = make_supplier("_Test W9 Expired")
		with freeze_time("2026-06-01 10:00:00"):
			token = new_request(supplier)
		with freeze_time("2026-07-01 10:00:01"), self.assertRaises(frappe.PermissionError):
			sign(token)
		self.assertEqual(frappe.db.get_value("W-9 Request", {"party": supplier}, "status"), "Expired")

	def test_crossed_out_item_2_sets_backup_withholding(self):
		supplier = make_supplier("_Test W9 Notified")
		with freeze_time("2026-06-01"):
			sign(new_request(supplier), subject_to_backup_withholding=1)
		profile = frappe.get_doc("Payee Tax Profile", {"party": supplier})
		self.assertEqual((profile.backup_withholding, profile.backup_withholding_reason), (1, "IRS notice"))

	def test_missing_certification_or_bad_tin_is_refused(self):
		supplier = make_supplier("_Test W9 Refused")
		with freeze_time("2026-06-01"):
			token = new_request(supplier)
			self.assertRaises(frappe.ValidationError, sign, token, certified=0)
			self.assertRaises(frappe.ValidationError, sign, token, tin_value="12-345")
			self.assertRaises(frappe.ValidationError, sign, token, classification="LLC")
		self.assertEqual(frappe.db.get_value("W-9 Request", {"party": supplier}, "status"), "Sent")

	def test_bulk_request_reports_payees_without_email(self):
		with_email = make_supplier("_Test W9 Bulk Email", email="bulk@example.com")
		without = make_supplier("_Test W9 Bulk None")
		with patch.object(frappe, "sendmail"):
			result = w_9_request.request_w9s([with_email, without], company=payee_company())
		self.assertEqual((result["sent"], result["no_email"]), ([with_email], [without]))

	def test_a_guest_can_sign_through_the_endpoint(self):
		"""The guest path: the whitelisted method with its rate limit, as Guest."""
		supplier = make_supplier("_Test W9 Guest")
		with freeze_time("2026-06-01 10:00:00"):
			token = new_request(supplier)
			frappe.set_user("Guest")
			try:
				frappe.local.request_ip = "192.0.2.11"
				w9_portal.submit_w9(
					token=token,
					legal_name="Test Guest Payee",
					tin_value=TEST_SSN,
					tin_type="SSN",
					classification="Individual/sole proprietor",
					address_line1="1 Test Way",
					city="Denver",
					state="CO",
					pincode="80202",
					signed_name="Test Guest Payee",
					certified=1,
				)
			finally:
				frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("W-9 Request", {"party": supplier}, "status"), "Signed")

	def test_no_classification_gives_the_cause(self):
		supplier = make_supplier("_Test W9 No Class")
		with freeze_time("2026-06-01"):
			token = new_request(supplier)
			with self.assertRaises(frappe.ValidationError) as ctx:
				sign(token, classification=None)
		self.assertIn("line 3a", str(ctx.exception))

	def test_other_needs_its_text(self):
		supplier = make_supplier("_Test W9 Other")
		with freeze_time("2026-06-01"):
			token = new_request(supplier)
			self.assertRaises(frappe.ValidationError, sign, token, classification="Other")
			sign(token, classification="Other", other_classification="Test cooperative")
		profile = frappe.get_doc("Payee Tax Profile", {"party": supplier})
		self.assertEqual(profile.other_classification, "Test cooperative")

	def test_a_signed_request_cannot_be_opened_again(self):
		supplier = make_supplier("_Test W9 Reopen")
		with freeze_time("2026-06-01"):
			sign(new_request(supplier))
		request = frappe.get_doc("W-9 Request", {"party": supplier})
		request.status = "Sent"
		self.assertRaises(frappe.ValidationError, request.save, ignore_permissions=True)
