"""The Setup page of the app (DEC-222, the UX rethink): a checklist for one company, each row with its
state (Done, Needs Input, Weak, Not Used) and one action, and the rates of the year that the app
ships, each with the publication it comes from.

A row of an area that is off is Not Used; a System Manager turns the area on from the row.
"""

import frappe
from frappe import _
from frappe.utils import cint, comma_and, fmt_money, getdate, now_datetime, nowdate

from usa_compliance.scope import AREAS, area_enabled, is_us_company

DONE, NEEDS_INPUT, WEAK, NOT_USED = "Done", "Needs Input", "Weak", "Not Used"
GUIDED_SETUP = "/app/usa-compliance-setup"


def row(key, name, state, detail, action, route=None, area=None):
	return {
		"key": key,
		"name": _(name),
		"state": state,
		"detail": detail,
		"action": _(action),
		"route": route,
		"area": area,
	}


def not_used(key, name, area, detail):
	return row(key, name, NOT_USED, detail, "Use It", area=area)


@frappe.whitelist(methods=["GET"])
def get_checklist(company: str) -> dict:
	frappe.has_permission("Company", "read", company, throw=True)
	if not is_us_company(company):
		return {"company": company, "us": False, "rows": [], "rates": []}
	rows = [
		classification_row(company),
		tax_ids_row(company),
		bank_accounts_row(company),
		checks_row(company),
		payees_row(company),
		payment_controls_row(),
		deposits_row(company),
		sales_tax_row(company),
		payroll_row(company),
	]
	rows = [r for r in rows if r]
	return {
		"company": company,
		"us": True,
		"rows": rows,
		"ready": sum(1 for r in rows if r["state"] in (DONE, NOT_USED)),
		"checked_at": str(now_datetime()),
		"can_turn_on": "System Manager" in frappe.get_roles(),
		"rates_year": getdate(nowdate()).year,
		"rates": get_rates(getdate(nowdate()).year),
	}


def classification_row(company):
	if not area_enabled("income_tax"):
		return not_used(
			"classification", "Tax Classification", "income_tax", _("Income tax return prep is off.")
		)
	value = frappe.get_cached_value("Company", company, "us_tax_classification")
	if value:
		tax_return = frappe.get_cached_value("Company", company, "us_tax_return")
		detail = _("Files as {0}").format(value) + (f" ({tax_return})" if tax_return else "")
		return row("classification", "Tax Classification", DONE, detail, "Review", "/app/tax-return-prep")
	return row(
		"classification",
		"Tax Classification",
		NEEDS_INPUT,
		_("Needed for the lines of the income tax return."),
		"Choose",
		"/app/tax-return-prep",
	)


def tax_ids_row(company):
	from usa_compliance.usa_compliance.page.usa_compliance_setup.usa_compliance_setup import (
		company_address,
	)

	ein = frappe.get_cached_value("Company", company, "us_ein_masked")
	address = company_address(company)
	if ein and address:
		return row(
			"tax_ids",
			"Tax IDs and Address",
			DONE,
			_("EIN {0} and the business address on file.").format(ein),
			"Review",
			GUIDED_SETUP,
		)
	missing = [label for label, ok in ((_("the EIN"), ein), (_("the business address"), address)) if not ok]
	return row(
		"tax_ids",
		"Tax IDs and Address",
		NEEDS_INPUT,
		_("Add {0}.").format(comma_and(missing, add_quotes=False)) if missing else "",
		"Add",
		GUIDED_SETUP,
	)


def bank_accounts_row(company):
	if not frappe.has_permission("Bank Account", "read"):
		return None
	count = frappe.db.count("Bank Account", {"company": company, "is_company_account": 1, "disabled": 0})
	if count:
		return row(
			"bank_accounts",
			"Bank Accounts",
			DONE,
			_("{0} company bank account(s).").format(count),
			"Review",
			"/app/bank-account?is_company_account=1",
		)
	return row(
		"bank_accounts",
		"Bank Accounts",
		NEEDS_INPUT,
		_("No company bank account yet. Payments, checks and Positive Pay need one."),
		"Add",
		"/app/bank-account/new",
	)


def checks_row(company):
	if not area_enabled("checks"):
		return not_used("checks", "Checks", "checks", _("Check printing is off."))
	from usa_compliance.us_banking.checks import checks_state

	if checks_state(company)["done"]:
		return row(
			"checks", "Checks", DONE, _("A bank account is ready to print checks."), "Review", GUIDED_SETUP
		)
	return row(
		"checks",
		"Checks",
		NEEDS_INPUT,
		_("Choose the bank account, check layout and next check number."),
		"Set Up",
		GUIDED_SETUP,
	)


def payees_row(company):
	if not area_enabled("payee_tax"):
		return not_used("payees", "1099 Payees", "payee_tax", _("1099 reporting is off."))
	from usa_compliance.us_payee_tax.payee import can_read_payees, count_payees

	if not can_read_payees():
		return None
	count = count_payees()
	if count:
		return row(
			"payees",
			"1099 Payees",
			DONE,
			_("{0} payee(s) with a tax form on file.").format(count),
			"Review",
			"/app/1099-year-end?tab=payees",
		)
	return row(
		"payees",
		"1099 Payees",
		NEEDS_INPUT,
		_("No payee tax profile yet. Request a W-9 from each supplier you pay for services."),
		"Request W-9s",
		"/app/1099-year-end?tab=payees",
	)


def payment_controls_row():
	if not area_enabled("ach"):
		return not_used("payment_controls", "Payment Controls", "ach", _("Payment runs and ACH are off."))
	from usa_compliance.us_banking.ach import payment_controls_state

	if payment_controls_state()["done"]:
		return row(
			"payment_controls",
			"Payment Controls",
			DONE,
			_("Approval and the red flags of payment runs are set."),
			"Review",
			GUIDED_SETUP,
		)
	return row(
		"payment_controls",
		"Payment Controls",
		WEAK,
		_("No approval rule for payment runs yet."),
		"Set a Rule",
		GUIDED_SETUP,
	)


def deposits_row(company):
	from usa_compliance.us_banking.deposits import deposits_state

	if deposits_state(company)["done"]:
		return row(
			"deposits",
			"Bank Deposits",
			DONE,
			_("How customer payments reach the bank is set."),
			"Review",
			GUIDED_SETUP,
		)
	return row(
		"deposits",
		"Bank Deposits",
		NEEDS_INPUT,
		_("Choose whether customer payments wait in Undeposited Funds."),
		"Choose",
		GUIDED_SETUP,
	)


def sales_tax_row(company):
	if not area_enabled("sales_tax"):
		return not_used("sales_tax", "Sales Tax", "sales_tax", _("Sales tax is off."))
	if not frappe.has_permission("Tax Registration", "read"):
		return None
	count = frappe.db.count("Tax Registration", {"company": company})
	if count:
		return row(
			"sales_tax",
			"Sales Tax",
			DONE,
			_("Registered in {0} state(s).").format(count),
			"Review",
			"/app/sales-tax-by-state?tab=registrations",
		)
	return row(
		"sales_tax",
		"Sales Tax",
		NEEDS_INPUT,
		_("No state registration yet."),
		"Add a State",
		"/app/tax-registration/new",
	)


def payroll_row(company):
	if not area_enabled("payroll_import"):
		return not_used(
			"payroll",
			"Payroll Import",
			"payroll_import",
			_("Import of payroll journals from a provider is off."),
		)
	if not frappe.has_permission("Payroll Provider Map", "read"):
		return None
	count = frappe.db.count("Payroll Provider Map")
	if count:
		return row(
			"payroll",
			"Payroll Import",
			DONE,
			_("{0} provider map(s).").format(count),
			"Review",
			"/app/payroll-provider-map",
		)
	return row(
		"payroll",
		"Payroll Import",
		NEEDS_INPUT,
		_("Map your provider's journal export once; then each pay date is one file."),
		"Map a Provider",
		"/app/payroll-provider-map/new",
	)


@frappe.whitelist(methods=["POST"])
def turn_on(area: str) -> dict:
	"""Turn an area on from its Not Used row (System Manager)."""
	frappe.only_for("System Manager")
	field = AREAS.get(area)
	if not field:
		frappe.throw(_("This area cannot be turned on here."), title=_("Setup"))
	settings = frappe.get_single("USA Compliance Settings")
	settings.set(field, 1)
	settings.save()
	return {"area": area, "on": True}


# Plain names of the shipped tax year values (US Tax Year Value keys)
RATE_NAMES = {
	"backup_withholding_rate": "Backup Withholding Rate",
	"same_day_ach_limit": "Same Day ACH Limit per Entry",
	"gross_receipts_test_448c": "Gross Receipts Test, Section 448(c)",
	"section_179_limit": "Section 179 Maximum Deduction",
	"section_179_phase_out": "Section 179 Phase-Out Threshold",
	"form_8300_threshold": "Form 8300 Cash Threshold",
}
AUTO_YEARS = {"1": "Year 1", "2": "Year 2", "3": "Year 3", "later": "Later Years"}


def rate_name(key: str) -> str:
	if key in RATE_NAMES:
		return _(RATE_NAMES[key])
	parts = key.split(":")
	if parts[0] == "1099_threshold" and len(parts) == 3:
		return _("{0} Box {1} Reporting Threshold").format(parts[1], parts[2])
	if parts[0] == "280f_limit" and len(parts) == 3:
		bonus = _("With Bonus") if parts[1] == "bonus" else _("Without Bonus")
		return _("Passenger Auto Depreciation Limit, {0} ({1})").format(
			_(AUTO_YEARS.get(parts[2], parts[2])), bonus
		)
	return key


def rate_value(row) -> str:
	value = frappe.parse_json(row.value) if isinstance(row.value, str) else row.value
	if row.value_type == "Percent":
		return f"{value}%"
	if row.value_type == "Currency":
		return fmt_money(value, precision=0, currency="USD")
	return str(value)


def get_rates(year: int) -> list[dict]:
	"""The values of the year (and the values that hold for every year), in the order of their name."""
	if not frappe.has_permission("US Tax Year Value", "read"):
		return []
	rows = frappe.get_all(
		"US Tax Year Value",
		filters={"tax_year": ("in", [year, 0])},
		fields=["name", "key", "tax_year", "value_type", "value", "source_title", "source_url"],
	)
	rows += frappe.get_all(
		"US Tax Year Value",
		filters={"tax_year": ("is", "not set")},
		fields=["name", "key", "tax_year", "value_type", "value", "source_title", "source_url"],
	)
	seen, out = set(), []
	for r in rows:
		if r.name in seen:
			continue
		seen.add(r.name)
		out.append(
			{
				"name": rate_name(r.key),
				"value": rate_value(r),
				"year": cint(r.tax_year) or None,
				"source": r.source_title,
				"url": r.source_url,
				"record": r.name,
			}
		)
	return sorted(out, key=lambda r: r["name"])
