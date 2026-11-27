"""P12 (INF-13, INF-17, LOC-09): the IRIS A2A transport and the USPS address check, with the HTTP
calls replaced. A guard makes any HTTP call that a test does not replace fail (L-019): the tests
never call the IRS or USPS. The live runs need owner steps X2 and X6 (BLOCKED.md)."""

from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.utils import make_company, set_area, source
from usa_compliance.us_information_returns import iris_a2a

COMPANY = "_Test Live Services Co"


def rsa_key() -> tuple[str, object]:
	from cryptography.hazmat.primitives import serialization
	from cryptography.hazmat.primitives.asymmetric import rsa

	key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
	pem = key.private_bytes(
		serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
	).decode()
	return pem, key.public_key()


def response(status=200, json=None, text=""):
	r = MagicMock()
	r.status_code, r.text = status, text
	r.json.return_value = json or {}
	return r


def no_network(*args, **kwargs):
	raise AssertionError("A test made an HTTP call that it did not replace")


class TestLiveServices(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_payee_tax", True)
		make_company(COMPANY, abbr="_TLS")
		cls.pem, cls.public = rsa_key()

	def setUp(self):
		guard = patch.object(requests.Session, "request", side_effect=no_network)
		guard.start()
		self.addCleanup(guard.stop)

	def client(self):
		return iris_a2a.A2AClient("_test-client-id", "dasmith-345870", "kid-1", self.pem, "ATS")

	@source("SRC-IRS-16")
	def test_the_jwts_of_pub_5718(self):
		"""INF-13: RS256 with the kid, iss the client ID, sub the client or the IRIS user, aud the
		token endpoint, exp 15 minutes after iat, a jti."""
		import jwt

		token = self.client().jwt("dasmith-345870", now=1800000000)
		self.assertEqual(jwt.get_unverified_header(token), {"alg": "RS256", "kid": "kid-1", "typ": "JWT"})
		claims = jwt.decode(
			token,
			self.public,
			algorithms=["RS256"],
			audience="https://api.alt.www4.irs.gov/auth/oauth/v2/token",
			options={"verify_exp": False, "verify_iat": False, "verify_nbf": False},
		)
		self.assertEqual(
			(claims["iss"], claims["sub"], claims["exp"] - claims["iat"]),
			("_test-client-id", "dasmith-345870", 900),
		)
		self.assertTrue(claims["jti"])

	@source("SRC-IRS-16")
	def test_token_submit_and_status_on_ats(self):
		"""INF-13: the JWT bearer grant, the multipart file of the intake, the receipt and status;
		a log row for each call, with no token and no JWT."""
		client = self.client()
		calls = []

		def post(url, **kwargs):
			calls.append((url, kwargs))
			if url.endswith("/token"):
				return response(json={"access_token": "abc", "token_type": "Bearer", "expires_in": 900})
			if url.endswith("intake-acceptance"):
				return response(
					text="<ns2:ReceiptIdGrp><ns2:ReceiptId>2027-12345678901</ns2:ReceiptId></ns2:ReceiptIdGrp>"
				)
			return response(
				text="<TransStatusOrAckResponse><TransmissionStatusCd>Accepted</TransmissionStatusCd></TransStatusOrAckResponse>"
			)

		logs = frappe.db.count("US Service Log", {"service": "IRIS A2A"})
		with patch.object(iris_a2a.requests, "post", side_effect=post):
			sent = client.submit(b"<IRTransmission/>", "test.xml")
			status = client.status(b"<request/>")
		token_url, token_call = calls[0]
		self.assertEqual(token_url, "https://api.alt.www4.irs.gov/auth/oauth/v2/token")
		self.assertEqual(token_call["data"]["grant_type"], "urn:ietf:params:oauth:grant-type:jwt-bearer")
		self.assertEqual(
			token_call["data"]["client_assertion_type"],
			"urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
		)
		intake_url, intake_call = calls[1]
		self.assertEqual(
			intake_url, "https://api.alt.www4.irs.gov/IRIntakeAcceptanceA2A/1.0/irisa2a/v1/intake-acceptance"
		)
		self.assertEqual(intake_call["files"]["file"], ("test.xml", b"<IRTransmission/>", "text/xml"))
		self.assertEqual(intake_call["headers"]["Authorization"], "Bearer abc")
		self.assertEqual(sent["receipt_id"], "2027-12345678901")
		self.assertEqual(status["status"], "Accepted")
		# One token for both calls (valid for 15 minutes)
		self.assertEqual(len([c for c in calls if c[0].endswith("/token")]), 1)
		rows = frappe.get_all(
			"US Service Log",
			{"service": "IRIS A2A"},
			["request", "response"],
			order_by="creation desc",
			limit=3,
		)
		self.assertEqual(frappe.db.count("US Service Log", {"service": "IRIS A2A"}), logs + 3)
		self.assertFalse(any("abc" in r.response or "eyJ" in r.request for r in rows))
		self.assertRaisesRegex(
			frappe.ValidationError, "100 MB", client.submit, b"x" * (100 * 1024 * 1024 + 1)
		)

	def test_a2a_needs_settings_an_authorization_and_the_schemas(self):
		"""INF-13: the settings, a signed authorization of the company, tax year and transmitter, then
		BLOCKED:X2."""
		from usa_compliance.us_information_returns.doctype.iris_filing_authorization.iris_filing_authorization import (
			check_authorized,
		)

		settings = frappe.get_single("USA Compliance Settings")
		settings.iris_channel = "A2A"
		settings.save()
		self.assertRaisesRegex(frappe.ValidationError, "API Client ID", iris_a2a.A2AClient.from_settings)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"IRIS Filing Authorization",
			check_authorized,
			COMPANY,
			2026,
			"Own IRIS TCC",
		)
		auth = frappe.get_doc(
			{
				"doctype": "IRIS Filing Authorization",
				"company": COMPANY,
				"tax_year": 2026,
				"transmitter": "Own IRIS TCC",
				"signer_name": "Pat Doe",
				"signer_title": "CFO",
			}
		).insert()
		self.assertIn(COMPANY, auth.authorization_text)
		self.assertRaisesRegex(frappe.ValidationError, "Sign This Authorization", auth.submit)
		auth.reload()
		auth.signed = 1
		auth.submit()
		self.assertEqual(auth.signed_by, frappe.session.user)
		check_authorized(COMPANY, 2026, "Own IRIS TCC")
		# Review 1 M1: the authorization is for its transmitter only
		self.assertRaises(frappe.ValidationError, check_authorized, COMPANY, 2026, "Frappe IRIS service")
		self.assertRaisesRegex(
			frappe.ValidationError, "BLOCKED:X2", iris_a2a.build_transmission, "IRIS-2026-00001"
		)

	def submission(self) -> str:
		"""A submitted A2A submission, written directly (its rows are not needed for the send)."""
		doc = frappe.get_doc(
			{
				"doctype": "IRIS Submission",
				"company": COMPANY,
				"tax_year": 2026,
				"form": "1099-NEC",
				"kind": "Original",
				"channel": "A2A",
				"status": "Draft",
			}
		)
		doc.name = f"_TEST-IRIS-A2A-{frappe.generate_hash(length=6)}"
		doc.docstatus = 1
		doc.db_insert()
		return doc.name

	def test_send_by_a2a_once(self):
		"""Review 1 B1, B2: a draft is not sent; a sent submission is not sent again; a call with no
		answer is kept as Result unknown."""
		frappe.get_doc(
			{
				"doctype": "IRIS Filing Authorization",
				"company": COMPANY,
				"tax_year": 2026,
				"transmitter": "Own IRIS TCC",
				"signer_name": "Pat Doe",
				"signer_title": "CFO",
				"signed": 1,
			}
		).insert().submit()
		name = self.submission()

		def post(url, **kwargs):
			if url.endswith("/token"):
				return response(json={"access_token": "abc", "expires_in": 900})
			return response(text="<ReceiptId>2027-55555555555</ReceiptId>")

		with (
			patch.object(iris_a2a, "build_transmission", return_value=b"<IRTransmission/>"),
			patch.object(iris_a2a.A2AClient, "from_settings", return_value=self.client()),
			patch.object(iris_a2a.requests, "post", side_effect=post),
			patch.object(frappe.db, "commit"),
		):
			draft = frappe.get_doc("IRIS Submission", name)
			draft.docstatus = 0
			self.assertRaisesRegex(frappe.ValidationError, "Submit the submission", draft.send_by_a2a)
			frappe.get_doc("IRIS Submission", name).send_by_a2a()
			self.assertEqual(
				frappe.db.get_value("IRIS Submission", name, ["status", "receipt_id"]),
				("Sent", "2027-55555555555"),
			)
			again = frappe.get_doc("IRIS Submission", name)
			self.assertRaisesRegex(frappe.ValidationError, "do not send it again", again.send_by_a2a)
		frappe.db.set_value("IRIS Submission", name, {"status": "Draft", "receipt_id": None})

		def timeout(url, **kwargs):
			if url.endswith("/token"):
				return response(json={"access_token": "abc", "expires_in": 900})
			raise requests.Timeout("no answer")

		with (
			patch.object(iris_a2a, "build_transmission", return_value=b"<IRTransmission/>"),
			patch.object(iris_a2a.A2AClient, "from_settings", return_value=self.client()),
			patch.object(iris_a2a.requests, "post", side_effect=timeout),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
			patch("usa_compliance.service_log.write_run_again"),
		):
			doc = frappe.get_doc("IRIS Submission", name)
			self.assertRaisesRegex(frappe.ValidationError, "not known", doc.send_by_a2a)
		self.assertEqual(frappe.db.get_value("IRIS Submission", name, "status"), "Result unknown")

	@source("SRC-STL-03")
	def test_verify_for_mailing(self):
		"""LOC-09: one call on request, the USPS form shown, taken by the user; log rows with no
		secret; a later edit clears the stamp."""
		from usa_compliance import us_locale_usps

		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "_Test USPS",
				"address_type": "Billing",
				"address_line1": "3120 m st",
				"address_line2": "nw",
				"city": "washington",
				"country": "United States",
				"us_state_code": "DC",
				"pincode": "20007",
				"links": [{"link_doctype": "Company", "link_name": COMPANY}],
			}
		).insert()
		settings = frappe.get_single("USA Compliance Settings")
		settings.usps_client_id = "_test-usps-id"
		settings.usps_client_secret = "_test-usps-secret"
		settings.save()
		frappe.cache.delete_value("usa_usps_token:_test-usps-id")
		posts, gets = [], []

		def request(method, url, **kwargs):
			if method == "POST":
				posts.append((url, kwargs))
				return response(json={"access_token": "usps-token", "expires_in": 28800})
			gets.append((url, kwargs))
			return response(
				json={
					"address": {
						"streetAddress": "3120 M ST NW",
						"city": "WASHINGTON",
						"state": "DC",
						"ZIPCode": "20007",
						"ZIPPlus4": "3701",
					}
				},
				text="{}",
			)

		logs = frappe.db.count("US Service Log", {"service": "USPS"})
		with patch.object(us_locale_usps.requests, "request", side_effect=request):
			usps = us_locale_usps.verify_for_mailing(address.name)
		self.assertEqual(posts[0][0], "https://apis.usps.com/oauth2/v3/token")
		self.assertEqual(posts[0][1]["json"]["grant_type"], "client_credentials")
		self.assertEqual(gets[0][0], "https://apis.usps.com/addresses/v3/address")
		self.assertEqual(gets[0][1]["params"]["streetAddress"], "3120 m st")
		self.assertEqual(gets[0][1]["headers"]["authorization"], "Bearer usps-token")
		self.assertEqual((usps["address_line1"], usps["pincode"]), ("3120 M ST NW", "20007-3701"))
		rows = frappe.get_all(
			"US Service Log", {"service": "USPS"}, ["request", "response"], order_by="creation desc", limit=2
		)
		self.assertEqual(frappe.db.count("US Service Log", {"service": "USPS"}), logs + 2)
		self.assertFalse(
			any(
				"_test-usps-secret" in (r.request + r.response) or "usps-token" in (r.request + r.response)
				for r in rows
			)
		)
		self.assertEqual(frappe.db.get_value("Address", address.name, "address_line1"), "3120 m st")
		us_locale_usps.use_usps_form(address.name)
		address.reload()
		self.assertEqual((address.address_line1, address.pincode), ("3120 M ST NW", "20007-3701"))
		self.assertTrue(address.us_usps_verified_on)
		self.assertRaisesRegex(frappe.ValidationError, "again", us_locale_usps.use_usps_form, address.name)
		address.address_line1 = "3122 M ST NW"
		address.save()
		self.assertFalse(address.us_usps_verified_on)
		# Review 3 m3: a stamp sent with a save is cleared
		address.us_usps_verified_on = "2026-11-01 10:00:00"
		address.save()
		self.assertFalse(address.us_usps_verified_on)
		frappe.cache.delete_value("usa_usps_token:_test-usps-id")

	def test_send_failures_before_and_after_the_intake(self):
		"""Review 2 M1, M2: a token refusal sends nothing and leaves the submission to send; an
		answer with no Receipt ID is kept as Result unknown."""
		frappe.get_doc(
			{
				"doctype": "IRIS Filing Authorization",
				"company": COMPANY,
				"tax_year": 2026,
				"transmitter": "Own IRIS TCC",
				"signer_name": "Pat Doe",
				"signer_title": "CFO",
				"signed": 1,
			}
		).insert().submit()
		name = self.submission()
		posts = []

		def refuse(url, **kwargs):
			posts.append(url)
			return response(status=401, text='{"error": "invalid_client"}')

		with (
			patch.object(iris_a2a, "build_transmission", return_value=b"<IRTransmission/>"),
			patch.object(iris_a2a.A2AClient, "from_settings", return_value=self.client()),
			patch.object(iris_a2a.requests, "post", side_effect=refuse),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
			patch("usa_compliance.service_log.write_run_again") as again,
		):
			doc = frappe.get_doc("IRIS Submission", name)
			self.assertRaisesRegex(frappe.ValidationError, "token endpoint refused", doc.send_by_a2a)
			# Review 3 M2: the log row of the refused token call is kept
			again.assert_called_once()
		self.assertEqual([p.rsplit("/", 1)[-1] for p in posts], ["token"])
		self.assertEqual(frappe.db.get_value("IRIS Submission", name, "status"), "Draft")
		log = frappe.get_all(
			"US Service Log", {"service": "IRIS A2A"}, ["response"], order_by="creation desc", limit=1
		)
		self.assertIn("invalid_client", log[0].response)

		def no_receipt(url, **kwargs):
			if url.endswith("/token"):
				return response(json={"access_token": "abc", "expires_in": 900})
			return response(text="<Other/>")

		with (
			patch.object(iris_a2a, "build_transmission", return_value=b"<IRTransmission/>"),
			patch.object(iris_a2a.A2AClient, "from_settings", return_value=self.client()),
			patch.object(iris_a2a.requests, "post", side_effect=no_receipt),
			patch.object(frappe.db, "commit"),
		):
			frappe.get_doc("IRIS Submission", name).send_by_a2a()
		self.assertEqual(frappe.db.get_value("IRIS Submission", name, "status"), "Result unknown")

	def test_an_a2a_submission_is_sent_only_with_a_receipt(self):
		"""Review 2 B1: the submit of an A2A submission does not mark its forms Sent."""
		from usa_compliance.us_information_returns.doctype.iris_submission.iris_submission import (
			IRISSubmission,
		)

		doc = frappe.get_doc(
			{
				"doctype": "IRIS Submission",
				"company": COMPANY,
				"tax_year": 2026,
				"form": "1099-NEC",
				"kind": "Original",
				"channel": "A2A",
				"status": "Draft",
			}
		)
		with (
			patch.object(IRISSubmission, "set_record_status") as records,
			patch.object(IRISSubmission, "update_year") as year,
		):
			IRISSubmission.on_submit(doc)
		records.assert_not_called()
		year.assert_not_called()
		self.assertEqual(doc.status, "Draft")

	def test_a_failed_usps_call_keeps_its_log(self):
		"""Review 2 M3, m1: a USPS failure keeps its log row; a 401 gets a new token and one more try."""
		from usa_compliance import us_locale_usps

		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": "_Test USPS 404",
				"address_type": "Billing",
				"address_line1": "1 Nowhere Rd",
				"city": "Nowhere",
				"country": "United States",
				"us_state_code": "DC",
				"pincode": "20001-1234",
				"links": [{"link_doctype": "Company", "link_name": COMPANY}],
			}
		).insert()
		settings = frappe.get_single("USA Compliance Settings")
		settings.usps_client_id = "_test-usps-id"
		settings.usps_client_secret = "_test-usps-secret"
		settings.save()
		frappe.cache.delete_value("usa_usps_token:_test-usps-id")
		answers = iter([401, 404])
		gets = []

		def request(method, url, **kwargs):
			if method == "POST":
				return response(json={"access_token": "usps-token", "expires_in": 28800})
			gets.append(kwargs["params"])
			return response(status=next(answers), text='{"error": "not found"}')

		with (
			patch.object(us_locale_usps.requests, "request", side_effect=request),
			patch.object(frappe.db, "rollback") as rollback,
			patch.object(frappe.db, "commit"),
			patch("usa_compliance.service_log.write_run_again") as again,
		):
			self.assertRaisesRegex(
				frappe.ValidationError, "did not find", us_locale_usps.verify_for_mailing, address.name
			)
		self.assertEqual(len(gets), 2)
		self.assertEqual((gets[0]["ZIPCode"], gets[0]["ZIPPlus4"]), ("20001", "1234"))
		rollback.assert_called_once()
		again.assert_called_once()
		frappe.cache.delete_value("usa_usps_token:_test-usps-id")
