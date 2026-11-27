"""LOC-09: "Verify for mailing" on a US address with the USPS Addresses 3.0 API (data/usps_addresses.json,
SRC-STL-03) and the company's own USPS developer credentials.

The USPS terms allow the API only for USPS mailing (spec sections 9 and 15), so there is no call on
save and no bulk check: the user asks for one address when it is used for mail. The app shows the
USPS form of the address; the user takes it or keeps the address. The USPS result stays on the
server for 10 minutes for that version of the address, and only that result can be taken. The
response fields are read by the names of the request parameters of the stored source
(streetAddress, secondaryAddress, city, state, ZIPCode, ZIPPlus4); the first live call with the
credentials of owner step X6 confirms them. Each call writes a US Service Log row with no secret and
no token; a failed call keeps its row.
"""

import re
import time

import frappe
import requests
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import now_datetime
from frappe.utils.password import get_decrypted_password

from usa_compliance.scope import US_COUNTRY
from usa_compliance.sources import load_data

TIMEOUT = 30
SERVICE = "USPS"
# A USPS result can be taken for ten minutes (an app setting, not a tax value)
RESULT_SECONDS = 10 * 60
ADDRESS_FIELDS = ("address_line1", "address_line2", "city", "us_state_code", "pincode")


def rules() -> dict:
	return load_data("usps_addresses")["rows"][0]


def fail(message: str):
	"""Stop with the message and keep the log rows of the request (its rollback would remove them)."""
	from usa_compliance import service_log

	frappe.db.rollback()
	service_log.write_run_again()
	frappe.db.commit()  # nosemgrep
	frappe.throw(message, title=_("USPS"))


def call(method: str, url: str, described: str, logged_response, **kwargs):
	from usa_compliance import service_log

	kept = {}

	def send():
		kept["response"] = requests.request(method, url, timeout=TIMEOUT, **kwargs)
		return logged_response(kept["response"])

	try:
		service_log.call(SERVICE, url, described, send)
	except requests.RequestException as e:
		fail(_("USPS did not answer ({0}). Try again later.").format(type(e).__name__))
	return kept["response"]


def client_id() -> str | None:
	return frappe.db.get_single_value("USA Compliance Settings", "usps_client_id")


def token() -> str:
	user = client_id()
	secret = get_decrypted_password(
		"USA Compliance Settings", "USA Compliance Settings", "usps_client_secret", raise_exception=False
	)
	if not user or not secret:
		frappe.throw(
			_("Enter the USPS Client ID and Client Secret in USA Compliance Settings."), title=_("USPS")
		)
	key = f"usa_usps_token:{user}"
	cache = frappe.cache.get_value(key)
	if cache and cache.get("expires_at", 0) > time.time() + 60:
		return cache["access_token"]
	response = call(
		"POST",
		rules()["token_url"],
		"POST token request (client credentials)",
		# A refusal holds no token: its body is kept; a 200 answer is not (it holds the token)
		lambda r: f"HTTP {r.status_code}" if r.status_code == 200 else f"HTTP {r.status_code}: {r.text}",
		json={"client_id": user, "client_secret": secret, "grant_type": rules()["grant_type"]},
	)
	if response.status_code != 200:
		fail(
			_("USPS refused the credentials ({0}). Check the USPS Client ID and Secret.").format(
				response.status_code
			)
		)
	try:
		body = response.json()
		value = {
			"access_token": body["access_token"],
			"expires_at": time.time() + int(body.get("expires_in") or 0),
		}
	except (ValueError, KeyError):
		fail(_("USPS gave no access token."))
	frappe.cache.set_value(key, value, expires_in_sec=max(int(body.get("expires_in") or 0) - 60, 60))
	return value["access_token"]


def in_scope(doc) -> bool:
	return doc.country == US_COUNTRY and bool(frappe.db.exists("Company", {"country": US_COUNTRY}))


def result_key(address: str) -> str:
	return f"usa_usps_result:{frappe.session.user}:{address}"


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60 * 60, ip_based=False, user_based=True)
def verify_for_mailing(address: str) -> dict:
	"""The USPS form of the saved address (not saved yet)."""
	doc = frappe.get_doc("Address", address)
	doc.check_permission("write")
	if not in_scope(doc):
		frappe.throw(_("USPS verifies US addresses only."), title=_("USPS"))
	zip_code = re.sub(r"\D", "", doc.pincode or "")
	params = {
		"streetAddress": doc.address_line1,
		"secondaryAddress": doc.address_line2 or None,
		"city": doc.city,
		"state": doc.get("us_state_code") or doc.state,
		"ZIPCode": zip_code[:5] or None,
		"ZIPPlus4": zip_code[5:9] if len(zip_code) == 9 else None,
	}
	query = {k: v for k, v in params.items() if v and k in rules()["address_params"]}

	def ask():
		return call(
			"GET",
			rules()["address_url"],
			f"GET address of {doc.name}",
			lambda r: r.text,
			params=query,
			headers={"accept": "application/json", "authorization": f"Bearer {token()}"},
		)

	response = ask()
	if response.status_code == 401:
		# The cached token is no longer valid: one new token, one more try
		frappe.cache.delete_value(f"usa_usps_token:{client_id()}")
		response = ask()
	if response.status_code in (400, 404):
		fail(
			_("USPS did not find this address ({0}). Check the street, the city and the state.").format(
				response.status_code
			)
		)
	if response.status_code == 429:
		fail(_("USPS has the most calls for now of these credentials. Try again later."))
	if response.status_code != 200:
		fail(_("USPS could not check the address ({0}). Try again later.").format(response.status_code))
	try:
		found = (response.json() or {}).get("address") or {}
	except ValueError:
		found = {}
	if not found.get("streetAddress"):
		fail(_("USPS gave no address."))
	zip_found = found.get("ZIPCode") or ""
	if found.get("ZIPPlus4"):
		zip_found = f"{zip_found}-{found['ZIPPlus4']}"
	result = {
		"address_line1": found.get("streetAddress"),
		"address_line2": found.get("secondaryAddress"),
		"city": found.get("city"),
		"us_state_code": found.get("state"),
		"pincode": zip_found,
	}
	# The result is for this version of the address only
	frappe.cache.set_value(
		result_key(address), {**result, "modified": str(doc.modified)}, expires_in_sec=RESULT_SECONDS
	)
	return result


@frappe.whitelist(methods=["POST"])
def use_usps_form(address: str) -> None:
	"""The user takes the USPS form that the server got for this version of the address."""
	doc = frappe.get_doc("Address", address)
	doc.check_permission("write")
	result = frappe.cache.get_value(result_key(address))
	if not result or result.get("modified") != str(doc.modified):
		frappe.throw(
			_("Verify the address for mailing again: it changed or the check is old."), title=_("USPS")
		)
	for field in ADDRESS_FIELDS:
		doc.set(field, result.get(field) or "")
	doc.us_usps_verified_on = now_datetime()
	doc.flags.usps_form = True
	doc.save()
	frappe.cache.delete_value(result_key(address))


def clear_stale_check(doc, method=None):
	"""Address validate: only "Verify for mailing" sets "USPS Verified On" (a value sent with a save
	is cleared), and a change of the address after the check clears it."""
	if not doc.get("us_usps_verified_on") or doc.flags.usps_form:
		return
	if doc.is_new() or doc.has_value_changed("us_usps_verified_on"):
		doc.us_usps_verified_on = None
	elif any(doc.has_value_changed(field) for field in ADDRESS_FIELDS):
		doc.us_usps_verified_on = None
