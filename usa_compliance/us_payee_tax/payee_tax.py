"""Payee tax status: the W-9 or W-8 on file, backup withholding and B-notices (PTP-01, PTP-02,
PTP-04, PTP-06). Each entry point starts with the scope check of its company."""

from datetime import date

import frappe
from frappe import _
from frappe.utils import add_days, getdate, nowdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_payee_tax.payee import get_payees, party_tin, payee_of
from usa_compliance.us_payee_tax.payee_fields import PREFIX

W9 = "W-9"
W8_ALERT_DAYS = 60


def reports_1099(party_type: str, party: str) -> bool:
	return party_type == "Supplier" and bool(frappe.db.get_value("Supplier", party, "us_report_1099"))


def has_valid_w9(profile) -> bool:
	"""A signed W-9 with a TIN."""
	return bool(profile and profile.form == W9 and profile.tin_masked and profile.signed_on)


def w8_rule(form: str) -> dict:
	for row in load_data("w8_forms")["rows"]:
		if row["form"] == form:
			return row
	frappe.throw(_("The form {0} is not a W-8 form of the app.").format(form), title=_("Payee Tax"))


def w8_expires_on(form: str, signed_on) -> date:
	"""The last day of the third calendar year after the year of signature."""
	# SRC: SRC-IRS-10 iw8ben.pdf page 3, SRC-IRS-11 iw8bene.pdf page 4 (data/w8_forms.json)
	return date(getdate(signed_on).year + w8_rule(form)["expires_after_years"], 12, 31)


def is_w8(profile) -> bool:
	return bool(profile and profile.form and profile.form != W9)


def payee_status(company: str, party_type: str, party: str, on_date) -> dict:
	"""What a Purchase Invoice or a Payment Entry shows about the payee: one fact and one action.
	The most urgent fact wins: a sanctions hold, then the W-8 or W-9 fact, then state withholding."""
	if party_type != "Supplier" or not party or not applies(company, "payee_tax"):
		return {}
	from usa_compliance.us_payee_tax.sanctions import is_on_hold

	if is_on_hold(party_type, party):
		return {
			"status": "on_hold",
			"message": _(
				"Payments to {0} are on hold: the name is a possible match on the OFAC sanctions list. A Tax Manager must clear the match before the payment can be submitted."
			).format(party),
		}
	profile = payee_of(party_type, party)
	# The strip says why money is withheld, from the same decision as the payment.
	if needs_backup_withholding(company, party_type, party, on_date):
		return backup_status(company, party_type, party, profile, on_date)
	if is_w8(profile) and profile.expires_on and getdate(on_date) > getdate(profile.expires_on):
		return {
			"status": "w8_expired",
			"message": _("The {0} of {1} expired on {2}. Ask the payee for a new {0}.").format(
				profile.form, party, frappe.format(profile.expires_on, "Date")
			),
		}
	return state_status(profile, party)


def backup_status(company, party_type, party, profile, on_date) -> dict:
	"""The reason of backup withholding, in the words of the payee's record."""
	if profile and profile.backup_withholding_reason == "IRS notice":
		return {
			"status": "backup_withholding",
			"message": _("Backup withholding applies to {0} ({1}).").format(party, _("IRS notice")),
		}
	notices = open_b_notices(profile, company)
	if notices:
		return {
			"status": "backup_withholding",
			"message": _("Backup withholding applies to {0}: the B-notice of {1}.").format(
				party, frappe.format(notices[0].received_on, "Date")
			),
		}
	if is_w8(profile):
		return {
			"status": "w8_expired",
			"message": _(
				"The {0} of {1} is not signed or has expired, so backup withholding applies to its payments. Ask the payee for a new {0}."
			).format(profile.form, party),
		}
	if has_valid_w9(profile):
		return {
			"status": "backup_withholding",
			"message": _("Backup withholding applies to {0}.").format(party),
		}
	return {
		"status": "no_w9",
		"message": _(
			"{0} is reported on Form 1099 and has no signed W-9 with a TIN, so backup withholding applies to its payments."
		).format(party),
		"action": "request_w9",
	}


def resident_state_of(profile) -> str:
	"""The USPS code of the state of residence: the one the profile names, else the state of the
	W-9 address. A name ("California") maps to its code."""
	from usa_compliance.us_locale import state_code_of

	text = (profile.nonresident_state or profile.state or "").strip()
	return state_code_of(text) or text.upper()


def state_status(profile, party: str) -> dict:
	if not profile or not profile.state_withholding_rule:
		return {}
	rule = frappe.get_cached_doc("US State Withholding Rule", profile.state_withholding_rule)
	resident_state = resident_state_of(profile)
	if resident_state == rule.state:
		return {}
	return {
		"status": "nonresident",
		"message": _(
			"{0} is a nonresident of {1}: payments for services in {1} withhold {2}% once the payments of the year pass {3}."
		).format(party, rule.state, f"{rule.rate_percent:g}", frappe.format(rule.threshold, "Currency")),
	}


@frappe.whitelist(methods=["GET"])
def get_full_tin(party_type: str, party: str) -> str:
	"""The full TIN of a payee, for a Tax Manager only (spec section 4.4)."""
	from usa_compliance import tin
	from usa_compliance.us_payee_tax.payee_fields import PAYEE_DOCTYPES

	if party_type not in PAYEE_DOCTYPES:
		frappe.throw(_("A TIN is kept only for a Supplier or a Shareholder."), title=_("Payee Tax"))
	frappe.has_permission(party_type, "read", party, throw=True)
	if not tin.can_see_full_tin():
		frappe.throw(
			_("Only a Tax Manager can see the full TIN."), frappe.PermissionError, title=_("Payee Tax")
		)
	return party_tin(party_type, party)


@frappe.whitelist(methods=["GET"])
def get_payee_status(company: str, party_type: str, party: str, on_date: str) -> dict:
	frappe.has_permission(party_type, "read", party, throw=True)
	return payee_status(company, party_type, party, on_date)


def open_b_notices(profile, company: str) -> list:
	"""The open B-notices of the payee that this company got. A B-notice goes to the payer that
	filed the return (Pub 1281), and each company is its own payer (DEC-052)."""
	from usa_compliance.us_payee_tax.payee_validation import b_notice_ended

	if not profile:
		return []
	# A row from before DEC-052 has no company: it applies to each company until a Tax Manager
	# names the company that got it (patch b_notice_company).
	return [
		row for row in profile.b_notices if row.company in (company, None, "") and not b_notice_ended(row)
	]


def needs_backup_withholding(company: str, party_type: str, party: str, on_date=None) -> bool:
	"""PTP-04: a 1099 payee with no valid W-9 (no TIN), or with backup withholding set after a
	B-notice. A payee with a W-8 that is in effect is a foreign person and is not subject to it.
	An IRS notice or an open B-notice applies whatever the 1099 flag of the supplier and the form.
	A B-notice applies only to the company that got it (DEC-052)."""
	if party_type != "Supplier" or not applies(company, "payee_tax"):
		return False
	profile = payee_of(party_type, party)
	if profile and (profile.backup_withholding_reason == "IRS notice" or open_b_notices(profile, company)):
		return True
	if not reports_1099(party_type, party):
		return False
	if is_w8(profile):
		return not w8_in_effect(profile, on_date)
	return not has_valid_w9(profile) or bool(profile.backup_withholding)


def w8_in_effect(profile, on_date) -> bool:
	return bool(profile.expires_on) and getdate(on_date or nowdate()) <= getdate(profile.expires_on)


def business_days_after(start, days: int) -> date:
	"""The date `days` business days (Monday to Friday) after `start`. Federal holidays are not
	taken out, so the date is never later than the IRS date."""
	current = getdate(start)
	while days:
		current = add_days(current, 1)
		if current.weekday() < 5:
			days -= 1
	return current


def b_notice_rule(rule: str) -> dict:
	for row in load_data("b_notice_rules")["rows"]:
		if row["rule"] == rule:
			return row
	raise KeyError(rule)


def b_notice_dates(received_on) -> dict:
	"""The B-notice must go out within 15 business days of the CP2100 or CP2100A, and backup
	withholding must begin no later than 30 business days after its receipt."""
	# SRC: SRC-IRS-22 p1281.pdf page 9 questions 15 and 19 (data/b_notice_rules.json)
	return {
		"send_by": business_days_after(received_on, b_notice_rule("send_b_notice")["days"]),
		"withhold_by": business_days_after(received_on, b_notice_rule("begin_backup_withholding")["days"]),
	}


def alert_w8_expiry():
	"""Daily job (PTP-06): tell each Tax Manager about a W-8 that expires within 60 days, once."""
	from frappe.utils import nowdate

	from usa_compliance.scope import area_enabled

	if not area_enabled("payee_tax") or not frappe.db.exists("Company", {"country": "United States"}):
		return
	today = getdate(nowdate())
	rows = get_payees(
		{
			"form": ("!=", W9),
			"expires_on": ("between", [today, add_days(today, W8_ALERT_DAYS)]),
			"w8_alerted_on": ("is", "not set"),
		},
		["form", "expires_on"],
		check=False,
	)
	managers = [
		u
		for u in frappe.get_all("Has Role", {"role": "Tax Manager", "parenttype": "User"}, pluck="parent")
		if frappe.db.get_value("User", u, "enabled")
	]
	for row in rows:
		for user in managers:
			frappe.get_doc(
				{
					"doctype": "Notification Log",
					"for_user": user,
					"type": "Alert",
					"document_type": row.party_type,
					"document_name": row.party,
					"subject": _("The {0} of {1} expires on {2}. Ask the payee for a new {0}.").format(
						row.form, frappe.utils.escape_html(row.party), frappe.format(row.expires_on, "Date")
					),
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value(row.party_type, row.party, PREFIX + "w8_alerted_on", today, update_modified=False)


def setup_new_company(doc, method=None):
	"""A new US company gets its withholding accounts and categories."""
	from usa_compliance.us_payee_tax.sanctions import clear_scope_cache

	clear_scope_cache()
	if doc.country == "United States" and frappe.db.exists("Account", {"company": doc.name}):
		from usa_compliance.us_payee_tax.withholding import setup_company

		setup_company(doc.name)
