"""A log row for each call to an outside service (spec section 4.4): request, response, user, time
and duration. The row is written in the transaction of the caller. A job that rolls back after a
call writes all its log rows again with `write_run_again` and commits them."""

import time

import frappe
from frappe.utils import now_datetime

RESPONSE_LIMIT = 4096


def call(service: str, url: str, request: str, send):
	"""Run `send()` and log it. `send` returns the response text. An exception is logged and raised
	again."""
	started_at, start = now_datetime(), time.monotonic()
	try:
		response = send()
	except Exception as exc:
		duration = round(time.monotonic() - start, 3)
		remember_and_write(
			service, url, request, f"{type(exc).__name__}: {exc}", "Failed", started_at, duration
		)
		raise
	duration = round(time.monotonic() - start, 3)
	remember_and_write(service, url, request, response, "Success", started_at, duration)
	return response


def remember_and_write(*row):
	"""Write the row, and keep it for this request or job, so a rollback cannot lose it."""
	if not hasattr(frappe.local, "service_log_rows"):
		frappe.local.service_log_rows = []
	frappe.local.service_log_rows.append(row)
	write(*row)


def write(service, url, request, response, status, started_at, duration):
	frappe.get_doc(
		{
			"doctype": "US Service Log",
			"service": service,
			"url": url,
			"request": request,
			"response": (response or "")[:RESPONSE_LIMIT],
			"status": status,
			"user": frappe.session.user,
			"started_at": started_at,
			"duration": duration,
		}
	).insert(ignore_permissions=True)


def start_run():
	"""A job starts with no kept rows, so it writes again only the rows of its own run."""
	frappe.local.service_log_rows = []


def write_run_again():
	"""After a rollback: write again each log row of this request or job, failed or not."""
	for row in getattr(frappe.local, "service_log_rows", []):
		write(*row)
	frappe.local.service_log_rows = []
