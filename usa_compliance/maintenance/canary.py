"""MNT-12: canary support. A site marked "Canary Site" with the consent of its owner sends anonymous
health counters once a day to the endpoint that the owner gives: the app version, the version of
each shipped data file, and counts (service calls that failed, by service; documents by status).
No name, amount, tax ID or address leaves the site. With no consent or no endpoint, nothing is sent.
"""

import hashlib
import json
import os

import frappe
import requests
from frappe.utils import add_days, now_datetime

from usa_compliance.sources import DATA_PATH

SERVICE = "Canary"
TIMEOUT = 30
# Documents counted by status (counts only)
COUNTED = ("IRIS Submission", "Unclaimed Property Report", "Payroll Journal Import", "Form 8300 Case")


def data_versions() -> dict:
	"""{data file: first 12 characters of its SHA-256}."""
	out = {}
	for name in sorted(os.listdir(DATA_PATH)):
		if name.endswith(".json"):
			# A file of the app itself (no user input in the path)
			with open(os.path.join(DATA_PATH, name), "rb") as fh:  # nosemgrep
				out[name] = hashlib.sha256(fh.read()).hexdigest()[:12]
	return out


def counters(now=None) -> dict:
	from usa_compliance import __version__

	since = add_days(now or now_datetime(), -1)
	failed = frappe.get_all(
		"US Service Log",
		filters={"status": "Failed", "creation": [">=", since]},
		fields=["service", {"COUNT": "*", "as": "count"}],
		group_by="service",
	)
	statuses = {}
	for doctype in COUNTED:
		if not frappe.db.exists("DocType", doctype):
			continue
		field = "status" if frappe.get_meta(doctype).has_field("status") else "docstatus"
		rows = frappe.get_all(doctype, fields=[field, {"COUNT": "*", "as": "count"}], group_by=field)
		statuses[doctype] = {str(r[field]): r.count for r in rows}
	return {
		"app_version": __version__,
		"data_versions": data_versions(),
		"failed_calls_last_day": {r.service: r.count for r in failed},
		"documents_by_status": statuses,
	}


def send_counters():
	"""Daily job."""
	from usa_compliance import service_log

	settings = frappe.get_single("USA Compliance Settings")
	if not (settings.canary_site and settings.canary_consent and settings.canary_endpoint):
		return None
	if not settings.canary_endpoint.startswith("https://"):
		return None
	payload = counters()
	body = json.dumps(payload, sort_keys=True)

	from urllib.parse import urlsplit

	# The log keeps the scheme and the host only: a token in the path or the query stays hidden
	parts = urlsplit(settings.canary_endpoint)
	origin = f"{parts.scheme}://{parts.hostname}"

	def send():
		try:
			response = requests.post(
				settings.canary_endpoint,
				data=body,
				headers={"Content-Type": "application/json"},
				timeout=TIMEOUT,
				allow_redirects=False,
			)
		except requests.RequestException as e:
			# The error text of requests holds the full URL: the log row gets the class only
			raise requests.RequestException(type(e).__name__) from None
		if not 200 <= response.status_code < 300:
			# The error text of requests holds the full URL: only the code goes to the log
			raise requests.HTTPError(f"HTTP {response.status_code}")
		# Only the status is kept: the answer of the endpoint is not shown to the users of the log
		return f"HTTP {response.status_code}"

	try:
		service_log.call(SERVICE, origin, body, send)
	except requests.RequestException:
		return None
	frappe.db.set_single_value("USA Compliance Settings", "canary_last_sent", now_datetime())
	return payload
