"""Tax registrations (ST-05): the filing calendar of each registration on the Home page, and the
states of the TaxJar nexus list."""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, get_last_day, getdate

from usa_compliance.scope import applies

MONTHS = {"Monthly": 1, "Quarterly": 3, "Semiannual": 6, "Annual": 12}


def period_of(frequency: str, on_date) -> tuple:
	"""The filing period of the frequency that holds the date."""
	on_date = getdate(on_date)
	months = MONTHS[frequency]
	first_month = ((on_date.month - 1) // months) * months + 1
	start = getdate(f"{on_date.year}-{first_month:02d}-01")
	return start, get_last_day(add_months(start, months - 1))


def due_date(registration, period_end):
	"""The due day of the month after the period (the day of the state's notice), at most the
	last day of that month."""
	month_after = add_months(getdate(period_end), 1)
	last = get_last_day(month_after)
	if not registration.due_day:
		frappe.throw(
			_("Set the Due Day of Tax Registration {0}: the day of the month on the state's notice.").format(
				registration.name
			),
			title=_("Tax Registration"),
		)
	day = min(int(registration.due_day), last.day)
	return getdate(f"{month_after.year}-{month_after.month:02d}-{day:02d}")


def filing_calendar(company: str, on_date, count: int = 3) -> list[dict]:
	"""The next returns of each registration that is in force: period and due date."""
	rows = []
	for reg in frappe.get_all(
		"Tax Registration",
		filters={"company": company},
		fields=["name", "state", "tax_type", "frequency", "due_day", "start_date", "end_date"],
	):
		if not reg.due_day:
			# A registration with no due day (saved before the field was required) shows no date
			continue
		start, end = period_of(reg.frequency, add_months(on_date, -MONTHS[reg.frequency]))
		for _n in range(count):
			if reg.end_date and getdate(start) > getdate(reg.end_date):
				break
			if getdate(end) >= getdate(reg.start_date):
				rows.append(
					{
						"registration": reg.name,
						"state": reg.state,
						"tax_type": reg.tax_type,
						"period_start": start,
						"period_end": end,
						"date": due_date(reg, end),
					}
				)
			start, end = period_of(reg.frequency, add_days(end, 1))
	return rows


def home_due_dates(company, on_date) -> list[dict]:
	"""Hook accounting_home_due_dates of core: the returns that are due."""
	if not applies(company, "sales_tax"):
		return []
	return [
		{
			"date": row["date"],
			"label": _("{0} {1} return, {2} to {3}").format(
				row["state"],
				_(row["tax_type"]).lower(),
				frappe.format(row["period_start"], "Date"),
				frappe.format(row["period_end"], "Date"),
			),
			"route": f"/app/tax-registration/{row['registration']}",
		}
		for row in filing_calendar(company, on_date)
		if getdate(row["date"]) >= getdate(on_date)
	]


def home_attention(company, on_date) -> list[dict]:
	"""Hook accounting_home_attention of core: certificates that expire, purchases to review."""
	if not applies(company, "sales_tax"):
		return []
	return [
		{
			"label": _("Exemption Certificates That Expire Soon"),
			"count": frappe.db.count("Exemption Certificate", {"company": company, "status": "Expiring"}),
			"route": "/app/exemption-certificate?status=Expiring",
		},
		{
			"label": _("Purchases Without Tax to Review"),
			"count": frappe.db.count(
				"Purchase Invoice", {"company": company, "docstatus": 1, "us_use_tax_state": "Not reviewed"}
			),
			"route": "/app/use-tax-review",
		},
	]


@frappe.whitelist(methods=["GET"])
def get_nexus_states_to_register(company: str) -> list[str]:
	"""The states of the TaxJar nexus list of the company that have no sales tax registration."""
	from usa_compliance.us_sales_tax.provider import TaxJarProvider

	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("Tax Registration", "create", throw=True)
	from frappe.utils import getdate, nowdate

	today = getdate(nowdate())
	registered = {
		row.state
		for row in frappe.get_all(
			"Tax Registration",
			filters={"company": company, "tax_type": "Sales and use", "start_date": ["<=", today]},
			fields=["state", "end_date"],
		)
		if not row.end_date or getdate(row.end_date) >= today
	}
	return [state for state in TaxJarProvider().nexus_states(company) if state not in registered]
