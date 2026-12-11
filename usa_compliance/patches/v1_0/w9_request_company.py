"""DEC-052: a W-9 Request names the company that requests it, and an e-delivery consent counts only
for the company it was given to. On a site with one US company, older requests and consents get
that company. Else a consent with no company counts for none (Copy B goes by mail) until a Tax
Manager sets it, and the Error Log lists the profiles."""

import frappe

from usa_compliance.scope import US_COUNTRY


def execute():
	companies = frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name")
	requests = frappe.get_all("W-9 Request", {"company": ("is", "not set")}, pluck="name")
	# A site that never had the profiles has no consent to set (patch payee_tax_on_party).
	consents = []
	if frappe.db.table_exists("Payee Tax Profile"):
		consents = frappe.get_all(
			"Payee Tax Profile",
			{"e_delivery_consent": 1, "e_delivery_company": ("is", "not set")},
			pluck="name",
		)
	if len(companies) == 1:
		for name in requests:
			frappe.db.set_value("W-9 Request", name, "company", companies[0], update_modified=False)
		for name in consents:
			frappe.db.set_value(
				"Payee Tax Profile", name, "e_delivery_company", companies[0], update_modified=False
			)
	else:
		# The /w9 page of a request with no company shows no consent box.
		if consents:
			frappe.log_error(
				"USA Compliance: e-delivery consents with no company",
				"Set Consent Given To on these Payee Tax Profiles, or Copy B goes by mail: "
				+ ", ".join(sorted(consents)),
			)
		if requests:
			frappe.log_error(
				"USA Compliance: W-9 Requests with no company",
				"These W-9 Requests name no company, so their form asks for no e-delivery consent: "
				+ ", ".join(sorted(requests)),
			)
