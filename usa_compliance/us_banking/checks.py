"""US checks on the core cheque model (P04): the MICR line of blank stock, the text above the
signature, stale checks and stop-payment reminders (UCC 4-403, 4-404), and the routing number.

Core (ERPNext, PR #61363 and C3, C4) has the cheque books, the numbers, print later, spoil and
reissue, void with a reversal date, the layouts and the signature. This module adds the US rules
through the core hook `cheque_print_context` and its own reports and jobs.
"""

import base64
import os
import re

import frappe
from frappe import _
from frappe.utils import add_days, add_months, getdate, nowdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data

TITLE = "Checks"
# E-13B symbols in Unicode (OCR block): transit (routing), on-us and dash
TRANSIT = "⑆"
ON_US = "⑈"
DASH = "⑉"
# The MICR line (DEC-212). Positions count from the right edge of the check, one character space each.
# SRC: SRC-BNK-16 x9-tr-100-2013.pdf p.21 "A 0.125 inch space in the MICR print band within which
# one MICR character may appear"
PITCH = 0.125
# SRC: SRC-BNK-17 payments-canada-standard-006.pdf p.21 4.3 (all measurements from the right and
# bottom edges), 4.4 (the lower edge of the encoding line "at least .48 cm (3/16") above the bottom
# edge"), 4.4.1 (the right edge of the rightmost symbol of the amount field "(5/16")" from the right
# edge): position 1 ends 5/16 inch from the right edge, the characters stand 3/16 inch above the bottom
FIRST_POSITION_RIGHT = 5 / 16
LINE_BOTTOM = 3 / 16
# SRC: SRC-BNK-16 x9-tr-100-2013.pdf p.24 "amount field: Positions 1-12"; p.46 "routing field:
# Positions 33 through 43"; p.33 the EPC field, "An optional single digit field located to the left
# of the routing field" (44); p.25 the auxiliary On-Us field "located to the left of the routing
# field"; p.41 the On-Us field "between the closing amount symbol and the opening transit symbol".
# SRC: SRC-BNK-17 payments-canada-standard-006.pdf p.21 4.4 "Whenever adjacent fields are printed at
# different times ... a minimum of one blank space between those fields": the bank encodes the
# amount after the check is written, so position 13 stays blank and the on-us field ends at 14.
ROUTING_FIELD = (33, 43)
ON_US_FIELD = (14, 32)
AUX_ON_US_END = 45
# SRC: SRC-BNK-17 payments-canada-standard-006.pdf p.21 4.3 "The left-most symbol of the left-most
# field must be .32 cm (1/8") or more from the left-hand edge": on an 8.5 inch check the last
# position is 64, so the auxiliary on-us field (45 to 64) holds 18 digits between its symbols
MAX_CHECK_DIGITS = 18
LEFT_MARGIN = 1 / 8
# The font of the line: GnuMICR (SRC-BNK-18, GPL version 2 or later), built by
# scripts/build_micr_font.py; its characters are 751/1000 em wide, so this size gives 1/8 inch each
MICR_FONT = ("public", "fonts", "micr", "GnuMICR-E13B.otf")
FONT_SIZE = PITCH / 0.751
MICR_CSS = (
	f"bottom: {LINE_BOTTOM}in; right: {FIRST_POSITION_RIGHT + (ON_US_FIELD[0] - 1) * PITCH}in; "
	f'font-family: "MICR E-13B"; font-size: {FONT_SIZE:.5f}in; line-height: 1em; '
	"letter-spacing: 0; white-space: pre;"
)


def rule(key: str) -> int:
	# SRC: SRC-BNK-13 ucc-4-403.html ucc-4-404.html (data/check_rules.json)
	return next(r["value"] for r in load_data("check_rules")["rows"] if r["key"] == key)


def cheque_print_context(payment, template, copy: bool = False) -> dict:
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
	if copy or not bank_account or not payment.reference_no:
		# A copy (the print view) and a payment with no number yet print no MICR line
		return values
	bank = frappe.db.get_value(
		"Bank Account", bank_account, ["us_check_stock", "us_routing_number", "us_micr_on_us"], as_dict=True
	)
	if bank and bank.us_check_stock == "Blank":
		values["micr_line"] = micr_line(
			payment.reference_no, bank.us_routing_number, bank.us_micr_on_us, last_position(template)
		)
		values["micr_css"] = MICR_CSS
		values["micr_font"] = micr_font_url()
	return values


def last_position(template) -> int:
	"""The leftmost MICR position that keeps 1/8 inch from the left edge of the check face (Standard
	006 4.3): the face is the page width, less the stub of a wallet layout."""
	from erpnext.accounts.doctype.cheque_print_template.cheque_layout import PAGES, WALLET_STUB

	width = PAGES.get(template.get("cheque_size"), PAGES["Letter"])[0]
	if template.get("layout") == "Wallet":
		width -= WALLET_STUB
	# Position n has its left edge 5/16 + n/8 inch from the right edge
	return int((width - LEFT_MARGIN - FIRST_POSITION_RIGHT) / PITCH)


def micr_font_url() -> str:
	"""The MICR font as a data URL: the PDF needs no request to the site to load it."""
	path = frappe.get_app_path("usa_compliance", *MICR_FONT)
	if not os.path.exists(path):
		return ""
	# The fixed font file of the app (MICR_FONT), not a path from input
	with open(path, "rb") as fh:  # nosemgrep
		return "data:font/otf;base64," + base64.b64encode(fh.read()).decode()


def on_us_text(on_us: str | None) -> str:
	"""The on-us field as it prints: digits, spaces, dashes (the E-13B dash) and on-us symbols. With
	its closing on-us symbol it fits positions 14 to 32."""
	text = (on_us or "").strip().replace("-", DASH)
	# The bank may give the field with its closing symbol; the line adds that symbol itself
	if text.endswith(ON_US):
		text = text[:-1].rstrip()
	if not re.fullmatch(f"[0-9 {DASH}{ON_US}]*", text) or not re.search("[0-9]", text):
		frappe.throw(
			_("The MICR on-us field {0} holds digits, spaces and dashes only, as the bank prints it.").format(
				frappe.bold(on_us)
			),
			title=_(TITLE),
		)
	room = ON_US_FIELD[1] - ON_US_FIELD[0]  # one position is the closing on-us symbol
	if len(text) > room:
		frappe.throw(
			_("The MICR on-us field {0} has more than the {1} characters of the on-us field.").format(
				frappe.bold(on_us), room
			),
			title=_(TITLE),
		)
	return text


def micr_line(cheque_no: str | None, routing: str | None, on_us: str | None, last: int = 64) -> str:
	"""The MICR line of a business check from its leftmost character to position 14 (DEC-212): the
	auxiliary on-us field (check number) ends at position 45, the EPC position 44 is blank, the
	routing field fills positions 33 to 43, and the on-us field ends at position 14. Each character
	of the string is one position; the blanks keep each field at its position."""
	if not (cheque_no and routing and on_us):
		frappe.throw(
			_(
				"A check on blank stock needs the routing number and the MICR on-us field of the bank account."
			),
			title=_(TITLE),
		)
	cheque_no, routing = str(cheque_no).strip(), str(routing).strip()
	if not (
		re.fullmatch(r"[0-9]{1,%d}" % MAX_CHECK_DIGITS, cheque_no) and re.fullmatch(r"[0-9]{9}", routing)
	):
		frappe.throw(
			_(
				"The MICR line needs a check number of 1 to {0} digits and a routing number of 9 digits."
			).format(MAX_CHECK_DIGITS),
			title=_(TITLE),
		)
	positions = {}

	def put(text: str, last: int):
		for i, char in enumerate(reversed(text)):
			positions[last + i] = char

	put(on_us_text(on_us) + ON_US, ON_US_FIELD[0])
	put(TRANSIT + routing + TRANSIT, ROUTING_FIELD[0])
	put(ON_US + str(cheque_no) + ON_US, AUX_ON_US_END)
	if max(positions) > last:
		frappe.throw(
			_(
				"The MICR line of check {0} needs position {1}, but this check layout ends at position {2}. Print blank stock on a voucher or three-per-page layout."
			).format(cheque_no, max(positions), last),
			title=_(TITLE),
		)
	return "".join(positions.get(n, " ") for n in range(max(positions), ON_US_FIELD[0] - 1, -1))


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
	if doc.us_check_stock == "Blank":
		on_us_text(doc.us_micr_on_us)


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
