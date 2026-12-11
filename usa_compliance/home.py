"""Home of the USA Compliance app (WS-08 for the app's own desk): what is due, what needs attention,
and the state of each area, for one US company.

Each row is built only when its area is on and the user can read its source, and each row opens the
screen that clears it. The due dates are the ones the app figures from its sourced rules (sales tax
filing calendars, Form 8300); the app's hooks usa_compliance_home_due_dates and
usa_compliance_home_attention give them.
"""

import frappe
from frappe import _
from frappe.utils import add_days, getdate, nowdate

from usa_compliance.scope import applies, is_us_company
from usa_compliance.us_payee_tax.payee import can_read_payees, count_payees

APP = "usa_compliance"
DUE_DATE_WINDOW_DAYS = 120


@frappe.whitelist(methods=["GET"])
def get_home(company: str, on_date: str | None = None) -> dict:
	frappe.has_permission("Company", "read", company, throw=True)
	if not is_us_company(company):
		return {"company": company, "us": False}
	on_date = getdate(on_date or nowdate())
	attention = get_attention(company, on_date)
	return {
		"company": company,
		"us": True,
		"window_days": DUE_DATE_WINDOW_DAYS,
		"due_dates": get_due_dates(company, on_date),
		"attention": attention,
		"areas": get_areas(company),
	}


def get_companies() -> list[str]:
	return frappe.get_list("Company", {"country": "United States"}, pluck="name", order_by="name")


def hook_rows(hook: str, company, on_date) -> list[dict]:
	rows = []
	for method in frappe.get_hooks(hook, app_name=APP):
		rows += frappe.get_attr(method)(company, on_date) or []
	return rows


def get_due_dates(company, on_date) -> list[dict]:
	last = add_days(on_date, DUE_DATE_WINDOW_DAYS)
	rows = [
		{**row, "route": route_of(row.get("route"))}
		for row in hook_rows("usa_compliance_home_due_dates", company, on_date)
		if on_date <= getdate(row["date"]) <= last
	]
	return sorted(rows, key=lambda row: getdate(row["date"]))


def get_attention(company, on_date) -> list[dict]:
	rows = setup_rows(company) + payment_rows(company) + payee_rows(company) + income_tax_rows(company)
	for row in hook_rows("usa_compliance_home_attention", company, on_date):
		rows.append({**row, "area": area_of_route(row.get("route"))})
	return [{**row, "route": route_of(row.get("route"))} for row in rows if row.get("count")]


def can_read(doctype) -> bool:
	return bool(frappe.has_permission(doctype, "read"))


def setup_rows(company) -> list[dict]:
	"""The guided setup steps that are not done, as one row."""
	if not frappe.has_permission("Company", "write"):
		return []
	from usa_compliance.usa_compliance.page.usa_compliance_setup.usa_compliance_setup import get_state

	state = get_state()
	steps = {step["key"]: step["label"] for step in state["steps"]}
	this = next((c for c in state["companies"] if c["name"] == company), None)
	if not this:
		return []
	# The tax classification of the company has its own row when income tax is on
	skip = {"company"} if income_tax_rows(company) else set()
	missing = [label for key, label in steps.items() if key not in skip and not this["steps"].get(key)]
	if not missing:
		return []
	return [
		{
			"label": _("Finish Setup"),
			"detail": ", ".join(missing),
			"count": len(missing),
			"route": "/app/compliance-setup",
			"area": "Setup",
		}
	]


def payment_rows(company) -> list[dict]:
	rows = []
	if applies(company, "ach") and can_read("Payment Order"):
		from usa_compliance.us_banking.controls import get_payment_runs

		counts = (get_payment_runs(company) or {}).get("counts") or {}
		rows.append(
			{
				"label": _("Payment Runs That Need Approval"),
				"count": counts.get("Needs approval", 0),
				"route": "/app/payment-runs",
				"area": "Payments and Banking",
			}
		)
	if applies(company, "ach") and can_read("ACH Return"):
		rows.append(
			{
				"label": _("ACH Returns to Review"),
				"count": frappe.db.count("ACH Return", {"company": company, "status": "Review"}),
				"route": "/app/bank-exceptions?tab=ach_returns",
				"area": "Payments and Banking",
			}
		)
	return rows


def payee_rows(company) -> list[dict]:
	"""The payee tax data is kept for all companies; the company of a 1099 is the payer."""
	if not (applies(company, "payee_tax") and can_read_payees()):
		return []
	return [
		{
			"label": _("Payees Whose TIN Did Not Match"),
			"count": count_payees({"tin_match_status": ("in", ["Not matched", "Invalid request"])}),
			"route": "/app/1099-year-end?tab=payees",
			"area": "1099 and Payees",
		},
		{
			"label": _("Payees Under Backup Withholding"),
			"count": count_payees({"backup_withholding": 1}),
			"route": "/app/1099-year-end?tab=payees",
			"area": "1099 and Payees",
		},
	]


def income_tax_rows(company) -> list[dict]:
	if not applies(company, "income_tax"):
		return []
	if frappe.get_cached_value("Company", company, "us_tax_classification"):
		return []
	return [
		{
			"label": _("Choose How the Company Files Its Income Tax"),
			"count": 1,
			"route": "/app/tax-return-prep",
			"area": "Income Tax",
		}
	]


ROUTE_AREAS = {
	"exemption-certificate": "Sales Tax",
	"use-tax-review": "Sales Tax",
	"tax-registration": "Sales Tax",
	"form-8300": "Other Federal Reports",
}


def area_of_route(route) -> str | None:
	path = route_of(route)
	for key, area in ROUTE_AREAS.items():
		if key in path:
			return area
	return None


def route_of(route) -> str:
	"""A route of a hook row as a desk path: a list route of core ([`List`, doctype, filters]) or a
	path that starts with /app/."""
	if isinstance(route, list | tuple):
		if route and route[0] == "List":
			return "/app/" + frappe.scrub(route[1]).replace("_", "-")
		return "/app/" + "/".join(str(part) for part in route if isinstance(part, str))
	return route or ""


def get_areas(company) -> list[dict]:
	"""Each job page that shows (DEC-221), with what is open in its tabs."""
	from usa_compliance.jobs import JOBS, get_job, job_shows
	from usa_compliance.workspace import JOB_PAGES

	areas = []
	for _label, (page, icon) in JOB_PAGES.items():
		if not (frappe.db.exists("Page", page) and job_shows(page)):
			continue
		job = get_job(page, company)
		areas.append(
			{
				"key": page,
				"label": _(JOBS[page]["title"]),
				"purpose": job["purpose"],
				"icon": icon,
				# A company with no tax classification has one more open item on Tax Return Prep
				"open": sum(t["count"] or 0 for t in job["tabs"])
				+ (1 if job.get("classification") and not job["classification"]["value"] else 0),
				"link_type": "Page",
				"link_to": page,
			}
		)
	return areas
