"""SL-02: the business personal property list. The assets in service on January 1 of the year (put in
use on or before that day and not disposed of before it), by location and county, with the cost of
each year of acquisition. Real property is not on the list."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from usa_compliance.scope import applies

REAL_PROPERTY = ("27.5-year residential rental", "39-year nonresidential real")


def assets(company: str, on_date) -> list:
	asset = frappe.qb.DocType("Asset")
	location = frappe.qb.DocType("Location")
	return (
		frappe.qb.from_(asset)
		.left_join(location)
		.on(location.name == asset.location)
		.select(
			asset.name,
			asset.location,
			asset.purchase_date,
			asset.available_for_use_date,
			asset.net_purchase_amount,
			asset.us_macrs_class,
			location.us_state,
			location.us_county,
		)
		.where(asset.company == company)
		.where(asset.docstatus == 1)
		.where(asset.available_for_use_date <= on_date)
		.where(asset.disposal_date.isnull() | (asset.disposal_date >= on_date))
		.run(as_dict=True)
	)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company or not filters.year:
		return [], []
	if not applies(filters.company, "state_local"):
		return [], [], _("The property tax list is for a US company with the State and local area turned on.")
	frappe.has_permission("Company", "read", filters.company, throw=True)
	frappe.has_permission("Asset", "read", throw=True)
	on_date = getdate(f"{int(filters.year)}-01-01")
	rows, years = {}, set()
	for a in assets(filters.company, on_date):
		if a.us_macrs_class in REAL_PROPERTY:
			continue
		year = getdate(a.purchase_date or a.available_for_use_date).year
		years.add(year)
		key = (a.location or "", a.us_county or "", a.us_state or "")
		row = rows.setdefault(
			key, {"location": a.location, "county": a.us_county, "state": a.us_state, "total": 0.0}
		)
		row[f"y{year}"] = flt(row.get(f"y{year}", 0) + flt(a.net_purchase_amount), 2)
		row["total"] = flt(row["total"] + flt(a.net_purchase_amount), 2)
	columns = [
		{
			"fieldname": "location",
			"label": _("Location"),
			"fieldtype": "Link",
			"options": "Location",
			"width": 160,
		},
		{"fieldname": "county", "label": _("County"), "fieldtype": "Data", "width": 130},
		{"fieldname": "state", "label": _("State"), "fieldtype": "Data", "width": 70},
	]
	columns += [
		{"fieldname": f"y{y}", "label": str(y), "fieldtype": "Currency", "width": 120} for y in sorted(years)
	]
	columns.append({"fieldname": "total", "label": _("Total Cost"), "fieldtype": "Currency", "width": 130})
	data = sorted(rows.values(), key=lambda r: (r["state"] or "", r["county"] or "", r["location"] or ""))
	if not data:
		return (
			columns,
			[],
			_(
				"No asset of the company is in service on {0}. The list comes from the submitted assets of the company, by Location; real property is left out."
			).format(frappe.format(on_date, "Date")),
		)
	message = None
	if any(not r["county"] for r in data):
		message = _("Set the US County and US State of each Location: the list is filed with the county.")
	return columns, data, message
