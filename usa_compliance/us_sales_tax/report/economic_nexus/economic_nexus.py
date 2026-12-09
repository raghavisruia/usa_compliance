"""ST-08: sales by ship-to state against the economic nexus threshold of each state."""

import frappe
from frappe import _

from usa_compliance.scope import applies
from usa_compliance.us_sales_tax import nexus


def execute(filters=None):
	filters = frappe._dict(filters or {})
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Sales Invoice", "read", throw=True)
	columns = [
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 70},
		{"fieldname": "sales", "label": _("Sales"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "transactions", "label": _("Transactions"), "fieldtype": "Int", "width": 110},
		{
			"fieldname": "amount_threshold",
			"label": _("Sales Threshold"),
			"fieldtype": "Currency",
			"width": 130,
		},
		{
			"fieldname": "count_threshold",
			"label": _("Transaction Threshold"),
			"fieldtype": "Int",
			"width": 150,
		},
		{"fieldname": "period", "label": _("Period"), "fieldtype": "Data", "width": 200},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "registered", "label": _("Registered"), "fieldtype": "Check", "width": 100},
		{"fieldname": "action", "label": _("Action"), "fieldtype": "Data", "width": 120},
	]
	if not applies(filters.company, "sales_tax"):
		return columns, [], _("The nexus tracker is for a US company with Sales and use tax turned on.")
	rows = nexus.tracker(filters.company, filters.on_date)
	if not rows:
		return (
			columns,
			[],
			_(
				"No submitted sales invoice ships to a state in the periods that the states measure. The tracker compares the sales of each state with its Economic Nexus Rule; a state shows here once the company sells into it."
			),
		)
	return columns, rows
