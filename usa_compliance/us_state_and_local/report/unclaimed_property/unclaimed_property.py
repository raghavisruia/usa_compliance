"""SL-01: outstanding checks and customer credits by state, with the dormancy period of the state
(SRC-STL-02) and the date each is presumed abandoned."""

import frappe
from frappe import _

from usa_compliance.scope import applies
from usa_compliance.us_state_and_local import unclaimed


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 70},
		{"fieldname": "reference_doctype", "label": _("Type"), "fieldtype": "Data", "width": 120},
		{
			"fieldname": "reference_name",
			"label": _("Document"),
			"fieldtype": "Dynamic Link",
			"options": "reference_doctype",
			"width": 160,
		},
		{
			"fieldname": "party",
			"label": _("Owner"),
			"fieldtype": "Dynamic Link",
			"options": "party_type",
			"width": 180,
		},
		{"fieldname": "property_type", "label": _("NAUPA Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "last_activity_date", "label": _("Last Activity"), "fieldtype": "Date", "width": 110},
		{"fieldname": "dormancy_years", "label": _("Dormancy (Years)"), "fieldtype": "Float", "width": 110},
		{"fieldname": "dormant_on", "label": _("Presumed Abandoned"), "fieldtype": "Date", "width": 130},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "note", "label": _("Note"), "fieldtype": "Data", "width": 260},
	]
	if not filters.company or not filters.on_date:
		return columns, []
	if not applies(filters.company, "state_local"):
		return (
			columns,
			[],
			_("Unclaimed property is for a US company with the State and local area turned on."),
		)
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission(unclaimed.REPORT, "read", throw=True)
	rows = unclaimed.properties(filters.company, filters.on_date, (filters.state or "").upper() or None)
	if filters.only_reportable:
		rows = [r for r in rows if r.reportable]
	if not rows:
		return columns, [], _("No outstanding check or customer credit is open on this date.")
	return (
		columns,
		rows,
		_(
			"The dormancy periods are those of the NAUPA state-by-state reporting information; each state agency verifies them. Make an Unclaimed Property Report for each state to move the property to the liability and get the NAUPA II file."
		),
	)
