"""UX-06: the status words of the app and the colour of their pill, in one lookup. The boot gives the
same lookup to the desk (frappe.boot.usa_compliance.status), so Python and JS show the same pill;
a test keeps the lookup equal to the status options of the DocTypes. The list views of the app
DocTypes with a status take their indicator from the lookup too (public/js/status_list.bundle.js)."""

import frappe

DONE, OPEN, ATTENTION, PROBLEM, WORKING = "green", "gray", "orange", "red", "blue"

STATUS = {
	# Documents
	"Draft": OPEN,
	"Open": OPEN,
	"Ready": DONE,
	"Exception": PROBLEM,
	"Preparing": WORKING,
	"Review": ATTENTION,
	"Sent": WORKING,
	"Signed": DONE,
	"Posted": DONE,
	"Imported": DONE,
	"Processed": DONE,
	"Done": DONE,
	"Success": DONE,
	"Paid": DONE,
	"Filed": DONE,
	"Accepted": DONE,
	"Cleared": DONE,
	"Matched": DONE,
	"Valid": DONE,
	"Active": DONE,
	"Locked": DONE,
	"Explained": DONE,
	"Corrected": DONE,
	"Partly accepted": ATTENTION,
	"Result unknown": ATTENTION,
	"Expiring": ATTENTION,
	"Not received": ATTENTION,
	"On hold": ATTENTION,
	"Rejected": PROBLEM,
	"Failed": PROBLEM,
	"Expired": PROBLEM,
	"Revoked": PROBLEM,
	"Cancelled": OPEN,
	"Withdrawn": OPEN,
	# Steps of the batch pages
	"Missing form": ATTENTION,
	"Backup withholding": PROBLEM,
	"TIN not matched": ATTENTION,
	"Not reviewed": ATTENTION,
	"Self-assessed": DONE,
	"Not taxable": OPEN,
	# Payment runs and bank files (core Bank File status)
	"Needs approval": ATTENTION,
	"File made": DONE,
	"Created": WORKING,
	"Downloaded": DONE,
	"Submitted": WORKING,
	# Positive Pay lines
	"Issue": OPEN,
	"Void": ATTENTION,
}


def theme(status: str | None) -> str:
	return STATUS.get(status or "", OPEN)


def status_doctypes() -> list[str]:
	"""The DocTypes of the app (not child tables) that have a status field: their list views take
	the pill of the lookup."""
	modules = frappe.get_module_list("usa_compliance")
	doctypes = frappe.get_all(
		"DocType", filters={"module": ("in", modules), "istable": 0, "custom": 0}, pluck="name"
	)
	if not doctypes:
		return []
	return sorted(
		frappe.get_all(
			"DocField",
			filters={
				"parenttype": "DocType",
				"parent": ("in", doctypes),
				"fieldname": "status",
				"fieldtype": "Select",
			},
			pluck="parent",
		)
	)
