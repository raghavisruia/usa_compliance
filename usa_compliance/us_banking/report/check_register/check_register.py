"""CHK-09: the checks of a bank account by status, with aging and the gap alert.

Status of a check: Outstanding (issued, not cleared), Cleared, Stopped (stop payment recorded),
Stale (outstanding more than six months, UCC 4-404), Voided, Spoiled. The gap alert lists each free
number below the highest used number of its book: a skipped check.
"""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate, nowdate

from usa_compliance.us_banking.checks import is_stale, stop_lapses_on

VIEWS = ("All", "Outstanding", "Cleared", "Stopped", "Stale", "Voided", "Spoiled")
OPEN = ("Outstanding", "Stopped", "Stale")
BUCKETS = ((90, "0-90"), (180, "91-180"))


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Select the company."), title=_("Check Register"))
	frappe.has_permission("Company", "read", filters.company, throw=True)
	as_on = getdate(filters.as_on or nowdate())
	cheques = get_cheques(filters)
	by_name = {c.name: c for c in cheques}
	rows = [row(c, as_on) for c in cheques if in_register(c, as_on, by_name)]
	view = filters.view or "All"
	if view != "All":
		rows = [r for r in rows if r["check_status"] == view]
	gaps = gap_alert(cheques)
	message = (
		_("Skipped checks (free numbers below a used one): {0}").format(", ".join(gaps)) if gaps else None
	)
	if not rows and not message:
		message = _(
			"No check is written by this date for these filters. A check shows here once a payment by check is printed on the Print Checks page."
		)
	return columns(), rows, message, None, summary(rows)


def in_register(c, as_on, by_name) -> bool:
	"""Whether the cheque was written by the "as on" date. A free number is not; a cheque dated later
	is not; a cheque of a cancelled, unused book never was; a reissue counts from the spoil of the cheque
	it replaces, so a payment is never listed twice."""
	if c.status == "Available":
		return False
	if c.cheque_date and getdate(c.cheque_date) > as_on:
		return False
	if c.docstatus == 2 and not c.payment_entry and not c.cancellation_reason:
		return False
	replaced = by_name.get(c.reissue_of)
	return not (replaced and getdate(cancelled_on(replaced)) > as_on)


def get_cheques(filters):
	conditions = {"company": filters.company, "docstatus": ("!=", 0)}
	if filters.bank_account:
		conditions["bank_account"] = filters.bank_account
	# Only the cheques the user may read (bank account user permissions apply)
	cheques = frappe.get_list(
		"Cheque",
		conditions,
		[
			"name",
			"cheque_no",
			"cheque_book",
			"bank_account",
			"status",
			"docstatus",
			"cancellation_reason",
			"payment_entry",
			"party_name",
			"cheque_date",
			"amount",
			"stop_payment_date",
			"modified",
			"reissue_of",
		],
		order_by="cheque_book, cheque_no",
	)
	cleared = dict(
		frappe.get_all(
			"Payment Entry",
			{"name": ("in", [c.payment_entry for c in cheques if c.payment_entry] or [""])},
			["name", "clearance_date"],
			as_list=True,
		)
	)
	for c in cheques:
		c.clearance_date = cleared.get(c.payment_entry)
	return cheques


# A cheque cancelled for one of these reasons was reissued: its payment stands (core spoil_cheque)
REISSUED = ("Spoiled", "Stale", "Lost")


def check_status(c, as_on) -> str:
	"""The status of a cheque on the date `as_on`: a later clearance or cancel does not count yet."""
	if c.docstatus == 2 and getdate(cancelled_on(c)) <= as_on:
		return "Spoiled" if c.cancellation_reason in REISSUED else "Voided"
	if c.clearance_date and getdate(c.clearance_date) <= as_on:
		return "Cleared"
	# A stop order counts from its date until it lapses (UCC 4-403)
	if c.stop_payment_date and getdate(c.stop_payment_date) <= as_on <= stop_lapses_on(c.stop_payment_date):
		return "Stopped"
	if is_stale(c.cheque_date, as_on):
		return "Stale"
	return "Outstanding"


def cancelled_on(c):
	"""The date a voided cheque counts from: the date its payment was reversed on, else the cancel."""
	if c.payment_entry and c.cancellation_reason not in REISSUED:
		reversed_on = frappe.db.get_value(
			"GL Entry",
			{"voucher_no": c.payment_entry, "remarks": ("like", "On cancellation of%")},
			"posting_date",
		)
		if reversed_on:
			return reversed_on
	return c.modified


def row(c, as_on) -> dict:
	status = check_status(c, as_on)
	days = date_diff(as_on, c.cheque_date) if c.cheque_date and status in OPEN else None
	return {
		"cheque_no": c.cheque_no,
		"cheque_date": c.cheque_date,
		"party_name": c.party_name,
		"amount": c.amount,
		"check_status": status,
		"clearance_date": c.clearance_date,
		"days": days,
		"aging": aging(days),
		"stop_payment_date": c.stop_payment_date,
		"reason": c.cancellation_reason,
		"payment_entry": c.payment_entry,
		"cheque": c.name,
		"bank_account": c.bank_account,
	}


def aging(days) -> str | None:
	if days is None:
		return None
	return next((label for limit, label in BUCKETS if days <= limit), _("More than 180"))


def gap_alert(cheques) -> list[str]:
	"""Free numbers below the highest used number of the same book."""
	gaps = []
	by_book = {}
	for c in cheques:
		by_book.setdefault(c.cheque_book, []).append(c)
	for book_cheques in by_book.values():
		used = [int(c.cheque_no) for c in book_cheques if c.status != "Available" and c.cheque_no.isdigit()]
		if not used:
			continue
		top = max(used)
		gaps += [
			c.cheque_no
			for c in book_cheques
			if c.status == "Available" and c.cheque_no.isdigit() and int(c.cheque_no) < top
		]
	return sorted(gaps)


def summary(rows) -> list[dict]:
	out = []
	for status in VIEWS[1:]:
		count = sum(1 for r in rows if r["check_status"] == status)
		if count:
			out.append({"label": _(status), "value": count, "indicator": "Gray", "datatype": "Int"})
	return out


def columns() -> list[dict]:
	return [
		{"fieldname": "cheque_no", "label": _("Check No"), "fieldtype": "Data", "width": 110},
		{"fieldname": "cheque_date", "label": _("Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "party_name", "label": _("Payee"), "fieldtype": "Data", "width": 200},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "check_status", "label": _("Status"), "fieldtype": "Data", "width": 110},
		{"fieldname": "clearance_date", "label": _("Cleared On"), "fieldtype": "Date", "width": 100},
		{"fieldname": "days", "label": _("Days Outstanding"), "fieldtype": "Int", "width": 90},
		{"fieldname": "aging", "label": _("Aging"), "fieldtype": "Data", "width": 110},
		{
			"fieldname": "stop_payment_date",
			"label": _("Stop Payment Date"),
			"fieldtype": "Date",
			"width": 110,
		},
		{"fieldname": "reason", "label": _("Reason"), "fieldtype": "Data", "width": 90},
		{
			"fieldname": "payment_entry",
			"label": _("Payment Entry"),
			"fieldtype": "Link",
			"options": "Payment Entry",
			"width": 150,
		},
		{"fieldname": "cheque", "label": _("Check"), "fieldtype": "Link", "options": "Cheque", "width": 150},
	]
