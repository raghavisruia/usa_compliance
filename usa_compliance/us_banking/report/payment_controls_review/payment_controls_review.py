"""SEC-04: Payment Controls Review, the yearly review of the controls of the payments out (the Nacha
fraud monitoring rules, SRC-BNK-04, ask each originator to review its controls each year).

One row for each control: what the books show for the company and period, and "Review" where a
control was off or bypassed.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, cint, getdate

from usa_compliance.scope import applies

OK, REVIEW, NOT_SHOWN = "OK", "Review", "Not shown"
# The runs of the period whose live approval the report works out; a longer list asks for a
# shorter period, so the report stays quick and says what it left out
RUN_LIMIT = 1000


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company or not filters.from_date or not filters.to_date:
		frappe.throw(_("Select the company and the period."), title=_("Payment Controls Review"))
	columns = [
		{"fieldname": "area", "label": _("Area"), "fieldtype": "Data", "width": 160},
		{"fieldname": "control", "label": _("Control"), "fieldtype": "Data", "width": 320},
		{"fieldname": "count", "label": _("Count"), "fieldtype": "Int", "width": 90},
		{"fieldname": "finding", "label": _("Finding"), "fieldtype": "Data", "width": 360},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90},
		{"fieldname": "fix_label", "label": _("Fix"), "fieldtype": "Data", "width": 220},
	]
	if not applies(filters.company, "ach"):
		return columns, [], _("The review is for a company in the United States with ACH turned on.")
	return columns, rows(filters)


def fix_of(key: str) -> tuple[str, str]:
	"""Where a weak control is fixed: (label, desk route)."""
	return {
		"approval_rule": (_("Add a Payment Approval Rule"), "/app/payment-approval-rule/new"),
		"accounts_settings": (_("Open Accounts Settings"), "/app/accounts-settings"),
		"payment_runs": (_("Open Payment Runs"), "/app/payment-runs"),
		"bank_detail_changes": (_("Open Bank Detail Changes"), "/app/bank-detail-change"),
		"users": (_("Open Users"), "/app/user"),
		"bank_accounts": (_("Set Positive Pay on the Bank Account"), "/app/bank-account"),
	}[key]


def row(area, control, count, finding, ok, fix=None):
	"""One control. A control to review carries the label and route of the setting that fixes it."""
	weak = fix_of(fix) if not ok and fix else None
	return {
		"area": area,
		"control": control,
		"count": count,
		"finding": finding,
		"status": OK if ok else REVIEW,
		"fix_label": weak[0] if weak else None,
		"fix_route": weak[1] if weak else None,
	}


def not_shown(area, control, doctype):
	"""A row of a document the user cannot read: the report says so instead of a count."""
	return {
		"area": area,
		"control": control,
		"count": None,
		"finding": _("You cannot read {0}: a user with that permission runs this part.").format(_(doctype)),
		"status": NOT_SHOWN,
	}


def company_changes(company: str, changes: list) -> list:
	"""The bank detail changes of the company: of its own bank accounts, and of party accounts whose
	party has ledger entries in the company or in no company yet (a new party). A party that only
	another company deals with is left out."""
	accounts = {
		name: values
		for name, *values in frappe.get_all(
			"Bank Account",
			{"name": ("in", [c.bank_account for c in changes] or [""])},
			["name", "is_company_account", "company", "party_type", "party"],
			as_list=True,
		)
	}
	parties = {
		(party_type, party)
		for is_company, _company, party_type, party in accounts.values()
		if not is_company and party_type and party
	}
	ledger_companies = {}
	for party_type in {party_type for party_type, _party in parties}:
		names = [party for pt, party in parties if pt == party_type]
		for party, ledger_company in frappe.get_all(
			"GL Entry",
			{"party_type": party_type, "party": ("in", names), "is_cancelled": 0},
			["party", "company"],
			distinct=True,
			as_list=True,
		):
			ledger_companies.setdefault((party_type, party), set()).add(ledger_company)

	def of_company(change) -> bool:
		values = accounts.get(change.bank_account)
		if not values:
			return False
		is_company, account_company, party_type, party = values
		if is_company:
			return account_company == company
		seen = ledger_companies.get((party_type, party))
		return not seen or company in seen

	return [c for c in changes if of_company(c)]


def rows(filters) -> list[dict]:
	company = filters.company
	start, end = getdate(filters.from_date), getdate(filters.to_date)
	period = ("between", [start, end])
	creation = ("between", [start, add_days(end, 1)])
	out = []

	rules = frappe.get_list("Payment Approval Rule", {"company": company, "disabled": 0}, pluck="name")
	out.append(
		row(
			_("Approval"),
			_("Payment approval rules in force"),
			len(rules),
			_("No rule: payment runs need no second user.") if not rules else ", ".join(rules[:5]),
			bool(rules),
			"approval_rule",
		)
	)
	order_filters = {"company": company, "docstatus": 1, "posting_date": period}
	run_count = frappe.get_list(
		"Payment Order", filters=order_filters, fields=[{"COUNT": "*", "as": "n"}], as_list=True
	)[0][0]
	orders = frappe.get_list(
		"Payment Order",
		order_filters,
		[
			"name",
			"approval_status",
			"approved_by",
			"first_approved_by",
			"prepared_by",
			"owner",
			"content_editors",
		],
		order_by="posting_date desc, creation desc",
		limit=RUN_LIMIT,
	)
	# The approval as core sees it now, not the stored status (a change of what a run pays after
	# its approval leaves "Approved" stored but needs a new approval)
	approvals = {}
	for o in orders:
		o.live = live_approval(o.name, approvals)
	not_required = [o for o in orders if not o.live["rule"] and not o.live["needs_approval"]]
	finding = _("{0} approved, {1} with no rule, {2} waiting").format(
		sum(1 for o in orders if o.live["is_approved"]),
		len(not_required),
		sum(1 for o in orders if o.live["needs_approval"]),
	)
	left_out = run_count - len(orders)
	if left_out > 0:
		finding += "; " + _(
			"only the latest {0} runs are checked, {1} more are not: select a shorter period"
		).format(len(orders), left_out)
	out.append(
		row(
			_("Approval"),
			_("Payment runs submitted"),
			run_count,
			finding,
			not not_required and left_out <= 0,
			"approval_rule" if not_required else "payment_runs",
		)
	)
	# A user who made the run or changed what it pays (core C7 keeps them in content_editors)
	own = [
		o.name
		for o in orders
		if {o.approved_by, o.first_approved_by}
		& ({o.prepared_by, o.owner} | set((o.content_editors or "").split("\n"))) - {None, ""}
	]
	out.append(
		row(
			_("Approval"),
			_("Runs approved by the user who prepared them"),
			len(own),
			", ".join(own[:5]) or _("None"),
			not own,
			"approval_rule",
		)
	)

	if frappe.has_permission("Bank File", "read"):
		out += bank_file_rows(company, creation, approvals)
	else:
		out.append(not_shown(_("Bank files"), _("Bank files made"), "Bank File"))
		out.append(not_shown(_("Bank files"), _("Files made and downloaded by the same user"), "Bank File"))
	control_on = cint(frappe.db.get_single_value("Accounts Settings", "bank_detail_change_control"))
	out.append(
		row(
			_("Bank details"),
			_("Approve bank detail changes (Accounts Settings)"),
			None,
			_("On, hold {0} days").format(
				cint(frappe.db.get_single_value("Accounts Settings", "bank_detail_hold_days"))
			)
			if control_on
			else _("Off: a changed bank account is paid at once."),
			bool(control_on),
			"accounts_settings",
		)
	)
	windows = control_off_windows(start, end)
	out.append(
		row(
			_("Bank details"),
			_("Bank detail control turned off in the period"),
			len(windows),
			"; ".join(windows[:5]) or _("None"),
			not windows,
			"accounts_settings",
		)
	)
	accounts = frappe.get_all("Bank Account", {"company": company, "is_company_account": 1}, pluck="name")
	changes = company_changes(
		company,
		frappe.get_list(
			"Bank Detail Change",
			{"requested_on": creation},
			["name", "status", "callback_done", "requested_by", "approved_by", "bank_account"],
			limit=0,
		),
	)
	approved = [c for c in changes if c.status == "Approved"]
	no_callback = [c.name for c in approved if not c.callback_done]
	out.append(
		row(
			_("Bank details"),
			_("Bank detail changes"),
			len(changes),
			_("{0} approved, {1} rejected, {2} pending").format(
				len(approved),
				sum(1 for c in changes if c.status == "Rejected"),
				sum(1 for c in changes if c.status == "Pending"),
			),
			True,
		)
	)
	out.append(
		row(
			_("Bank details"),
			_("Changes approved without a call-back"),
			len(no_callback),
			", ".join(no_callback[:5]) or _("None"),
			not no_callback,
			"bank_detail_changes",
		)
	)

	both = sorted(
		set(frappe.get_all("Has Role", {"role": "Payment Approver", "parenttype": "User"}, pluck="parent"))
		& set(frappe.get_all("Has Role", {"role": "Bank File Manager", "parenttype": "User"}, pluck="parent"))
		- {"Administrator"}
	)
	out.append(
		row(
			_("Roles"),
			_("Users who both approve runs and download bank files"),
			len(both),
			", ".join(both[:5]) or _("None"),
			not both,
			"users",
		)
	)

	without_pp = [
		a
		for a in accounts
		if not frappe.db.get_value("Bank Account", a, "us_positive_pay_template")
		and frappe.db.exists("Cheque Book", {"bank_account": a, "docstatus": 1})
	]
	out.append(
		row(
			_("Checks"),
			_("Bank accounts that write checks with no Positive Pay"),
			len(without_pp),
			", ".join(without_pp[:5]) or _("None"),
			not without_pp,
			"bank_accounts",
		)
	)
	if frappe.has_permission("Positive Pay File", "read"):
		pp_files = len(
			frappe.get_list(
				"Positive Pay File",
				{"company": company, "docstatus": 1, "creation": creation},
				pluck="name",
				limit=0,
			)
		)
		out.append(row(_("Checks"), _("Positive Pay files made"), pp_files, "", True))
	else:
		out.append(not_shown(_("Checks"), _("Positive Pay files made"), "Positive Pay File"))
	return out


def bank_file_rows(company: str, creation, approvals: dict) -> list[dict]:
	out = []
	files = frappe.get_list(
		"Bank File",
		{"company": company, "creation": creation},
		["name", "status", "payment_order", "created_by", "downloaded_by"],
		limit=0,
	)
	unapproved = [
		f.name
		for f in files
		if f.payment_order and live_approval(f.payment_order, approvals)["needs_approval"]
	]
	out.append(
		row(
			_("Bank files"),
			_("Bank files made"),
			len(files),
			_("{0} downloaded or sent; {1} made for a run that waits for approval").format(
				sum(1 for f in files if f.status != "Created"), len(unapproved)
			),
			not unapproved,
			"payment_runs",
		)
	)
	same_user = [f.name for f in files if f.downloaded_by and f.downloaded_by == f.created_by]
	out.append(
		row(
			_("Bank files"),
			_("Files made and downloaded by the same user"),
			len(same_user),
			", ".join(same_user[:5]) or _("None"),
			True,
		)
	)
	return out


def control_off_windows(start, end) -> list[str]:
	"""Each time in the period that the bank detail control of Accounts Settings was turned off,
	from its version history: who turned it off, when, and when it came back on."""
	versions = frappe.get_all(
		"Version",
		filters={
			"ref_doctype": "Accounts Settings",
			"docname": "Accounts Settings",
			"creation": ("between", [start, add_days(end, 1)]),
		},
		fields=["data", "owner", "creation"],
		order_by="creation asc",
	)
	windows, off = [], None
	for version in versions:
		try:
			changed = json.loads(version.data or "{}").get("changed") or []
		except ValueError:
			continue
		for fieldname, _old, new in (c for c in changed if len(c) == 3):
			if fieldname != "bank_detail_change_control":
				continue
			if not cint(new):
				off = version
			elif off:
				windows.append(
					_("off from {0} ({1}) to {2}").format(
						frappe.format(off.creation, "Datetime"),
						off.owner,
						frappe.format(version.creation, "Datetime"),
					)
				)
				off = None
	if off:
		windows.append(
			_("off from {0} ({1}), not on again in the period").format(
				frappe.format(off.creation, "Datetime"), off.owner
			)
		)
	return windows


def live_approval(payment_order: str, cache: dict) -> dict:
	"""Core approval_state of the run, once for each run of the report."""
	from erpnext.accounts.doctype.payment_approval_rule.payment_approval_rule import approval_state

	if payment_order not in cache:
		cache[payment_order] = approval_state(frappe.get_doc("Payment Order", payment_order))
	return cache[payment_order]
