"""SL-03: gross receipts by state and revenue class (see us_state_and_local/gross_receipts.py)."""

import frappe
from frappe import _

from usa_compliance.scope import applies
from usa_compliance.us_state_and_local.gross_receipts import state_rows


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 70},
		{"fieldname": "revenue_class", "label": _("Revenue Class"), "fieldtype": "Data", "width": 300},
		{"fieldname": "gross_receipts", "label": _("Gross Receipts"), "fieldtype": "Currency", "width": 140},
		{"fieldname": "tax", "label": _("Tax"), "fieldtype": "Data", "width": 90},
		{"fieldname": "rate", "label": _("Rate (%)"), "fieldtype": "Float", "precision": 4, "width": 90},
		{"fieldname": "estimated_tax", "label": _("Estimated Tax"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "note", "label": _("Note"), "fieldtype": "Data", "width": 300},
	]
	if not filters.company or not filters.year:
		return columns, []
	if not applies(filters.company, "state_local"):
		return (
			columns,
			[],
			_("Gross receipts taxes are for a US company with the State and local area turned on."),
		)
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Sales Invoice", "read", throw=True)
	rows = state_rows(filters.company, int(filters.year))
	if not rows:
		return (
			columns,
			[],
			_(
				"No sales invoice submitted in {0}. Gross receipts taxes are figured by state from submitted sales invoices; once you submit invoices, each state that taxes gross receipts shows here."
			).format(filters.year),
		)
	return (
		columns,
		rows,
		_(
			"Rates of the stored state sources: Washington B&O, Ohio CAT, Texas franchise tax. The estimate does not apply deductions, credits or the small business credit; file with each state."
		),
	)
