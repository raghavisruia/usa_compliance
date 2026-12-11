"""UX-03, PTP-01 to PTP-05: the batch page of the payees (the suppliers and shareholders with a tax
form on file). The tabs partition the payees by the first open step: Missing form, Backup
withholding, TIN not matched, Ready (and All)."""

import frappe
from frappe import _

from usa_compliance.scope import area_enabled
from usa_compliance.us_payee_tax.payee import can_read_payees, get_payees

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
	if not can_read_payees():
		frappe.throw(_("You cannot read suppliers or shareholders."), frappe.PermissionError)
	if not area_enabled("payee_tax"):
		return {"applies": False}

	def count(filters):
		return len(get_payees(filters))

	total = count([])
	counts = {s: count(state_filters(s)) for s in STATES[:3]}
	counts["Ready"] = total - sum(counts.values())
	if state in STATES:
		rows = get_payees(
			state_filters(state),
			FIELDS,
			or_filters=READY_OR if state == "Ready" else None,
			limit=ROW_LIMIT + 1,
		)
	else:
		rows = get_payees(fields=FIELDS, limit=ROW_LIMIT + 1)
	for row in rows:
		row.state = state_of(row)
		# One key for the selection of the page: a supplier and a shareholder can share a name.
		row.name = f"{row.party_type}::{row.party}"
	return {
		"applies": True,
		"counts": counts,
		"total": total,
		"rows": rows[:ROW_LIMIT],
		"limited": len(rows) > ROW_LIMIT,
		"can_request": frappe.has_permission("W-9 Request", "create"),
		"states": {s: _(s) for s in STATES},
	}
