"""OTH-02: Form 5472 Part IV for each foreign related party of a company that is 25% or more
foreign-owned. The lines (data/form_5472.json, SRC-IRS-24) take the submitted invoices of the tax
year with the party: a stock item is stock in trade, a fixed asset item is tangible property other
than stock in trade, another item is a service. The other lines (loans, interest, rents, royalties)
are not figured: the report says so."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_income_tax.tax_lines import period_of_year


def kind_of(row) -> str:
	if row.is_fixed_asset:
		return "fixed_asset"
	return "stock" if row.is_stock_item else "service"


def amounts(company: str, from_date, to_date) -> dict:
	"""{(party_type, party): {fills key: amount}} of the related parties."""
	out = {}
	for doctype, party_field, party_type, side in (
		("Sales Invoice", "customer", "Customer", "received"),
		("Purchase Invoice", "supplier", "Supplier", "paid"),
	):
		inv, item = frappe.qb.DocType(doctype), frappe.qb.DocType(f"{doctype} Item")
		party, it = frappe.qb.DocType(party_type), frappe.qb.DocType("Item")
		rows = (
			frappe.qb.from_(item)
			.join(inv)
			.on(inv.name == item.parent)
			.join(party)
			.on(party.name == inv[party_field])
			.left_join(it)
			.on(it.name == item.item_code)
			.select(inv[party_field].as_("party"), it.is_stock_item, it.is_fixed_asset, item.base_net_amount)
			.where(inv.company == company)
			.where(inv.docstatus == 1)
			.where(party.us_related_party == 1)
			.where(inv.posting_date[getdate(from_date) : getdate(to_date)])
			.run(as_dict=True)
		)
		for r in rows:
			bucket = out.setdefault((party_type, r.party), {})
			key = f"{side}:{kind_of(r)}"
			bucket[key] = flt(bucket.get(key, 0) + flt(r.base_net_amount), 2)
			bucket[f"{side}:total"] = flt(bucket.get(f"{side}:total", 0) + flt(r.base_net_amount), 2)
	return out


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{
			"fieldname": "party",
			"label": _("Related Party"),
			"fieldtype": "Dynamic Link",
			"options": "party_type",
			"width": 180,
		},
		{"fieldname": "country", "label": _("Country"), "fieldtype": "Data", "width": 110},
		{"fieldname": "line", "label": _("Line"), "fieldtype": "Data", "width": 60},
		{"fieldname": "caption", "label": _("Caption"), "fieldtype": "Data", "width": 420},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 140},
	]
	if not filters.company or not filters.year:
		return columns, []
	if not applies(filters.company, "payee_tax"):
		return columns, [], _("Form 5472 is for a US company with the 1099 and payee tax area turned on.")
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Sales Invoice", "read", throw=True)
	frappe.has_permission("Purchase Invoice", "read", throw=True)
	if not frappe.get_cached_value("Company", filters.company, "us_foreign_owned"):
		return (
			columns,
			[],
			_(
				"Form 5472 is for a company that is 25% or more foreign-owned. Check 25% or More Foreign-Owned on the company."
			),
		)
	from_date, to_date = period_of_year(filters.company, int(filters.year))
	lines = load_data("form_5472")["rows"]
	rows = []
	for (party_type, party), values in sorted(amounts(filters.company, from_date, to_date).items()):
		country = frappe.db.get_value(party_type, party, "us_party_country")
		for line in lines:
			rows.append(
				{
					"party_type": party_type,
					"party": party,
					"country": country,
					"line": line["line"],
					"caption": line["caption"],
					"amount": values.get(line["fills"], 0.0),
				}
			)
	if not rows:
		return columns, [], _("No invoice of the year with a party marked Related Party (Form 5472).")
	return (
		columns,
		rows,
		_(
			"One Form 5472 for each related party. Not figured: amounts borrowed or loaned, interest, rents, royalties, commissions and the other lines of Part IV; add them from the ledger."
		),
	)
