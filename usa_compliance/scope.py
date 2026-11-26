"""Scope check of the app (spec section 3 and 4.4).

`applies(company, area)` is true when the company is a US company and the area is on in
USA Compliance Settings. Each hook, form addition, link, report and job starts with it.
Both reads come from the document cache, so a call for a non-US company costs no query.
"""

import frappe

US_COUNTRY = "United States"

# area key -> field of USA Compliance Settings. "locale" has no switch: it is always on.
AREAS = {
	"locale": None,
	"payee_tax": "enable_payee_tax",
	"checks": "enable_checks",
	"ach": "enable_ach",
	"sales_tax": "enable_sales_tax",
	"income_tax": "enable_income_tax",
	"tax_depreciation": "enable_tax_depreciation",
	"state_local": "enable_state_local",
	"payroll_import": "enable_payroll_import",
}


def is_us_company(company: str | None) -> bool:
	if not company:
		return False
	return frappe.get_cached_value("Company", company, "country") == US_COUNTRY


def check_area(area: str):
	if area not in AREAS:
		frappe.throw(
			frappe._("The area {0} does not exist. Use one of: {1}.").format(area, ", ".join(AREAS)),
			title=frappe._("USA Compliance"),
		)


def area_enabled(area: str) -> bool:
	check_area(area)
	field = AREAS[area]
	if field is None:
		return True
	return bool(frappe.get_cached_doc("USA Compliance Settings").get(field))


def applies(company: str | None, area: str) -> bool:
	check_area(area)
	return is_us_company(company) and area_enabled(area)
