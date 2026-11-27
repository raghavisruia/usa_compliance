"""US bank account rules for ACH (P05): the ABA routing number (ACH-01), the routing number of a party
bank account under the core bank detail control (C6, DEC-069), the prenote state (ACH-05) and the
change notices of the bank (SEC-01).

Core (ERPNext C5, C6, C7) has the bank files, the bank detail change and the payment approval. This
module adds the US rules with the scope check first.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, getdate

from usa_compliance.scope import US_COUNTRY, applies, area_enabled
from usa_compliance.sources import load_data

TITLE = "ACH"
# SRC: SRC-BNK-09 [M] the weights of the ABA check digit, 3 7 1 (spec ACH-01, DEC-068); the
# registrar's file is paid and the app ships no routing directory
ABA_WEIGHTS = (3, 7, 1, 3, 7, 1, 3, 7, 1)
STATES = ("None", "Prenote sent", "Active")


def nacha_rule(key: str):
	# SRC: SRC-BNK-01 ach-file-layout.txt overview: file rules (data/nacha_layout.json)
	return next(r["value"] for r in load_data("nacha_layout")["tables"]["rules"] if r["key"] == key)


def is_valid_routing_number(number: str | None) -> bool:
	number = cstr(number).strip()
	if len(number) != len(ABA_WEIGHTS) or not number.isdigit():
		return False
	return sum(int(d) * w for d, w in zip(number, ABA_WEIGHTS, strict=True)) % 10 == 0


def validate_routing_number(number: str | None, label: str | None = None):
	"""ACH-01: 9 digits whose check digit holds. The fix names the field the user typed in."""
	if is_valid_routing_number(number):
		return
	frappe.throw(
		_(
			"{0} {1} is not a valid ABA routing number: it needs 9 digits with a correct check digit. Copy it again from a check or from the bank."
		).format(label or _("Routing number"), frappe.bold(cstr(number))),
		title=_("Routing Number"),
	)


def ach_on() -> bool:
	"""The scope of a party bank account (a party has no company): the ACH area is on and the site
	has a US company."""
	return area_enabled("ach") and bool(frappe.db.exists("Company", {"country": US_COUNTRY}))


def before_validate_bank_account(doc, method=None):
	"""DEC-069: the routing number of a party account is kept in the core field Branch Code, which
	the bank detail control of core holds for approval. A change typed in the US field goes to Branch
	Code before core checks it; an approved change (core sets the flag) comes back to the US field."""
	if doc.is_company_account or not ach_on():
		return
	if doc.flags.ignore_bank_detail_control:
		if doc.us_routing_number or is_valid_routing_number(doc.branch_code):
			doc.us_routing_number = doc.branch_code
		return
	before = None if doc.is_new() else doc.get_doc_before_save()
	typed = cstr(doc.us_routing_number).strip()
	if typed and typed != cstr(before and before.us_routing_number):
		validate_routing_number(typed, _("ABA Routing Number"))
		doc.us_routing_number = typed
		doc.branch_code = typed


# The ACH state of a party account: only the app sets it (prenote files, live entries, returns, a
# release by an Accounts Manager), never a save of the form or of the API
ACH_STATE_FIELDS = ("us_ach_state", "us_ach_return_code", "us_ach_state_before_return", "us_prenote_date")


def validate_ach_state_not_set_by_hand(doc):
	if doc.is_new():
		for field in ACH_STATE_FIELDS:
			if field == "us_ach_state":
				doc.us_ach_state = "None"
			else:
				doc.set(field, None)
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	# The values in the database stand (a form opened before a file or a return changed them, or a
	# change through the API): the save keeps them
	for field in ACH_STATE_FIELDS:
		if cstr(doc.get(field)) != cstr(before.get(field)):
			doc.set(field, before.get(field))


def validate_bank_account(doc, method=None):
	"""After the core validate: the US field shows what Branch Code holds (the old number while a
	change waits for approval), and a new account number or routing number needs a new prenote."""
	validate_ach_state_not_set_by_hand(doc)
	if doc.is_company_account:
		if doc.us_routing_number and applies(doc.company, "ach"):
			validate_routing_number(doc.us_routing_number, _("ABA Routing Number"))
		return
	if not ach_on():
		return
	before = None if doc.is_new() else doc.get_doc_before_save()
	if doc.us_routing_number or (before and before.us_routing_number):
		doc.us_routing_number = doc.branch_code
	if before and any(
		cstr(doc.get(f)) != cstr(before.get(f)) for f in ("bank_account_no", "branch_code", "us_account_type")
	):
		doc.us_ach_state = "None"
		doc.us_prenote_date = None
		doc.us_ach_return_code = None


def party_routing_number(bank) -> str:
	"""The routing number of a party account is its Branch Code, the field that the bank detail
	control of core holds for approval (DEC-069); the US field only shows it."""
	return cstr(bank.branch_code).strip()


# Prenotes (ACH-05) ---------------------------------------------------------------------------------


def add_business_days(day, days: int):
	"""Monday to Friday; holidays of the Federal Reserve are not counted out (DEC-076)."""
	day = getdate(day)
	while days > 0:
		day = add_days(day, 1)
		if day.weekday() < 5:
			days -= 1
	return day


def next_business_day(day):
	return add_business_days(day, 1)


def business_day_on_or_after(day):
	"""The day itself when it is a business day, else the next business day."""
	day = getdate(day)
	return day if day.weekday() < 5 else next_business_day(day)


def prenote_ready_on(prenote_date):
	"""The first day a live entry may settle after a prenote (Nacha: at least three business days)."""
	return add_business_days(prenote_date, nacha_rule("prenote_lead_business_days"))


def prenote_flag(bank, effective_date) -> str | None:
	"""A live entry to an account whose prenote went out too recently: a flag, not a block."""
	if bank.get("us_ach_state") != "Prenote sent" or not bank.get("us_prenote_date"):
		return None
	ready = prenote_ready_on(bank.us_prenote_date)
	if getdate(effective_date) < ready:
		return _("The prenote of {0} went out on {1}: live entries should settle on {2} or later.").format(
			bank.name, frappe.format(bank.us_prenote_date, "Date"), frappe.format(ready, "Date")
		)
	return None


def stash_marks(payment_order: str, marks: dict):
	"""Keep what a NACHA file of the order will do to its party accounts, for its Bank File."""
	frappe.flags.setdefault("us_nacha_marks", {})[payment_order] = marks


def keep_marks_of_nacha_file(doc, method=None):
	"""Bank File after_insert: store the marks that the generator kept for the order."""
	marks = (
		(frappe.flags.get("us_nacha_marks") or {}).pop(doc.payment_order, None) if doc.payment_order else None
	)
	if marks:
		doc.db_set("us_ach_marks", frappe.as_json(marks), update_modified=False)


def apply_marks_of_nacha_file(bank_file):
	"""Hook bank_file_downloaded: the file is on its way, so its prenotes and live entries change
	the ACH state of the party accounts now (a file never downloaded changes nothing)."""
	marks = frappe.parse_json(frappe.db.get_value("Bank File", bank_file.name, "us_ach_marks") or "{}")
	for name in marks.get("prenote") or []:
		frappe.db.set_value(
			"Bank Account",
			name,
			{"us_ach_state": "Prenote sent", "us_prenote_date": getdate(marks.get("prenote_date"))},
			update_modified=False,
		)
	for name, effective_date in (marks.get("live") or {}).items():
		mark_live_entry(name, effective_date)


def check_bank_file_before_download(bank_file):
	"""Hook bank_file_download_checks: a Positive Pay file goes out only while its Positive Pay File
	is submitted; a prenote file only to accounts that still get a live entry (an enabled account of
	its party, no pending bank detail change), as when it was made."""
	from usa_compliance.us_banking import nacha

	if bank_file.reference_doctype == "Positive Pay File":
		if frappe.db.get_value("Positive Pay File", bank_file.reference_name, "docstatus") != 1:
			frappe.throw(
				_("Positive Pay File {0} of this file is not submitted. Do not send the file.").format(
					bank_file.reference_name
				),
				title=_("Positive Pay"),
			)
	marks = frappe.parse_json(frappe.db.get_value("Bank File", bank_file.name, "us_ach_marks") or "{}")
	for trace in (marks.get("traces") or {}).values():
		# A file made before an ACH return of one of its accounts goes out no more
		if (
			trace.get("bank_account")
			and frappe.db.get_value("Bank Account", trace["bank_account"], "us_ach_state") == "Returned"
		):
			frappe.throw(
				_(
					"The bank returned an ACH entry to bank account {0} after this file was made. Do not send the file."
				).format(trace["bank_account"]),
				title=_(TITLE),
			)
	if bank_file.payment_order:
		return  # core checks the rest of the file of an order
	for name in marks.get("prenote") or []:
		bank = frappe.db.get_value("Bank Account", name, ["party_type", "party"], as_dict=True)
		if not bank:
			frappe.throw(_("Bank Account {0} of this prenote file is deleted.").format(name), title=_(TITLE))
		nacha.check_party_bank(name, bank.party_type, bank.party, False, None)


def mark_live_entry(bank_account: str, effective_date):
	"""A live entry after the prenote lead makes the account Active."""
	values = frappe.db.get_value(
		"Bank Account", bank_account, ["us_ach_state", "us_prenote_date"], as_dict=True
	)
	if (
		values
		and values.us_ach_state == "Prenote sent"
		and getdate(effective_date) >= prenote_ready_on(values.us_prenote_date)
	):
		frappe.db.set_value("Bank Account", bank_account, "us_ach_state", "Active", update_modified=False)


@frappe.whitelist(methods=["POST"])
def make_prenote_file(company_bank_account: str, party_bank_accounts: list[str] | str) -> str:
	"""ACH-05: a NACHA file of zero-dollar prenote entries (codes 23 and 33) to the party accounts;
	their state becomes Prenote sent. Returns the Bank File."""
	from erpnext.accounts.doctype.bank_file.bank_file import store_bank_file

	from usa_compliance.us_banking import nacha

	frappe.has_permission("Bank File", "create", throw=True)
	accounts = (
		frappe.parse_json(party_bank_accounts)
		if isinstance(party_bank_accounts, str)
		else party_bank_accounts
	)
	company_bank = frappe.get_doc("Bank Account", company_bank_account)
	company_bank.check_permission("read")
	if not applies(company_bank.company, "ach"):
		frappe.throw(_("ACH is for a company in the United States with ACH turned on."), title=_(TITLE))
	filename, content, created, traces = nacha.build_prenote_file(company_bank, accounts)
	bank_file = store_bank_file(
		company=company_bank.company,
		bank_account=company_bank.name,
		file_format=nacha.FORMAT,
		filename=filename,
		content=content,
		reference_doctype="Bank Account",
		reference_name=company_bank.name,
		# Core refuses the download when one of these accounts changes after the file is made, so
		# the marks never reach an account that the prenote did not test
		party_bank_accounts=list(accounts),
	)
	# The accounts become Prenote sent when the file is downloaded (apply_marks_of_nacha_file)
	bank_file.db_set(
		"us_ach_marks",
		frappe.as_json(
			{
				"prenote": list(accounts),
				"prenote_date": str(getdate(created)),
				"traces": traces,
			}
		),
		update_modified=False,
	)
	return bank_file.name


# Change notices of the bank (SEC-01) ---------------------------------------------------------------


def change_notice_fields() -> dict[str, tuple[str, ...]]:
	"""The bank details that each notification of change corrects, from the change codes of the
	Nacha guide (data/nacha_return_codes.json): C01 account number, C02 routing number, C03 both."""
	# SRC: SRC-BNK-05 nacha-iso20022-camt053-returns-guide.pdf section 5 Table 1 (Corrected Data)
	from usa_compliance.sources import load_data

	return {
		row["code"]: tuple(sorted(row["corrected"], key=lambda field: row["corrected"][field][0]))
		for row in load_data("nacha_return_codes")["tables"]["codes"]
		if row.get("corrected")
	}


def record_change_notice(
	bank_account: str,
	code: str,
	account_number: str | None = None,
	routing_number: str | None = None,
	reference: str | None = None,
):
	"""A notification of change from the bank becomes a pending Bank Detail Change (core C6): a
	second user approves it after a call-back, and payments to the party wait until then."""
	from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import request_bank_detail_change

	fields_of = change_notice_fields()
	if code not in fields_of:
		frappe.throw(
			_("Change notice {0} does not change bank details. Correct the bank account by hand.").format(
				code
			),
			title=_(TITLE),
		)
	values = {"bank_account_no": account_number, "branch_code": routing_number}
	changes = {}
	for field in fields_of[code]:
		if not values[field]:
			frappe.throw(
				_("Change notice {0} needs the corrected {1}.").format(
					code, _("routing number") if field == "branch_code" else _("account number")
				),
				title=_(TITLE),
			)
		if field == "branch_code":
			validate_routing_number(values[field])
		changes[field] = values[field].strip()
	return request_bank_detail_change(
		bank_account,
		changes,
		source=_("ACH change notice {0}").format(code),
		reason=reference,
	)


# Guided setup, step "Payment controls" (SEC-01) ----------------------------------------------------


# The hold the step proposes before it is first saved (DEC-077)
DEFAULT_HOLD_DAYS = 3


def payment_controls_state() -> dict:
	"""The saved values of the step; the step is done once saved, with the control on or off."""
	control = cint(frappe.db.get_single_value("Accounts Settings", "bank_detail_change_control"))
	saved = cint(frappe.db.get_single_value("USA Compliance Settings", "payment_controls_saved"))
	return {
		"control": bool(control),
		"hold_days": cint(frappe.db.get_single_value("Accounts Settings", "bank_detail_hold_days")),
		"default_hold_days": DEFAULT_HOLD_DAYS,
		"other_countries": bool(frappe.db.exists("Company", {"country": ("!=", US_COUNTRY)})),
		"done": bool(saved or control),
		"saved": bool(saved),
	}


@frappe.whitelist(methods=["POST"])
def save_payment_controls_step(
	company: str, approve_changes: int | str = 1, hold_days: int | str = 0
) -> dict:
	"""Turn on the core bank detail change control (DEC-077): on by default in this step, so a new US
	setup gets it; an existing site keeps its setting until someone runs the step."""

	from usa_compliance.usa_compliance.page.usa_compliance_setup.usa_compliance_setup import (
		check_can_set_up,
		check_us_company,
	)

	check_can_set_up()
	check_us_company(company)
	# Core keeps the two settings for a System Manager (permission level 1), so that the user who
	# changes bank details cannot turn the control off first
	if "System Manager" not in frappe.get_roles():
		frappe.throw(
			_(
				"Only a System Manager turns the bank detail control on or off. Ask a System Manager to save this step."
			),
			title=_("Not Allowed"),
			exc=frappe.PermissionError,
		)
	settings = frappe.get_doc("Accounts Settings")
	settings.check_permission("write")
	settings.bank_detail_change_control = 1 if cint(approve_changes) else 0
	settings.bank_detail_hold_days = max(cint(hold_days), 0)
	settings.save()
	frappe.db.set_single_value("USA Compliance Settings", "payment_controls_saved", 1)
	return payment_controls_state()
