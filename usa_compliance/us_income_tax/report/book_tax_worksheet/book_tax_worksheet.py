# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""TAX-06, TAX-07: the Schedule M-1 and Schedule M-2 worksheets of a tax year."""

import frappe
from frappe import _

from usa_compliance.scope import applies
from usa_compliance.us_income_tax.book_tax import get_book_tax_worksheets


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "schedule", "label": _("Schedule"), "fieldtype": "Data", "width": 110},
		{"fieldname": "line", "label": _("Line"), "fieldtype": "Data", "width": 70},
		{"fieldname": "caption", "label": _("Caption"), "fieldtype": "Data", "width": 380},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 150},
	]
	if not filters.company or not filters.tax_year:
		return columns, []
	if not applies(filters.company, "income_tax"):
		return columns, [], _("The worksheets are for a US company with Income tax turned on.")
	data = get_book_tax_worksheets(filters.company, int(filters.tax_year))
	if not data["applies"]:
		return (
			columns,
			[],
			_(
				"The worksheets are Schedules M-1 and M-2 of Form 1120 (a C corporation). The tax classification of the company is {0}."
			).format(data["classification"] or _("not set")),
		)
	rows = [{"schedule": "M-1", **row} for row in data["m1"]["rows"]]
	rows += [{"schedule": "M-2", **row} for row in data["m2"]["rows"]]
	message = _(
		"Book amounts are on the accrual basis. Tag accounts with a book-tax difference, and enter the other differences as US Book Tax Adjustments."
	)
	if not frappe.db.exists("Account", {"company": filters.company, "us_tax_line": "1120 L25"}):
		message += " " + _(
			"No account is on Schedule L line 25 (retained earnings), so Schedule M-2 line 1 is 0. Map the retained earnings accounts on the Tax lines page."
		)
	for note in data["m1"].get("notes", []):
		message += " " + note
	return columns, rows, message
