import frappe

from usa_compliance.scope import US_COUNTRY, area_enabled


def extend_bootinfo(bootinfo):
	"""The scope of the fields of a party (a party has no company): the payee area is on and the
	site has a US company."""
	has_us_company = bool(frappe.db.exists("Company", {"country": US_COUNTRY}))
	bootinfo.usa_compliance = {
		"payee_tax": has_us_company and area_enabled("payee_tax"),
		"checks": has_us_company and area_enabled("checks"),
		"ach": has_us_company and area_enabled("ach"),
		"sales_tax": has_us_company and area_enabled("sales_tax"),
	}
