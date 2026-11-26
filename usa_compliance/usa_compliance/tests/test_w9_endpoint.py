"""PTP-03: the W-9 web form through a real request, as a visitor with no session."""

import frappe
from frappe.tests.test_api import FrappeAPITestCase
from frappe.utils import add_days, now_datetime

from usa_compliance.tests.payee_fixtures import TEST_SSN, make_supplier, payee_company
from usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request import token_hash

TOKEN = "test-w9-endpoint-token"
SUPPLIER = "_Test W9 Endpoint"
METHOD = "usa_compliance.us_payee_tax.w9_portal.submit_w9"


class TestW9Endpoint(FrappeAPITestCase):
	"""The request runs in another thread with its own connection, so the data is committed and
	removed again at the end."""

	def setUp(self):
		# The submit allows 10 calls an hour from one address; earlier runs of this test count.
		frappe.cache.delete_keys("rl:")
		company = payee_company()
		make_supplier(SUPPLIER)
		frappe.db.delete("W-9 Request", {"party": SUPPLIER})
		request = frappe.new_doc("W-9 Request")
		request.update(
			{
				"party_type": "Supplier",
				"party": SUPPLIER,
				"email": "payee@example.com",
				"status": "Sent",
				"company": company,
			}
		)
		request.token_hash = token_hash(TOKEN)
		request.sent_on = now_datetime()
		request.expires_on = add_days(now_datetime(), 30)
		request.set_new_name()
		request.db_insert()
		# The request thread reads the committed rows.
		frappe.db.commit()  # nosemgrep

	def tearDown(self):
		frappe.db.rollback()
		profile = frappe.db.get_value("Payee Tax Profile", {"party": SUPPLIER})
		frappe.db.delete("W-9 Request", {"party": SUPPLIER})
		if profile:
			frappe.delete_doc("Payee Tax Profile", profile, force=True, ignore_permissions=True)
		frappe.db.set_value("Supplier", SUPPLIER, "us_payee_tax_profile", None)
		# Removes the committed rows of the test.
		frappe.db.commit()  # nosemgrep

	def payload(self, **values):
		return {
			"token": TOKEN,
			"legal_name": "Test Endpoint Payee",
			"tin_value": TEST_SSN,
			"tin_type": "SSN",
			"classification": "Individual/sole proprietor",
			"address_line1": "1 Test Way",
			"city": "Denver",
			"state": "CO",
			"pincode": "80202",
			"signed_name": "Test Endpoint Payee",
			"certified": 1,
			**values,
		}

	def test_a_visitor_signs_through_the_api(self):
		response = self.post(self.method(METHOD), self.payload())
		self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("W-9 Request", {"party": SUPPLIER}, "status"), "Signed")
		again = self.post(self.method(METHOD), self.payload())
		self.assertEqual(again.status_code, 403)

	def test_a_bad_token_is_refused(self):
		response = self.post(self.method(METHOD), self.payload(token="not-a-token"))
		self.assertEqual(response.status_code, 403)
