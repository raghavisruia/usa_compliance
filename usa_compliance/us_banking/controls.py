"""Payment controls of a payment run (SEC-02, SEC-03) and the Payment runs page.

Core C7 approves a Payment Order and C6 holds payments to a party with a pending bank detail
change; core blocks those. The app adds the red flags of SEC-03, which never block:
- the bank account of the party is also the account of another party or of an employee;
- the first payment to the party is above the amount of USA Compliance Settings;
- the bank details of the party changed within the days of USA Compliance Settings;
- the prenote of the party account went out too recently (ACH-05).
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, getdate, nowdate

from usa_compliance.scope import applies
from usa_compliance.us_banking import ach

TITLE = "Payment Runs"


def order_payments(order) -> list[dict]:
	"""What the order pays: one row for each reference, with its party and party bank account."""
	out = []
	for row in order.references:
		if row.payment_request:
			values = frappe.db.get_value(
				"Payment Request", row.payment_request, ["party_type", "party", "bank_account"], as_dict=True
			)
			payment, same_day = None, 0
		else:
			values = frappe.db.get_value(
				"Payment Entry",
				row.reference_name,
				["party_type", "party", "party_bank_account as bank_account", "us_same_day_ach"],
				as_dict=True,
			)
			payment, same_day = row.reference_name, cint(values and values.us_same_day_ach)
		if not values:
			continue
		out.append(
			frappe._dict(
				party_type=values.party_type,
				party=values.party,
				bank_account=row.bank_account or values.bank_account,
				amount=flt(row.amount),
				payment=payment,
				same_day=same_day,
			)
		)
	return out


def flag(kind: str, party: str, message: str, blocks: bool = False) -> dict:
	return {"kind": kind, "party": party, "message": message, "blocks": blocks}


def red_flags(order, on_date=None) -> list[dict]:
	"""SEC-03. A flag never blocks, except a hold of core C6 (shown with blocks=True)."""
	from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import get_payment_hold

	on_date = getdate(on_date or order.posting_date or nowdate())
	settings = frappe.get_cached_doc("USA Compliance Settings")
	payments = order_payments(order)
	in_order = [p.payment for p in payments if p.payment]
	flags = []
	for party_type, party in sorted({(p.party_type, p.party) for p in payments if p.party}):
		mine = [p for p in payments if (p.party_type, p.party) == (party_type, party)]
		# As core checks it: on the day the money leaves, today
		hold = get_payment_hold(party_type, party)
		if hold:
			flags.append(
				flag(
					"hold",
					party,
					_(
						"Bank details of {0} wait for approval or a hold in {1}: no file until it ends."
					).format(party, hold.name),
					blocks=True,
				)
			)
		flags += first_payment_flags(party_type, party, mine, in_order, settings)
		flags += bank_change_flags(party_type, party, on_date, settings)
		for bank_account in sorted({p.bank_account for p in mine if p.bank_account}):
			flags += shared_account_flags(party_type, party, bank_account)
			bank = frappe.get_cached_doc("Bank Account", bank_account)
			if message := ach.prenote_flag(bank, max(on_date, ach.next_business_day(nowdate()))):
				flags.append(flag("prenote", party, message))
	return flags


def first_payment_flags(party_type, party, mine, in_order, settings) -> list[dict]:
	limit = flt(settings.first_payment_flag_amount)
	amount = sum(p.amount for p in mine)
	if amount <= limit:
		return []
	earlier = frappe.db.count(
		"Payment Entry",
		{
			"docstatus": 1,
			"payment_type": "Pay",
			"party_type": party_type,
			"party": party,
			"name": ("not in", in_order or [""]),
		},
	)
	if earlier:
		return []
	return [
		flag(
			"first_payment",
			party,
			_("First payment to {0}: {1}. Check the bank details with the party before you send it.").format(
				party, frappe.format(amount, "Currency")
			),
		)
	]


def bank_change_flags(party_type, party, on_date, settings) -> list[dict]:
	days = cint(settings.bank_change_flag_days)
	if days <= 0:
		return []
	changes = frappe.get_all(
		"Bank Detail Change",
		{
			"party_type": party_type,
			"party": party,
			"status": "Approved",
			"approved_on": (">=", add_days(on_date, -days)),
		},
		["name", "approved_on"],
		order_by="approved_on desc",
		limit=1,
	)
	if not changes:
		return []
	return [
		flag(
			"bank_change",
			party,
			_("The bank details of {0} changed on {1} ({2}).").format(
				party, frappe.format(getdate(changes[0].approved_on), "Date"), changes[0].name
			),
		)
	]


def shared_account_flags(party_type, party, bank_account) -> list[dict]:
	bank = frappe.db.get_value("Bank Account", bank_account, ["bank_account_no", "branch_code"], as_dict=True)
	if not bank or not bank.bank_account_no:
		return []
	# The routing number of a party account is its Branch Code (DEC-069)
	routing = cstr(bank.branch_code)
	others = frappe.get_all(
		"Bank Account",
		{"bank_account_no": bank.bank_account_no, "name": ("!=", bank_account), "is_company_account": 0},
		["party_type", "party", "branch_code"],
	)
	flags = []
	for other in others:
		other_routing = cstr(other.branch_code)
		if (other.party_type, other.party) == (party_type, party) or (
			routing and other_routing and routing != other_routing
		):
			continue
		kind = "employee" if other.party_type == "Employee" else "party"
		flags.append(
			flag(
				f"shared_{kind}",
				party,
				_("The bank account of {0} is also the account of {1} {2}.").format(
					party, _(other.party_type or ""), other.party
				),
			)
		)
	meta = frappe.get_meta("Employee")
	if meta.has_field("bank_ac_no"):
		for employee in frappe.get_all("Employee", {"bank_ac_no": bank.bank_account_no}, pluck="name"):
			if (party_type, party) != ("Employee", employee):
				flags.append(
					flag(
						"shared_employee",
						party,
						_("The bank account of {0} is also the account of employee {1}.").format(
							party, employee
						),
					)
				)
	return flags


# Approval (SEC-02) -----------------------------------------------------------------------------------


def approval_hint(order) -> dict:
	"""Who approves the order under core C7, and whether the user may."""
	from erpnext.accounts.doctype.payment_approval_rule.payment_approval_rule import (
		PaymentApprovalError,
		get_order_rule,
		get_untracked_reference_doctypes,
		is_approved,
		is_content_editor,
		untracked_reason,
	)

	try:
		rule = get_order_rule(order)
	except PaymentApprovalError:
		frappe.clear_last_message()
		return {
			"text": _("Its approval rule was deleted: cancel and amend the run."),
			"can_approve": False,
			"reason": _("Its approval rule was deleted."),
		}
	if not rule:
		return {
			"text": _("No approval rule applies: the file can be made after submit."),
			"can_approve": False,
		}
	who = rule.approver or rule.approver_role
	text = _("{0} approval(s) by {1}, under rule {2}.").format(cint(rule.approvals_required), who, rule.name)
	user = frappe.session.user
	reason = None
	if is_approved(order, rule):
		reason = _("Approved by {0}.").format(order.approved_by)
	elif order.docstatus == 2:
		reason = _("Cancelled.")
	elif untracked := get_untracked_reference_doctypes(order):
		reason = untracked_reason(untracked)
	elif is_content_editor(order, user):
		reason = _("You prepared or changed this run, so another user approves it.")
	elif order.first_approved_by == user:
		reason = _("You approved it once; a second user approves it too.")
	elif (rule.approver and rule.approver != user) or (
		not rule.approver and rule.approver_role not in frappe.get_roles()
	):
		reason = _("Only {0} approves this run.").format(who)
	return {"text": text, "can_approve": reason is None, "reason": reason}


def state_of(order, bank_file, approval: dict | None = None) -> str:
	"""The state of a run; with `approval` (core approval_state), from what the server sees now,
	not from the stored approval status."""
	if bank_file:
		return "File made"
	if order.docstatus == 0:
		return "Draft"
	needs = approval["needs_approval"] if approval else order.approval_status == "Pending"
	return "Needs approval" if needs else "Ready"


# The runs of one tab that the page shows; the flags are worked out for these rows only
PAGE_LENGTH = 50
# The latest submitted runs without a file whose live approval sorts them into Needs approval or
# Ready; older ones are counted apart, and the page says so
LIVE_LIMIT = 500


@frappe.whitelist(methods=["GET"])
def get_payment_runs(
	company: str, bank_account: str | None = None, state: str | None = None, start: int = 0
) -> dict:
	"""The Payment Orders of a US company: the count in each state, and one page of the runs of a
	state (all states when none is given) with their approval and red flags."""
	from erpnext.accounts.doctype.payment_approval_rule.payment_approval_rule import approval_state
	from erpnext.accounts.doctype.payment_order.payment_order import is_stale_created_file

	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("Payment Order", "read", throw=True)
	if not applies(company, "ach"):
		return {"applies": False}
	base = {"company": company, "docstatus": ("<", 2)}
	if bank_account:
		base["company_bank_account"] = bank_account
	# The runs with a bank file: one query on the Bank Files of the company
	with_file = frappe.get_all(
		"Bank File", {"company": company, "payment_order": ("is", "set")}, pluck="payment_order"
	)
	# Draft and File made by query; a submitted run without a file is Needs approval or Ready by
	# the approval the server computes now (as on each row), not by its stored status
	without_file = {"docstatus": 1}
	if with_file:
		without_file["name"] = ("not in", with_file)
	submitted = frappe.get_list(
		"Payment Order",
		filters={**base, **without_file},
		pluck="name",
		order_by="creation desc",
		limit=LIVE_LIMIT,
	)
	live = {
		name: approval_state(frappe.get_doc("Payment Order", name))["needs_approval"] for name in submitted
	}
	live_names = {
		"Needs approval": [name for name in submitted if live[name]],
		"Ready": [name for name in submitted if not live[name]],
	}
	state_filters = {
		"Draft": {"docstatus": 0},
		"File made": {"docstatus": 1, "name": ("in", with_file or [""])},
	}

	def count(filters):
		return frappe.get_list(
			"Payment Order", filters={**base, **filters}, fields=[{"COUNT": "*", "as": "n"}], as_list=True
		)[0][0]

	counts = {state_name: count(f) for state_name, f in state_filters.items()}
	counts.update({state_name: len(names) for state_name, names in live_names.items()})
	# Older submitted runs without a file: in All, but not sorted into the two approval tabs
	not_sorted = count(without_file) - len(submitted) if len(submitted) == LIVE_LIMIT else 0
	offset = max(cint(start), 0)
	if state in live_names:
		names = live_names[state][offset : offset + PAGE_LENGTH]
	else:
		names = frappe.get_list(
			"Payment Order",
			filters={**base, **(state_filters.get(state) or {})},
			pluck="name",
			order_by="creation desc",
			limit=PAGE_LENGTH,
			offset=offset,
		)
	files = {
		row.payment_order: row
		for row in frappe.get_all(
			"Bank File", {"payment_order": ("in", names or [""])}, ["name", "payment_order", "status"]
		)
	}
	# The bank file name and status only for the roles that read Bank Files
	can_read_files = False
	if frappe.has_permission("Bank File", "read"):
		can_read_files = True
	rows = []
	for name in names:
		order = frappe.get_doc("Payment Order", name)
		bank_file = files.get(name)
		approval = approval_state(order)
		file_stale = bool(bank_file and can_read_files and is_stale_created_file(bank_file.name))
		rows.append(
			{
				"name": name,
				"posting_date": order.posting_date,
				"bank_account": order.company_bank_account,
				"payments": len(order.references),
				"amount": order.total_amount,
				"approval_status": order.approval_status,
				"needs_approval": approval["needs_approval"],
				"is_approved": approval["is_approved"],
				"state": state_of(order, bank_file, approval),
				"approval": approval_hint(order),
				"bank_file": bank_file.name if bank_file and can_read_files else None,
				"bank_file_status": bank_file.status if bank_file and can_read_files else None,
				# A run whose file will be made again shows its flags as a run without a file does
				"flags": red_flags(order) if not bank_file or file_stale else [],
				# The bank details changed after the file was made: Make bank file replaces it
				"file_stale": file_stale,
			}
		)
	total = sum(counts.values()) + not_sorted
	matching = counts.get(state, total)
	return {
		"applies": True,
		"bank_accounts": frappe.get_list(
			"Bank Account",
			filters={"company": company, "is_company_account": 1, "disabled": 0},
			pluck="name",
		),
		"counts": counts,
		"not_sorted": not_sorted,
		"live_limit": LIVE_LIMIT,
		"total": total,
		"matching": matching,
		"page_length": PAGE_LENGTH,
		"rows": rows,
		"can_make_file": bool(frappe.has_permission("Bank File", "create")),
		"can_download": can_read_files,
	}
