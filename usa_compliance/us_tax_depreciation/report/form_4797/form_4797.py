# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""FA-08: Form 4797 Part III for the assets disposed of in the tax year: the gain and the recapture
of section 1245 property (the smaller of the gain and the depreciation) and of section 1250 property
(straight line: no additional depreciation, line 26g is 0)."""

import frappe
from frappe import _
from frappe.utils import add_years, flt, getdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_tax_depreciation import macrs


def execute(filters=None):
	filters = frappe._dict(filters or {})
	captions = {r["line"]: r["caption"] for r in load_data("form_4797")["tables"]["lines"]}
	columns = [
		{"fieldname": "asset", "label": _("Asset"), "fieldtype": "Link", "options": "Asset", "width": 140},
		{"fieldname": "section", "label": _("Section"), "fieldtype": "Data", "width": 80},
		{"fieldname": "acquired", "label": _("Date Acquired"), "fieldtype": "Date", "width": 110},
		{"fieldname": "sold", "label": _("Date Sold"), "fieldtype": "Date", "width": 110},
	] + [
		{
			"fieldname": f"line_{line}",
			"label": f"{line} {captions[line]}",
			"fieldtype": "Currency",
			"width": 150,
		}
		for line in ("20", "21", "22", "23", "24", "25b", "26g")
	]
	if not filters.company or not filters.tax_year:
		return columns, []
	if not applies(filters.company, "tax_depreciation"):
		return (
			columns,
			[],
			_(
				"Tax depreciation is for a US company with Tax Depreciation turned on in USA Compliance Settings."
			),
		)
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Asset", "read", throw=True)
	names = macrs.readable_names(filters.company)
	notes = []
	rows = macrs.readable(
		dispositions(filters.company, int(filters.tax_year), filters.finance_book, notes=notes, names=names),
		filters.company,
		names,
	)
	if notes:
		return columns, rows, " ".join(notes)
	if not rows:
		return (
			columns,
			[],
			_(
				"No asset with a MACRS class was sold at a gain in {0} after more than one year. A loss goes in Part I and a sale within a year in Part II: this report does not show them."
			).format(filters.tax_year),
		)
	return columns, rows


def dispositions(
	company: str,
	tax_year: int,
	finance_book: str | None = None,
	assets: list | None = None,
	notes: list | None = None,
	names: set | None = None,
) -> list:
	"""The Part III rows of the year. `notes` gets a note for each sold asset whose depreciation is
	not figured in full (no stored bonus source, no ADS period): its row would show too little
	depreciation allowed, so it is left out."""
	engine = macrs.Engine(company, finance_book, assets)
	start, end = macrs.tax_year_bounds(company, int(tax_year))
	rows = []
	for asset in engine.assets:
		if not asset.disposal_date or not start <= getdate(asset.disposal_date) <= end:
			continue
		facts = engine.facts[asset.name]
		incomplete = facts["skip_note"] or (facts["bonus_note"] and not facts["bonus_election_note"])
		if incomplete:
			if notes is not None and (names is None or asset.name in names):
				notes.append(
					_("{0} is not on the form: {1} Enter its sale by hand.").format(asset.name, incomplete)
				)
			continue
		allowed = flt(sum(r["total"] for r in engine.schedule(asset)), 2)
		# The business part of the sale: the personal part is not a Form 4797 sale
		price = flt(sale_price(asset.name) * facts["business_use"], 2)
		cost = facts["basis"]
		adjusted = flt(cost - allowed, 2)
		gain = flt(price - adjusted, 2)
		real = asset.us_macrs_class in macrs.REAL_PROPERTY
		# Part III is for a gain on property held more than one year (a loss is in Part I, a sale
		# within a year in Part II)
		# The holding period starts on the purchase date (not the contract date that sets the bonus);
		# "more than one year" is a disposal after the same date of the next year
		acquired = getdate(asset.purchase_date or facts["placed_in_service"])
		if gain <= 0 or getdate(asset.disposal_date) <= add_years(acquired, 1):
			continue
		rows.append(
			{
				"asset": asset.name,
				"section": "1250" if real else "1245",
				"acquired": acquired,
				"sold": asset.disposal_date,
				"line_20": price,
				"line_21": cost,
				"line_22": allowed,
				"line_23": adjusted,
				"line_24": gain,
				"line_25b": None if real else flt(max(min(gain, allowed), 0), 2),
				"line_26g": 0.0 if real else None,
			}
		)
	return rows


def sale_price(asset: str) -> float:
	from frappe.query_builder.functions import Sum

	item = frappe.qb.DocType("Sales Invoice Item")
	rows = (
		frappe.qb.from_(item)
		.select(Sum(item.base_net_amount))
		.where(item.asset == asset)
		.where(item.docstatus == 1)
		.run()
	)
	return flt(rows[0][0]) if rows else 0.0
