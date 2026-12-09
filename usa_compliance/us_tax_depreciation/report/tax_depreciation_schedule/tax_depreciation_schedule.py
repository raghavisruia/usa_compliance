# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""FA-02 to FA-06, FA-11, FA-12: the tax depreciation of each asset in a tax year."""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.scope import applies
from usa_compliance.us_tax_depreciation import macrs


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "asset", "label": _("Asset"), "fieldtype": "Link", "options": "Asset", "width": 150},
		{"fieldname": "asset_name", "label": _("Asset Name"), "fieldtype": "Data", "width": 160},
		{"fieldname": "kind", "label": _("MACRS Class"), "fieldtype": "Data", "width": 150},
		{"fieldname": "recovery_year", "label": _("Recovery Year"), "fieldtype": "Int", "width": 100},
		{"fieldname": "convention", "label": _("Convention"), "fieldtype": "Data", "width": 110},
		{"fieldname": "rate", "label": _("Rate"), "fieldtype": "Percent", "width": 80},
		{"fieldname": "section_179", "label": _("Section 179"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "bonus", "label": _("Special Allowance"), "fieldtype": "Currency", "width": 130},
		{"fieldname": "macrs", "label": _("MACRS"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "total", "label": _("Total"), "fieldtype": "Currency", "width": 120},
		{"fieldname": "limited_by_280f", "label": _("280F Limit"), "fieldtype": "Check", "width": 90},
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
	engine = macrs.Engine(filters.company, filters.finance_book)
	tax_year = int(filters.tax_year)
	# All assets of the company count in the 40 percent test and the section 179 limitation; the
	# report shows only the assets the user may read (User Permissions)
	names = macrs.readable_names(filters.company)
	rows = macrs.readable(engine.year_amounts(tax_year), filters.company, names)
	if not rows:
		return (
			columns,
			[],
			_(
				"No submitted asset with a MACRS class has tax depreciation in {0}. Set the MACRS class on the US Tax Depreciation section of each asset."
			).format(tax_year),
		)
	for row in rows:
		row["rate"] = flt(row["rate"] * 100, 3)
	year = engine.year(tax_year)
	messages = [
		_(
			"{0}% of the year's depreciable bases were placed in service in the last quarter: the {1} convention applies."
		).format(
			flt(year["last_quarter_share"] * 100, 1),
			_(macrs.MID_QUARTER if year["mid_quarter"] else macrs.HALF_YEAR).lower(),
		)
	]
	if year["allowed"] is not None and year["elected"] > year["allowed"]:
		messages.append(
			_(
				"The section 179 elected ({0}) is more than the dollar limitation of the year ({1}): each asset takes its share of the limitation, and the rest stays in its basis."
			).format(
				frappe.format(year["elected"], {"fieldtype": "Currency"}),
				frappe.format(year["allowed"], {"fieldtype": "Currency"}),
			)
		)
	elif year["limit"] is None and year["elected"]:
		messages.append(_("No section 179 limit is stored for {0}.").format(tax_year))
	messages += macrs.engine_notes(engine, tax_year, names)
	messages.append(
		_(
			"Not figured: ADS for listed property used 50% or less for business, the 280F excess after the recovery period, and the section 179 business income limitation."
		)
	)
	return columns, rows, " ".join(messages)
