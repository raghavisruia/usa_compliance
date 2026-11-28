"""US checks on the core cheque model (P04): the MICR line of blank stock, the text above the
signature, stale checks and stop-payment reminders (UCC 4-403, 4-404), and the routing number.

Core (ERPNext, PR #61363 and C3, C4) has the cheque books, the numbers, print later, spoil and
reissue, void with a reversal date, the layouts and the signature. This module adds the US rules
through the core hook `cheque_print_context` and its own reports and jobs.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, getdate, nowdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data

TITLE = "Checks"
# E-13B symbols in Unicode (OCR block): transit (routing) and on-us. The positions of the MICR line
# follow ANSI X9.100-160-1, a purchased standard (owner step X3): they are provisional until then.
TRANSIT = "⑆"
ON_US = "⑈"
PROVISIONAL_MICR_CSS = "bottom: 0.1875in; right: 0.3125in;"


def rule(key: str) -> int:
	# SRC: SRC-BNK-13 ucc-4-403.html ucc-4-404.html (data/check_rules.json)
	return next(r["value"] for r in load_data("check_rules")["rows"] if r["key"] == key)


def cheque_print_context(payment, template) -> dict:
	"""The core hook of the cheque layout: the MICR line on blank stock and the stale text. The bank
	account is the cheque's own (review P04-2)."""
	from erpnext.accounts.doctype.cheque.cheque_payment import cheque_bank_account

	from usa_compliance.us_payee_tax.sanctions import check_payment_hold

	# PTP-07: no check prints for a party that went on hold after its payment was submitted
	check_payment_hold(payment)
	if not applies(payment.company, "checks"):
		return {}
	values = {"void_text": _("Void after {0} months").format(rule("stale_check_months"))}
	bank_account = cheque_bank_account(payment)
	if not bank_account or not payment.reference_no:
		# No number yet (a Print Later payment in the print view): no MICR line
		return values
	bank = frappe.db.get_value(
		"Bank Account", bank_account, ["us_check_stock", "us_routing_number", "us_micr_on_us"], as_dict=True
	)
	if bank and bank.us_check_stock == "Blank":
		values["micr_line"] = micr_line(payment.reference_no, bank.us_routing_number, bank.us_micr_on_us)
		values["micr_css"] = PROVISIONAL_MICR_CSS
	return values


def micr_line(cheque_no: str | None, routing: str | None, on_us: str | None) -> str:
	"""The MICR line of a business check: the auxiliary on-us field (check number), the transit field
	(routing number) and the on-us field (account), each between its symbols."""
	if not (cheque_no and routing and on_us):
		frappe.throw(
			_(
				"A check on blank stock needs the routing number and the MICR on-us field of the bank account."
			),
			title=_(TITLE),
		)
	return f"{ON_US}{cheque_no}{ON_US} {TRANSIT}{routing}{TRANSIT} {on_us}{ON_US}"


def validate_bank_account(doc, method=None):
	if not doc.is_company_account or not applies(doc.company, "checks"):
		return
	if doc.us_routing_number:
		from usa_compliance.us_banking.ach import validate_routing_number

		validate_routing_number(doc.us_routing_number.strip(), _("ABA Routing Number"))
	if doc.us_check_stock == "Blank" and not (doc.us_routing_number and doc.us_micr_on_us):
		frappe.throw(
			_(
				"Blank check stock prints the MICR line: enter the ABA routing number and the MICR on-us field."
			),
			title=_(TITLE),
		)


def is_stale(cheque_date, on_date=None) -> bool:
	"""UCC 4-404: a bank need not pay a check presented more than six months after its date."""
	if not cheque_date:
		return False
	return getdate(on_date or nowdate()) > getdate(
		add_months(getdate(cheque_date), rule("stale_check_months"))
	)


def stop_lapses_on(stop_date):
	"""UCC 4-403(b): a stop-payment order is effective for six months."""
	return getdate(add_months(getdate(stop_date), rule("stop_payment_months")))


def remind_stop_payments(on_date=None):
	"""Daily: from 7 days before a stop-payment order lapses, each Accounts Manager who may read the
	check gets one To Do to renew it with the bank or void the check. A missed day still reminds; one
	reminder for each lapse date; a reminder closes when its date is no longer the lapse date (a
	renewal) or the check is no longer issued."""
	from frappe.desk.form.assign_to import add as assign

	today = getdate(on_date or nowdate())
	close_outdated_reminders()
	managers = None
	for cheque in frappe.get_all(
		"Cheque",
		{"docstatus": 1, "status": "Issued", "stop_payment_date": ("is", "set")},
		["name", "cheque_no", "company", "stop_payment_date"],
	):
		if not applies(cheque.company, "checks") or is_cleared(cheque.name):
			continue
		lapses = stop_lapses_on(cheque.stop_payment_date)
		if today < add_days(lapses, -7) or today > lapses:
			continue
		if frappe.db.exists(
			"ToDo", {"reference_type": "Cheque", "reference_name": cheque.name, "date": lapses}
		):
			continue
		if managers is None:
			managers = accounts_managers()
		# Only managers who may already read the check: an assignment would otherwise share it
		readers = [u for u in managers if frappe.has_permission("Cheque", "read", doc=cheque.name, user=u)]
		if not readers:
			continue
		assign(
			{
				"assign_to": readers,
				"doctype": "Cheque",
				"name": cheque.name,
				"date": lapses,
				"description": _(
					"The stop payment of check {0} lapses on {1}. Renew it with the bank, or void the check."
				).format(cheque.cheque_no, frappe.format(lapses, "Date")),
			}
		)
		# Mark the reminders of this job, so it closes only its own To Dos
		for name in frappe.get_all(
			"ToDo", {"reference_type": "Cheque", "reference_name": cheque.name, "date": lapses}, pluck="name"
		):
			frappe.db.set_value("ToDo", name, "role", REMINDER_ROLE, update_modified=False)


# The reminders of this job carry the role they go to: a hand-made assignment on a check has none
REMINDER_ROLE = "Accounts Manager"


def is_cleared(cheque: str) -> bool:
	payment = frappe.db.get_value("Cheque", cheque, "payment_entry")
	return bool(payment and frappe.db.get_value("Payment Entry", payment, "clearance_date"))


def close_outdated_reminders():
	"""Close the stop-payment reminders of this job whose date is no longer the lapse date (a renewal)
	or whose check is no longer stopped and issued, or has cleared. Through the document, so the
	check's assignment updates too. Other To Dos on a check are not touched."""
	todo, cheque = frappe.qb.DocType("ToDo"), frappe.qb.DocType("Cheque")
	rows = (
		frappe.qb.from_(todo)
		.join(cheque)
		.on(cheque.name == todo.reference_name)
		.select(
			todo.name,
			todo.date,
			cheque.name.as_("cheque"),
			cheque.status,
			cheque.docstatus,
			cheque.stop_payment_date,
		)
		.where((todo.reference_type == "Cheque") & (todo.status == "Open") & (todo.role == REMINDER_ROLE))
		.run(as_dict=True)
	)
	for row in rows:
		current = (
			row.docstatus == 1
			and row.status == "Issued"
			and row.stop_payment_date
			and not is_cleared(row.cheque)
		)
		if not current or getdate(row.date) != stop_lapses_on(row.stop_payment_date):
			doc = frappe.get_doc("ToDo", row.name)
			doc.status = "Closed"
			doc.save(ignore_permissions=True)


def accounts_managers() -> list[str]:
	users = frappe.get_all(
		"Has Role", {"role": "Accounts Manager", "parenttype": "User"}, pluck="parent", distinct=True
	)
	return [
		u
		for u in frappe.get_all(
			"User", {"name": ("in", users or [""]), "enabled": 1, "user_type": "System User"}, pluck="name"
		)
		if u not in ("Administrator", "Guest")
	]


@frappe.whitelist(methods=["GET"])
def cheque_state(cheque: str) -> dict:
	"""What the Cheque form shows: whether the check is stale (UCC 4-404)."""
	doc = frappe.get_doc("Cheque", cheque)
	doc.check_permission("read")
	months = rule("stale_check_months")
	stale = (
		applies(doc.company, "checks")
		and doc.status == "Issued"
		and not doc.clearance_date
		and is_stale(doc.cheque_date)
	)
	return {"stale": bool(stale), "months": months}


# Guided setup, step "Checks" (LOC-11) -------------------------------------------------------------

US_TEMPLATE = "US Voucher, Check on Top"
CHECK_MODES = ("Check", "Cheque")
# The positions of the check face on Letter voucher stock with the check on top, in inches, from its
# top-left corner. They are PROVISIONAL until the owner measures Intuit-compatible voucher stock and a
# #10 double-window envelope (step X4); the offset of each printer corrects a printer.
PROVISIONAL_POSITIONS = {
	"date_dist_from_top_edge": 0.65,
	"date_dist_from_left_edge": 6.7,
	"cheque_no_from_top_edge": 0.3,
	"cheque_no_from_left_edge": 7.3,
	"payer_name_from_top_edge": 1.3,
	"payer_name_from_left_edge": 1.0,
	"amt_in_figures_from_top_edge": 1.3,
	"amt_in_figures_from_left_edge": 6.9,
	"amt_in_words_from_top_edge": 1.65,
	"amt_in_words_from_left_edge": 0.4,
	"amt_in_word_width": 6.0,
	"amt_in_words_line_spacing": 0.2,
	"address_from_top_edge": 1.95,
	"address_from_left_edge": 0.85,
	"company_from_top_edge": 0.3,
	"company_from_left_edge": 0.4,
	"bank_from_top_edge": 0.3,
	"bank_from_left_edge": 3.6,
	"memo_from_top_edge": 2.85,
	"memo_from_left_edge": 0.5,
	"signatory_from_top_edge": 2.35,
	"signatory_from_left_edge": 5.2,
	"acc_no_dist_from_top_edge": 0,
	"acc_no_dist_from_left_edge": 0,
}


def checks_state(company: str) -> dict:
	accounts = frappe.get_all(
		"Bank Account",
		{"company": company, "is_company_account": 1, "disabled": 0},
		["name", "us_check_stock", "us_routing_number", "us_micr_on_us"],
		order_by="is_default desc, name asc",
	)
	books = set(frappe.get_all("Cheque Book", {"docstatus": 1, "status": "Submitted"}, pluck="bank_account"))
	ready = [a for a in accounts if a.us_check_stock and a.name in books]
	return {"bank_accounts": accounts, "done": bool(ready)}


@frappe.whitelist(methods=["POST"])
def save_checks_step(
	company: str,
	bank_account: str,
	check_stock: str,
	first_check_no: str | None = None,
	routing_number: str | None = None,
	micr_on_us: str | None = None,
) -> dict:
	"""Set the check stock of the bank account, make its first check book when it has none, mark the
	check modes as needing a check book, and make the US voucher layout."""
	from erpnext.accounts.doctype.cheque_book.cheque_book import format_cheque_no

	from usa_compliance.usa_compliance.page.usa_compliance_setup.usa_compliance_setup import (
		check_can_set_up,
		check_us_company,
	)

	check_can_set_up()
	check_us_company(company)
	doc = frappe.get_doc("Bank Account", bank_account)
	doc.check_permission("write")
	if doc.company != company:
		frappe.throw(_("Select a bank account of {0}.").format(company), title=_(TITLE))
	doc.us_check_stock = check_stock
	doc.us_routing_number = (routing_number or "").strip() or doc.us_routing_number
	doc.us_micr_on_us = (micr_on_us or "").strip() or doc.us_micr_on_us
	if check_stock == "Blank" and not doc.auto_cheque_book:
		# The next-book setting is for Accounts Managers (permission level 1 on Bank Account)
		if "Accounts Manager" not in frappe.get_roles():
			frappe.throw(
				_(
					"An Accounts Manager turns on the next check book for blank stock. Ask one to run this step."
				),
				title=_(TITLE),
			)
		doc.auto_cheque_book = 1
	doc.save()
	if not frappe.db.exists(
		"Cheque Book", {"bank_account": bank_account, "docstatus": 1, "status": "Submitted"}
	):
		start = frappe.utils.cint(first_check_no)
		if start <= 0:
			frappe.throw(_("Enter the number of the first check."), title=_(TITLE))
		book = frappe.get_doc(
			{
				"doctype": "Cheque Book",
				"bank_account": bank_account,
				"cheque_start_no": format_cheque_no(start),
				"cheque_end_no": format_cheque_no(start + 999),
			}
		)
		book.insert()
		book.submit()
	mode = check_mode_of_payment()
	make_us_template()
	return {"template": US_TEMPLATE, "mode_of_payment": mode}


US_CHECK_MODE = "US Check"


def check_mode_of_payment() -> str:
	"""The mode of payment of US checks, with "Requires Cheque Book" (needed for Print Later). A mode is
	shared by all companies of a site, so the site's Check mode changes only when every company is a
	US company; else the US companies get their own mode US Check (review P04-1)."""
	from usa_compliance.scope import US_COUNTRY

	only_us = not frappe.db.exists("Company", {"country": ("!=", US_COUNTRY)})
	existing = next((m for m in CHECK_MODES if frappe.db.exists("Mode of Payment", m)), None)
	if only_us and existing:
		frappe.db.set_value("Mode of Payment", existing, "requires_cheque_book", 1)
		return existing
	if not frappe.db.exists("Mode of Payment", US_CHECK_MODE):
		frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": US_CHECK_MODE,
				"type": "Bank",
				"requires_cheque_book": 1,
			}
		).insert(ignore_permissions=True)
	return US_CHECK_MODE


def make_us_template():
	if frappe.db.exists("Cheque Print Template", US_TEMPLATE):
		return
	frappe.get_doc(
		{
			"doctype": "Cheque Print Template",
			"bank_name": US_TEMPLATE,
			"cheque_size": "Letter",
			"unit": "in",
			"layout": "Voucher, cheque on top",
			"stub_lines": 10,
			"cheque_width": 8.5,
			"cheque_height": 3.5,
			**PROVISIONAL_POSITIONS,
		}
	).insert(ignore_permissions=True)
