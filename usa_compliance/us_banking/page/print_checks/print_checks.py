"""CHK-06: the print queue. Payments by check with Print Later get their numbers at print time
(core C3 `issue_cheques`); after the print the user marks jammed checks spoiled (`spoil_cheques`)
and prints those payments again with the next numbers."""

import frappe
from frappe import _

from usa_compliance.scope import applies


@frappe.whitelist(methods=["GET"])
def get_print_queue(company: str, bank_account: str | None = None) -> dict:
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("Payment Entry", "read", throw=True)
	if not applies(company, "checks"):
		return {"applies": False}
	accounts = frappe.get_all(
		"Bank Account",
		{"company": company, "is_company_account": 1, "disabled": 0},
		["name", "account", "us_check_stock"],
	)
	templates = [
		t.name
		for t in frappe.get_all("Cheque Print Template", fields=["name", "layout", "unit"])
		if (t.layout and t.layout != "Single cheque") or t.unit == "in"
	]
	ledger = next((a.account for a in accounts if a.name == bank_account), None)
	rows = []
	if ledger:
		rows = frappe.get_list(
			"Payment Entry",
			{
				"company": company,
				"docstatus": 1,
				"print_later": 1,
				"cheque": ("is", "not set"),
				"paid_from": ledger,
			},
			[
				"name",
				"party_name",
				"posting_date",
				"paid_amount_after_tax as paid_amount",
				"paid_from_account_currency as currency",
				"cheque_book",
				"cheque",
			],
			order_by="posting_date asc, name asc",
		)
		rows += ready_to_print(ledger, company)
	return {
		"applies": True,
		"bank_accounts": [a.name for a in accounts],
		"templates": templates,
		"rows": rows,
		"printed": recently_printed(bank_account) if ledger else [],
		"can_spoil": frappe.has_permission("Cheque", "cancel"),
	}


def ready_to_print(ledger: str, company: str) -> list[dict]:
	"""Print Later payments and reissued cheques that are issued but not printed and not cleared: a
	reissue after a spoil, a stale reissue, or a print that failed. Only payments the user may read."""
	pe, cheque = frappe.qb.DocType("Payment Entry"), frappe.qb.DocType("Cheque")
	rows = (
		frappe.qb.from_(pe)
		.join(cheque)
		.on(cheque.name == pe.cheque)
		.select(
			pe.name,
			pe.party_name,
			pe.posting_date,
			pe.paid_amount_after_tax.as_("paid_amount"),
			pe.paid_from_account_currency.as_("currency"),
			pe.cheque_book,
			pe.cheque,
			cheque.cheque_no,
		)
		.where(
			(pe.company == company)
			& (pe.docstatus == 1)
			& (pe.paid_from == ledger)
			& (cheque.status == "Issued")
			& (cheque.printed_on.isnull())
			& (pe.clearance_date.isnull())
			& ((pe.print_later == 1) | (cheque.reissue_of.isnotnull()))
		)
		.orderby(cheque.cheque_no)
		.run(as_dict=True)
	)
	readable = set(
		frappe.get_list("Payment Entry", {"name": ("in", [r.name for r in rows] or [""])}, pluck="name")
	)
	return [r for r in rows if r.name in readable]


def recently_printed(bank_account: str) -> list[dict]:
	"""The checks of this bank account printed in the last 3 days that are still issued: the user marks
	the jammed ones spoiled, also after a reload."""
	from frappe.utils import add_days, now_datetime

	return frappe.get_list(
		"Cheque",
		{
			"bank_account": bank_account,
			"docstatus": 1,
			"status": "Issued",
			"printed_on": (">=", add_days(now_datetime(), -3)),
		},
		["name", "cheque_no", "payment_entry", "party_name", "printed_on"],
		order_by="printed_on desc, cheque_no asc",
	)
