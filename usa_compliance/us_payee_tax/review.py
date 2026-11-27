"""UX-03, PTP-01 to PTP-05: the batch page of the payee tax profiles. The tabs partition the profiles
by the first open step: Missing form, Backup withholding, TIN not matched, Ready (and All)."""

import frappe
from frappe import _

from usa_compliance.scope import area_enabled

ROW_LIMIT = 500
STATES = ("Missing form", "Backup withholding", "TIN not matched", "Ready")
NOT_MATCHED = ("Not matched", "Not issued", "Invalid request")


def state_of(row) -> str:
	if not row.signed_on:
		return "Missing form"
	if row.backup_withholding:
		return "Backup withholding"
	if row.form == "W-9" and row.tin_match_status in NOT_MATCHED:
		return "TIN not matched"
	return "Ready"


FIELDS = [
	"name",
	"party_type",
	"party",
	"legal_name",
	"form",
	"signed_on",
	"tin_masked",
	"tin_match_status",
	"backup_withholding",
	"backup_withholding_reason",
]


def state_filters(state: str) -> list:
	"""The filters of a tab (the same partition as state_of)."""
	signed = ["signed_on", "is", "set"]
	not_matched = [
		["form", "=", "W-9"],
		["tin_match_status", "in", list(NOT_MATCHED)],
		["backup_withholding", "=", 0],
	]
	return {
		"Missing form": [["signed_on", "is", "not set"]],
		"Backup withholding": [signed, ["backup_withholding", "=", 1]],
		"TIN not matched": [signed, *not_matched],
		# Ready: signed, no backup withholding, and not a W-9 with a TIN that did not match (READY_OR)
		"Ready": [signed, ["backup_withholding", "=", 0]],
	}.get(state, [])


# Ready is not "TIN not matched": the form is not a W-9, or the TIN match status is not a no
READY_OR = [
	["form", "!=", "W-9"],
	["form", "is", "not set"],
	["tin_match_status", "not in", list(NOT_MATCHED)],
	["tin_match_status", "is", "not set"],
]


@frappe.whitelist(methods=["GET"])
def get_payee_tax_review(state: str | None = None) -> dict:
	frappe.has_permission("Payee Tax Profile", "read", throw=True)
	if not area_enabled("payee_tax"):
		return {"applies": False}

	def count(filters):
		return frappe.get_list("Payee Tax Profile", filters=filters, fields=[{"COUNT": "*", "as": "n"}])[0].n

	total = count([])
	counts = {s: count(state_filters(s)) for s in STATES[:3]}
	counts["Ready"] = total - sum(counts.values())
	if state in STATES:
		rows = frappe.get_list(
			"Payee Tax Profile",
			filters=state_filters(state),
			or_filters=READY_OR if state == "Ready" else None,
			fields=FIELDS,
			order_by="modified desc",
			limit=ROW_LIMIT + 1,
		)
	else:
		rows = frappe.get_list(
			"Payee Tax Profile", fields=FIELDS, order_by="modified desc", limit=ROW_LIMIT + 1
		)
	for row in rows:
		row.state = state_of(row)
	return {
		"applies": True,
		"counts": counts,
		"total": total,
		"rows": rows[:ROW_LIMIT],
		"limited": len(rows) > ROW_LIMIT,
		"can_request": frappe.has_permission("W-9 Request", "create"),
		"states": {s: _(s) for s in STATES},
	}
