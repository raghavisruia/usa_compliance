"""SL-03: gross receipts by state and revenue class, and the gross receipts taxes of Washington (B&O,
SRC-STL-07), Ohio (CAT, SRC-STL-08) and Texas (franchise tax, SRC-STL-09).

The state of a sale is that of its shipping address, else of the customer address of the invoice. The
class of an item is its Gross Receipts Class; empty, a stock item is Retailing and another item is
Service and other.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from usa_compliance.sources import load_data

CLASSES = ("Retailing", "Wholesaling", "Service and other")
WA_CLASS = {"Retailing": "retailing", "Wholesaling": "wholesaling", "Service and other": "service"}


def receipts(company: str, year: int) -> dict:
	"""{(state, class): amount} of the submitted sales invoices of the year (returns are negative)."""
	si, item = frappe.qb.DocType("Sales Invoice"), frappe.qb.DocType("Sales Invoice Item")
	it, ship, bill = (
		frappe.qb.DocType("Item"),
		frappe.qb.DocType("Address"),
		frappe.qb.DocType("Address").as_("bill"),
	)
	rows = (
		frappe.qb.from_(item)
		.join(si)
		.on(si.name == item.parent)
		.left_join(it)
		.on(it.name == item.item_code)
		.left_join(ship)
		.on(ship.name == si.shipping_address_name)
		.left_join(bill)
		.on(bill.name == si.customer_address)
		.select(
			ship.us_state_code.as_("ship_state"),
			bill.us_state_code.as_("bill_state"),
			it.us_revenue_class,
			it.is_stock_item,
			item.base_net_amount,
		)
		.where(si.company == company)
		.where(si.docstatus == 1)
		.where(si.posting_date[getdate(f"{year}-01-01") : getdate(f"{year}-12-31")])
		.run(as_dict=True)
	)
	out = {}
	for r in rows:
		state = r.ship_state or r.bill_state or ""
		kind = r.us_revenue_class or ("Retailing" if r.is_stock_item else "Service and other")
		out[(state, kind)] = flt(out.get((state, kind), 0) + flt(r.base_net_amount), 2)
	return out


def in_force(rows: list, year: int) -> list:
	"""The rows in force in the year, the latest first: a later row replaces an earlier one."""
	found = [r for r in rows if getdate(r.get("effective_from") or "1900-01-01").year <= year]
	return sorted(found, key=lambda r: r.get("effective_from") or "1900-01-01", reverse=True)


def older_rate_note(rule: dict, year: int) -> str:
	"""A rate stored for an earlier year is used until a newer one is stored: say so."""
	start = getdate(rule.get("effective_from") or "1900-01-01").year
	if start >= year:
		return ""
	return _("The latest stored rate is in force from {0}. Check the state source for {1}.").format(
		start, year
	)


def wa_rate(kind: str, prior_service: float, year: int):
	rows = [r for r in in_force(load_data("gross_receipts_wa")["rows"], year) if r["class"] == WA_CLASS[kind]]
	for r in rows:
		low, high = r["prior_year_receipts_from"], r["prior_year_receipts_to"]
		if (low is None or prior_service >= low) and (high is None or prior_service <= high):
			return r
	return None


def state_rows(company: str, year: int) -> list:
	current, prior = receipts(company, year), receipts(company, year - 1)
	prior_wa_service = prior.get(("WA", "Service and other"), 0.0)
	oh = in_force(load_data("gross_receipts_oh")["rows"], year)
	# The Texas report of a year takes the accounting year that ends in the year before it
	tx = [r for r in load_data("gross_receipts_tx")["rows"] if year + 1 in r["report_years"]]
	state_total = {}
	for (state, _kind), amount in current.items():
		state_total[state] = flt(state_total.get(state, 0) + amount, 2)
	rows = []
	for (state, kind), amount in sorted(current.items()):
		row = {"state": state or _("No state"), "revenue_class": kind, "gross_receipts": amount}
		if state == "WA":
			rule = wa_rate(kind, prior_wa_service, year)
			if rule:
				row.update(
					tax=_("B&O"),
					rate=flt(rule["rate"] * 100, 6),
					estimated_tax=flt(amount * rule["rate"], 2),
					note=older_rate_note(rule, year),
				)
		elif state == "OH" and oh:
			rule = oh[0]
			row.update(tax=_("CAT"), rate=flt(rule["rate"] * 100, 6), note=older_rate_note(rule, year))
		elif state == "TX" and tx:
			rule = next(
				(
					r
					for r in tx
					if r["class"] == ("retail_wholesale" if kind in ("Retailing", "Wholesaling") else "other")
				),
				None,
			)
			if rule:
				row.update(tax=_("Franchise"), rate=flt(rule["rate"] * 100, 6))
		rows.append(row)
	if oh and state_total.get("OH"):
		rule = oh[0]
		taxable = max(state_total["OH"] - rule["exclusion"], 0)
		rows.append(
			{
				"state": "OH",
				"revenue_class": _("Total over the exclusion of {0}").format(
					frappe.format(rule["exclusion"], {"fieldtype": "Currency"})
				),
				"gross_receipts": flt(taxable, 2),
				"tax": _("CAT"),
				"rate": flt(rule["rate"] * 100, 6),
				"estimated_tax": flt(taxable * rule["rate"], 2),
				"note": older_rate_note(rule, year),
			}
		)
	if tx and state_total.get("TX"):
		# The threshold is on the total revenue of the entity, not on its Texas receipts
		total_revenue = flt(sum(state_total.values()), 2)
		threshold = tx[0]["no_tax_due_threshold"]
		rows.append(
			{
				"state": "TX",
				"revenue_class": _(
					"Total revenue of the company against the no tax due threshold of {0}"
				).format(frappe.format(threshold, {"fieldtype": "Currency"})),
				"gross_receipts": total_revenue,
				"tax": _("Franchise"),
				"note": (
					_("Over the threshold: the tax is on the margin (file the Texas report of {0}).")
					if total_revenue > threshold
					else _("At or below the threshold: no franchise tax is due in the report of {0}.")
				).format(year + 1),
			}
		)
	return rows
