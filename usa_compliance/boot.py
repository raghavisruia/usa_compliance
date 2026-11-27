import frappe

from usa_compliance.scope import US_COUNTRY, area_enabled
from usa_compliance.status import STATUS, status_doctypes
from usa_compliance.us_income_tax.method_change import inventory_cash_method_available


def extend_bootinfo(bootinfo):
	"""The scope of the fields of a party (a party has no company): the payee area is on and the
	site has a US company."""
	has_us_company = bool(frappe.db.exists("Company", {"country": US_COUNTRY}))
	bootinfo.usa_compliance = {
		"payee_tax": has_us_company and area_enabled("payee_tax"),
		"checks": has_us_company and area_enabled("checks"),
		"ach": has_us_company and area_enabled("ach"),
		"sales_tax": has_us_company and area_enabled("sales_tax"),
		"income_tax": has_us_company and area_enabled("income_tax"),
		"tax_depreciation": has_us_company and area_enabled("tax_depreciation"),
		"state_local": has_us_company and area_enabled("state_local"),
		# UX-06: the one lookup of the status pills
		"status": STATUS,
		"status_doctypes": status_doctypes(),
		"inventory_cash_method": has_us_company and inventory_cash_method_available(),
		# The fields of an account show for an account of a US company only
		"us_companies": frappe.get_all("Company", filters={"country": US_COUNTRY}, pluck="name")
		if has_us_company
		else [],
	}
