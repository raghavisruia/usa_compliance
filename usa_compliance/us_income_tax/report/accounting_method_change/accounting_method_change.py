# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""TAX-08: the Form 3115 worksheet of a change to the cash method, with the section 481(a)
adjustment by account and its spread, and the section 448(c) gross receipts test."""

import frappe
from frappe import _

from usa_compliance.scope import applies
from usa_compliance.us_income_tax.method_change import get_method_change_worksheet


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "part", "label": _("Part"), "fieldtype": "Data", "width": 190},
		{"fieldname": "item", "label": _("Item"), "fieldtype": "Data", "width": 320},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 160},
	]
	if not filters.company or not filters.year_of_change:
		return columns, []
	if not applies(filters.company, "income_tax"):
		return columns, [], _("The worksheet is for a US company with Income tax turned on.")
	data = get_method_change_worksheet(
		filters.company, int(filters.year_of_change), int(filters.elect_one_year or 0)
	)
	rows = [
		{"part": _("Section 481(a) adjustment"), "item": account, "amount": amount}
		for account, amount in sorted(data["adjustment"]["accounts"].items())
	]
	rows.append(
		{
			"part": _("Section 481(a) adjustment"),
			"item": _("Total"),
			"amount": data["adjustment"]["total"],
			"bold": 1,
		}
	)
	rows += [
		{"part": _("Spread"), "item": _("Tax year {0}").format(row["tax_year"]), "amount": row["amount"]}
		for row in data["spread"]
	]
	test = data["gross_receipts"]
	rows += [
		{"part": _("Section 448(c) gross receipts"), "item": str(year), "amount": amount}
		for year, amount in test["receipts"].items()
	]
	rows.append({"part": _("Section 448(c) gross receipts"), "item": _("Average"), "amount": test["average"]})
	if test["threshold"] is not None:
		rows.append(
			{
				"part": _("Section 448(c) gross receipts"),
				"item": _("Amount of the year"),
				"amount": test["threshold"],
			}
		)
	message = _(
		"Information for Form 3115 (change to the cash method). The adjustment comes from the core cash basis calculation up to the day before the year of change."
	)
	if data["exceptions"]:
		message += " " + _(
			"{0} vouchers stay on the accrual basis in the core calculation and are not in the adjustment: review them on the Tax Lines page (Cash, Exceptions)."
		).format(len(data["exceptions"]))
	if test.get("note"):
		message += " " + test["note"]
	return columns, rows, message
