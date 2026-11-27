"""INF-13: the IRIS A2A transport (Publication 5718, section 3; data/iris_a2a.json, SRC-IRS-16).

The client signs two JWTs with the RSA private key of the JWK of the API Client ID (RS256, kid in
the header; iss and sub the client ID, or sub the IRIS User ID for the user JWT; aud the token
endpoint; exp 15 minutes after iat, whole seconds; a unique jti), gets an access token with the JWT
bearer grant, posts a transmission as the multipart file "file" (text/xml, 100 MB at most) to the
intake endpoint, and posts a status request to the status endpoint.

The XML of a transmission follows the IRIS schemas and business rules of the tax year. The IRS gives
them only through its Secure Object Repository after the TCC is active (spec section 11, owner step
X2), so the app does not build that XML yet: `build_transmission` stops with BLOCKED:X2.

Tests never call the IRS: they replace the HTTP calls. Production is used only when the settings
say so; ATS is the IRS test system.
"""

import re
import time
import uuid

import frappe
import requests
from frappe import _

from usa_compliance.sources import load_data

TIMEOUT = 120
SERVICE = "IRIS A2A"


class NoAnswer(frappe.ValidationError):
	"""IRIS did not answer a call: the result of the call is not known."""


def post(url: str, described: str, logged_response, **kwargs):
	"""One POST to IRIS with a US Service Log row (spec 4.4). The row never holds a JWT, a token or
	the XML: `described` says what was sent and `logged_response` what to keep of the answer."""
	from usa_compliance import service_log

	kept = {}

	def send():
		kept["response"] = requests.post(url, timeout=TIMEOUT, **kwargs)
		return logged_response(kept["response"])

	try:
		service_log.call(SERVICE, url, described, send)
	except requests.RequestException as e:
		frappe.throw(
			_(
				"IRIS did not answer ({0}). The result is not known: check the status before you send again."
			).format(type(e).__name__),
			exc=NoAnswer,
			title=_("IRIS A2A"),
		)
	return kept["response"]


def rules() -> dict:
	return load_data("iris_a2a")["rows"][0]


class A2AClient:
	def __init__(self, client_id: str, user_id: str, kid: str, private_key: str, environment: str = "ATS"):
		if environment not in ("ATS", "Production"):
			frappe.throw(_("The IRIS environment is ATS or Production."), title=_("IRIS A2A"))
		self.client_id, self.user_id, self.kid = client_id, user_id, kid
		self.private_key, self.environment = private_key, environment
		self.access_token, self.expires_at = None, 0

	@classmethod
	def from_settings(cls):
		settings = frappe.get_single("USA Compliance Settings")
		if settings.iris_channel != "A2A":
			frappe.throw(_("Set the IRIS Channel of USA Compliance Settings to A2A."), title=_("IRIS A2A"))
		missing = [
			label
			for label, value in (
				(_("API Client ID"), settings.iris_api_client_id),
				(_("IRIS User ID"), settings.iris_user_id),
				(_("JWK Key ID (kid)"), settings.iris_jwk_kid),
			)
			if not value
		]
		path = frappe.conf.get("usa_iris_private_key_path")
		if not path:
			missing.append(_("the site configuration key usa_iris_private_key_path"))
		if missing:
			frappe.throw(_("IRIS A2A needs: {0}.").format(", ".join(missing)), title=_("IRIS A2A"))
		# The path is set by the operator in the site configuration, not by a user
		with open(path) as fh:  # nosemgrep
			key = fh.read()
		return cls(
			settings.iris_api_client_id,
			settings.iris_user_id,
			settings.iris_jwk_kid,
			key,
			settings.iris_environment,
		)

	def url(self, kind: str) -> str:
		return rules()[f"{kind}_url"][self.environment]

	def jwt(self, subject: str, now: int | None = None) -> str:
		"""One signed JWT of Pub 5718 section 3.1.2."""
		import jwt

		now = int(now if now is not None else time.time())
		claims = {
			"iss": self.client_id,
			"sub": subject,
			"aud": self.url("token"),
			"iat": now,
			"exp": now + int(rules()["jwt_lifetime_seconds"]),
			"jti": str(uuid.uuid4()),
		}
		return jwt.encode(
			claims, self.private_key, algorithm=rules()["jwt_algorithm"], headers={"kid": self.kid}
		)

	def token(self) -> str:
		"""An access token; a token that is still valid for a minute is used again."""
		if self.access_token and time.time() < self.expires_at - 60:
			return self.access_token
		data = {
			"grant_type": rules()["grant_type"],
			"assertion": self.jwt(self.user_id),
			"client_assertion_type": rules()["client_assertion_type"],
			"client_assertion": self.jwt(self.client_id),
		}
		response = post(
			self.url("token"),
			"POST token request (JWT bearer grant)",
			# A refusal holds no token: its body is kept; a 200 answer is not (it holds the token)
			lambda r: f"HTTP {r.status_code}" if r.status_code == 200 else f"HTTP {r.status_code}: {r.text}",
			data=data,
			headers={"Content-Type": "application/x-www-form-urlencoded"},
		)
		if response.status_code != 200:
			frappe.throw(
				_(
					"The IRS token endpoint refused the request ({0}): check the API Client ID, the kid, the key and the consent of the IRIS user."
				).format(response.status_code),
				title=_("IRIS A2A"),
			)
		try:
			body = response.json()
			self.access_token = body["access_token"]
		except (ValueError, KeyError):
			frappe.throw(_("The IRS token endpoint gave no access token."), title=_("IRIS A2A"))
		self.expires_at = time.time() + int(body.get("expires_in") or rules()["jwt_lifetime_seconds"])
		return self.access_token

	def check_size(self, xml: bytes):
		if len(xml) > int(rules()["max_file_bytes"]):
			frappe.throw(_("A transmission file is 100 MB at most: split the returns."), title=_("IRIS A2A"))

	def submit(self, xml: bytes, name: str = "transmission.xml") -> dict:
		"""Post one transmission. Returns {status_code, receipt_id, body}."""
		self.check_size(xml)
		response = post(
			self.url("intake"),
			f"POST intake {name} ({len(xml)} bytes)",
			lambda r: r.text,
			files={rules()["intake_file_field"]: (name, xml, rules()["intake_file_type"])},
			headers={"Authorization": f"Bearer {self.token()}", "Accept": "application/xml"},
		)
		return {
			"status_code": response.status_code,
			"receipt_id": element(response.text, "ReceiptId") if response.status_code == 200 else None,
			"body": response.text,
		}

	def status(self, request_xml: bytes) -> dict:
		"""Post one status or acknowledgement request. Returns {status_code, status, body}."""
		response = post(
			self.url("status"),
			f"POST status request ({len(request_xml)} bytes)",
			lambda r: r.text,
			data=request_xml,
			headers={
				"Authorization": f"Bearer {self.token()}",
				"Content-Type": "application/xml",
				"Accept": "application/xml",
			},
		)
		return {
			"status_code": response.status_code,
			"status": element(response.text, "TransmissionStatusCd"),
			"body": response.text,
		}


def element(xml: str, name: str) -> str | None:
	"""The text of the first element of the name (any namespace prefix, any letter case)."""
	match = re.search(rf"<(?:\w+:)?{name}\b[^>]*>([^<]*)</", xml or "", re.IGNORECASE)
	return match.group(1).strip() if match else None


def build_transmission(submission) -> bytes:
	"""The IRIS XML of a submission: it needs the schemas and business rules of the tax year."""
	frappe.throw(
		_(
			"BLOCKED:X2. The IRIS XML schemas of the tax year come from the IRS Secure Object Repository after the IRIS TCC is active. Until then, file {0} with the IRIS CSV."
		).format(submission),
		title=_("IRIS A2A"),
	)
