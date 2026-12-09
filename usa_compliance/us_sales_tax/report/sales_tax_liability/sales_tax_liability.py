"""ST-04: sales tax liability by state and jurisdiction for a period, on the reporting basis of
each registration, tied to the tax payable accounts of the registrations."""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.scope import applies
from usa_compliance.us_sales_tax import liability
from usa_compliance.us_sales_tax.exemption import sales_tax_accounts


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("from_date") or not filters.get("to_date"):
		frappe.throw(_("Select the From Date and the To Date of the period."), title=_("Sales Tax Liability"))
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Sales Invoice", "read", throw=True)
	columns = [
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 70},
		{"fieldname": "jurisdiction", "label": _("Jurisdiction"), "fieldtype": "Data", "width": 220},
		{"fieldname": "basis", "label": _("Basis"), "fieldtype": "Data", "width": 80},
		{"fieldname": "gross_sales", "label": _("Gross Sales"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "exempt_sales", "label": _("Exempt Sales"), "fieldtype": "Currency", "width": 120},
		{
			"fieldname": "marketplace_sales",
			"label": _("Marketplace Sales"),
			"fieldtype": "Currency",
			"width": 140,
		},
		{
			"fieldname": "non_taxable_sales",
			"label": _("Non-Taxable Sales"),
			"fieldtype": "Currency",
			"width": 140,
		},
		{"fieldname": "taxable_sales", "label": _("Taxable Sales"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "tax", "label": _("Tax"), "fieldtype": "Currency", "width": 120},
		{
			"fieldname": "account",
			"label": _("Account"),
			"fieldtype": "Link",
			"options": "Account",
			"width": 200,
		},
	]
	if not applies(filters.company, "sales_tax"):
		return columns, [], _("Sales tax is for a US company with Sales and use tax turned on.")
	rows = liability.liability(filters.company, filters.from_date, filters.to_date, filters.get("state"))
	# The same accounts as the lines of the report
	accounts = sorted(sales_tax_accounts(filters.company))
	use_tax = frappe.get_cached_value("Company", filters.company, "us_use_tax_payable_account")
	if use_tax and use_tax not in accounts:
		accounts.append(use_tax)
	in_force = liability.registrations(filters.company, filters.from_date, filters.to_date).values()
	cash = any(liability.basis_of(r) == "Cash" for r in in_force)
	report_tax = flt(sum(r["tax"] for r in rows), 2)
	ledger = liability.tie_out(filters.company, filters.from_date, filters.to_date, accounts)
	summary = [
		{"label": _("Tax in the Report"), "value": report_tax, "datatype": "Currency"},
		{"label": _("Tax on the Payable Accounts"), "value": ledger, "datatype": "Currency"},
		{
			"label": _("Difference"),
			"value": flt(report_tax - ledger, 2),
			"datatype": "Currency",
			# No tax on either side is nothing to tie out, not a match
			"indicator": difference_indicator(report_tax, ledger, accounts, filters.get("state"), cash)
			if rows or ledger
			else "Gray",
		},
	]
	message = None
	if not rows:
		message = _(
			"No sales invoice with sales tax is submitted in this period. The liability comes from the tax on submitted sales invoices; check the period and the company, or add a Tax Registration for the states you collect in."
		)
	elif cash:
		message = _(
			"A registration reports on the cash basis: its tax counts when the customer pays, but the payable accounts take it when the invoice is made, so the two totals differ."
		)
	elif filters.get("state"):
		message = _("The payable accounts hold the tax of every state: clear the state filter to tie out.")
	return columns, rows, message, None, summary


def difference_indicator(report_tax, ledger, accounts, state, cash) -> str:
	"""Green when the report ties to the accounts, Red when it does not, Gray when it cannot."""
	if state or cash or not accounts:
		return "Gray"
	return "Green" if abs(report_tax - ledger) < 0.01 else "Red"
