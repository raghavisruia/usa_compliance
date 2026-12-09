# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""FA-07: the lines of Form 4562 that the tax depreciation of the year fills (data/form_4562.json)."""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_tax_depreciation import macrs


def execute(filters=None):
	filters = frappe._dict(filters or {})
	columns = [
		{"fieldname": "part", "label": _("Part"), "fieldtype": "Data", "width": 90},
		{"fieldname": "line", "label": _("Line"), "fieldtype": "Data", "width": 70},
		{"fieldname": "caption", "label": _("Caption"), "fieldtype": "Data", "width": 460},
		{"fieldname": "amount", "label": _("Amount"), "fieldtype": "Currency", "width": 150},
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
	amounts = line_amounts(
		filters.company,
		int(filters.tax_year),
		filters.finance_book,
		names=macrs.readable_names(filters.company),
	)
	form = load_data("form_4562")["tables"]
	rows = [
		{"part": r["part"], "line": r["line"], "caption": r["caption"], "amount": amounts.get(r["line"])}
		for r in form["lines"]
	]
	message = _(
		"The captions are those of the {0} form (line 17: the assets placed in service before the tax year). Line 12 does not apply the business income limitation (line 11). Not figured: ADS for listed property used 50% or less for business, and the 280F excess after the recovery period."
	).format(form["form"][0]["revision"])
	return columns, rows, " ".join([message, *amounts["notes"]])


def line_amounts(
	company: str,
	tax_year: int,
	finance_book: str | None = None,
	assets: list | None = None,
	names: set | None = None,
) -> dict:
	"""The amounts of the lines. A passenger vehicle is listed property: its special allowance and
	depreciation are in Part V (lines 25, 26, 28; line 21), its section 179 in line 29 (line 7), and it
	is not in Parts II and III."""
	engine = macrs.Engine(company, finance_book, assets)
	year = engine.year(int(tax_year))
	amounts = {
		"1": year["limit"],
		"2": year["cost"],
		"3": year["phase_out"],
		"4": flt(max(year["cost"] - year["phase_out"], 0), 2) if year["phase_out"] is not None else None,
		"5": year["allowed"],
	}
	by_class = {
		r["line"]: r["macrs_class"] for r in load_data("form_4562")["tables"]["lines"] if r["macrs_class"]
	}
	# Section C (lines 20a to 20e): ADS property of the year by its ADS recovery period
	ads_lines = {kind[4:]: line for line, kind in by_class.items() if kind.startswith("ads:")}
	this_year = dict.fromkeys(by_class, 0.0)
	special = earlier = listed_special = listed_depreciation = 0.0
	year_rows = engine.year_amounts(int(tax_year))
	for row in year_rows:
		if row["passenger_vehicle"]:
			listed_special += row["bonus"]
			listed_depreciation += row["macrs"]
			continue
		if row["recovery_year"] == 1:
			special += row["bonus"]
			if row["system"] == macrs.ADS:
				period = f"{flt(row['ads_period']):g}"
				line = ads_lines.get(period, ads_lines.get("other"))
			else:
				line = next((line for line, kind in by_class.items() if kind == row["kind"]), None)
			if line:
				this_year[line] += row["macrs"]
		else:
			earlier += row["macrs"]
	# Lines 29 and 7: the elected cost of the listed property of the year, not more than its 280F
	# limit of year 1 (instructions for line 26, column (i)); line 6: that of the other property;
	# line 8: lines 6 and 7
	elected = {True: 0.0, False: 0.0}
	for f in engine.facts.values():
		if (
			f["kind"] in macrs.PERSONAL_PROPERTY
			and year["start"] <= f["placed_in_service"] <= year["end"]
			and macrs.counts_election(f, year["end"])
		):
			elected[f["passenger_vehicle"]] += f["elected_179"]
	amounts["29"] = amounts["7"] = flt(elected[True], 2)
	amounts["8"] = flt(elected[True] + elected[False], 2)
	amounts["9"] = flt(min(amounts["5"], amounts["8"]), 2) if amounts["5"] is not None else amounts["8"]
	# Line 12: the section 179 that the assets take (each its share of line 9; a vehicle after the
	# 280F limit), so that the form agrees with the schedule
	amounts["12"] = flt(sum(row["section_179"] for row in year_rows if row["recovery_year"] == 1), 2)
	amounts["14"] = flt(special, 2)
	amounts["17"] = flt(earlier, 2)
	amounts.update({line: flt(value, 2) for line, value in this_year.items()})
	amounts["25"] = flt(listed_special, 2)
	amounts["26"] = flt(listed_depreciation, 2)
	amounts["28"] = flt(listed_special + listed_depreciation, 2)
	amounts["21"] = amounts["28"]
	amounts["notes"] = macrs.engine_notes(engine, int(tax_year), names)
	amounts["22"] = flt(
		flt(amounts["12"]) + amounts["14"] + amounts["17"] + sum(this_year.values()) + amounts["21"], 2
	)
	return amounts
