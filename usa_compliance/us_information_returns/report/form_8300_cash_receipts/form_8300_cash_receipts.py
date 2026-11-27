"""OTH-01: the Form 8300 cases of the period with their dates to file by, and the cash receipts of
each payer that are in no case yet."""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.scope import applies
from usa_compliance.us_information_returns.form_8300 import CASE


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "case", "label": _("Case"), "fieldtype": "Link", "options": CASE, "width": 150},
		{"fieldname": "payer", "label": _("Payer"), "fieldtype": "Data", "width": 180},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90},
		{"fieldname": "total", "label": _("Cash"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "threshold_date", "label": _("Threshold Date"), "fieldtype": "Date", "width": 120},
		{"fieldname": "due_on", "label": _("File By"), "fieldtype": "Date", "width": 110},
		{
			"fieldname": "statement_due_on",
			"label": _("Payer Statement By"),
			"fieldtype": "Date",
			"width": 140,
		},
		{"fieldname": "filed_on", "label": _("Filed On"), "fieldtype": "Date", "width": 110},
	]
	if not filters.company or not filters.from_date or not filters.to_date:
		return columns, []
	if not applies(filters.company, "payee_tax"):
		return columns, [], _("Form 8300 is for a US company with the 1099 and payee tax area turned on.")
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Payment Entry", "read", throw=True)
	cases = frappe.get_list(
		CASE,
		filters={
			"company": filters.company,
			"threshold_date": ["between", [filters.from_date, filters.to_date]],
		},
		fields=[
			"name",
			"payer",
			"status",
			"total",
			"threshold_date",
			"due_on",
			"statement_due_on",
			"filed_on",
		],
		order_by="threshold_date",
	)
	rows = [{**c, "case": c.name} for c in cases]
	open_cash = open_receipts(filters)
	rows += [
		{"payer": r.party, "status": _("No case"), "total": flt(r.total, 2), "threshold_date": None}
		for r in open_cash
	]
	if not rows:
		return columns, [], _("No cash receipt in the period.")
	return (
		columns,
		rows,
		_(
			"File each case on the FinCEN BSA E-Filing site within 15 days, and send the payer statement by January 31 of the next year. A row with no case is the cash of a payer in the period that is in no case: no count of 12 months is over the threshold."
		),
	)


def open_receipts(filters) -> list:
	from frappe.query_builder.functions import Sum

	pe, mop = frappe.qb.DocType("Payment Entry"), frappe.qb.DocType("Mode of Payment")
	return (
		frappe.qb.from_(pe)
		.left_join(mop)
		.on(mop.name == pe.mode_of_payment)
		.select(pe.party_type, pe.party, Sum(pe.base_received_amount).as_("total"))
		.where(pe.company == filters.company)
		.where(pe.payment_type == "Receive")
		.where(pe.docstatus == 1)
		.where(pe.posting_date[filters.from_date : filters.to_date])
		.where(pe.us_form_8300_case.isnull() | (pe.us_form_8300_case == ""))
		.where((pe.us_form_of_cash.isnotnull() & (pe.us_form_of_cash != "")) | (mop.type == "Cash"))
		.groupby(pe.party_type, pe.party)
		.run(as_dict=True)
	)
