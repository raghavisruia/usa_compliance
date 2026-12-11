"""DEC-052: a B-notice row names the company that got it. Rows from before have no company: on a
site with one US company they get it; else the Error Log lists them for a Tax Manager. Each profile
with the old reason "B-notice" loses that reason: patch payee_tax_on_party sets the box again from
the payee facts when it saves the payee data on its party."""

import frappe

from usa_compliance.scope import US_COUNTRY


def execute():
	rows = frappe.get_all("US B-Notice", {"company": ("is", "not set")}, ["name", "parent"])
	companies = frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name")
	if rows and len(companies) == 1:
		for row in rows:
			frappe.db.set_value("US B-Notice", row.name, "company", companies[0], update_modified=False)
	elif rows:
		frappe.log_error(
			"USA Compliance: B-notices with no company",
			"Set the company that got each B-notice on these Payee Tax Profiles: "
			+ ", ".join(sorted({r.parent for r in rows})),
		)
	if not frappe.db.table_exists("Payee Tax Profile"):
		return
	frappe.db.set_value(
		"Payee Tax Profile",
		{"backup_withholding_reason": "B-notice"},
		{"backup_withholding": 0, "backup_withholding_reason": None},
		update_modified=False,
	)
