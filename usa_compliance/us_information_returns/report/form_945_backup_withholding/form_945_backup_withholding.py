"""Form 945 report and worksheet (INF-12): the backup withholding of the year by month. The total
is line 2 of Form 945. The customer files Form 945 through an e-file provider or with an Online
Signature PIN."""

import calendar

import frappe
from frappe import _
from frappe.utils import cint, flt

from usa_compliance.sources import load_data
from usa_compliance.us_payee_tax.withholding import BACKUP_CATEGORY


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company or not filters.tax_year:
		frappe.throw(_("Select the company and the tax year."), title=_("Form 945"))
	frappe.has_permission("Company", "read", filters.company, throw=True)
	return (
		columns(),
		data(filters.company, cint(filters.tax_year)),
		None,
		None,
		summary(filters.company, cint(filters.tax_year)),
	)


def columns():
	return [
		{"fieldname": "month", "label": _("Month"), "fieldtype": "Data", "width": 160},
		{"fieldname": "payments", "label": _("Payments"), "fieldtype": "Int", "width": 110},
		{
			"fieldname": "backup_withholding",
			"label": _("Backup Withholding"),
			"fieldtype": "Currency",
			"width": 180,
		},
	]


def monthly(company: str, tax_year: int) -> dict[int, tuple[int, float]]:
	from usa_compliance.us_banking.returns import reversed_payment_entries

	# A payment that the bank returned (ACH-03) withholds nothing
	returned = sorted(reversed_payment_entries(company, tax_year)) or [""]
	twe = frappe.qb.DocType("Tax Withholding Entry")
	month = frappe.query_builder.functions.Extract("month", twe.withholding_date)
	rows = (
		frappe.qb.from_(twe)
		.select(
			month.as_("month"),
			frappe.query_builder.functions.Count("*").as_("n"),
			frappe.query_builder.functions.Sum(twe.withholding_amount).as_("amount"),
		)
		.where(
			(twe.company == company)
			# ERPNext keeps a matched advance withholding on both documents, once as Duplicate.
			& (frappe.query_builder.functions.Coalesce(twe.status, "") != "Duplicate")
			& (twe.tax_withholding_category == BACKUP_CATEGORY)
			& (twe.docstatus == 1)
			& ~((twe.parenttype == "Payment Entry") & twe.parent.isin(returned))
			& (twe.withholding_date[f"{tax_year}-01-01" : f"{tax_year}-12-31"])
		)
		.groupby(month)
		.run(as_dict=True)
	)
	return {cint(r.month): (cint(r.n), flt(r.amount)) for r in rows}


def data(company: str, tax_year: int) -> list[dict]:
	by_month = monthly(company, tax_year)
	return [
		{
			"month": f"{calendar.month_name[m]} {tax_year}",
			"payments": by_month.get(m, (0, 0))[0],
			"backup_withholding": by_month.get(m, (0, 0.0))[1],
		}
		for m in range(1, 13)
	]


def summary(company: str, tax_year: int) -> list[dict]:
	# SRC: SRC-IRS-07 f945.pdf page 1 line 2 (data/form_945.json)
	line = next(r for r in load_data("form_945")["rows"] if r["line"] == "2")
	total = sum(amount for _n, amount in monthly(company, tax_year).values())
	return [
		{
			"label": _("Form 945 line {0}: {1}").format(line["line"], _(line["label"])),
			"value": total,
			"datatype": "Currency",
			"indicator": "Blue",
		}
	]
