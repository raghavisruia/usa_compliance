"""The 1099 workbench (INF-07): the forms of one company and year by status, the phase of the
year, and the actions lock, export and furnish."""

import frappe
from frappe import _
from frappe.utils import cint

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_information_returns import engine, filing

TABS = (engine.STATUS_EXCEPTION, engine.STATUS_READY, engine.STATUS_BELOW, engine.STATUS_EXCLUDED)


@frappe.whitelist(methods=["GET"])
def get_workbench(company: str, tax_year: int) -> dict:
	frappe.only_for(("System Manager", "Tax Manager", "Accounts Manager"))
	frappe.has_permission("Company", "read", company, throw=True)
	tax_year = cint(tax_year)
	if not applies(company, "payee_tax"):
		return {"applies": False}
	year = filing.filing_year(company, tax_year)
	rows = engine.results(company, tax_year)
	# The forms that a lock would refresh or withdraw (the books changed after the lock, a form
	# rejected and then fixed): the Lock button stays for them, so the export can go on
	pending = 0
	if year and year.status != "Preparing":
		refresh, remove, _exceptions = filing.changes(year, rows)
		pending = sum(1 for _row, record in refresh if record) + len(remove)
	locked = {}
	if year:
		for r in frappe.get_all(
			filing.RECORD, {"filing_year": year.name}, ["name", "party", "form", "status", "original"]
		):
			if not r.original:
				locked[(r.party, r.form)] = r
	for row in rows:
		record = locked.get((row["party"], row["form"]))
		row["record"] = record.name if record else None
		row["record_status"] = record.status if record else None
	return {
		"applies": True,
		"phase": year.status if year else "Preparing",
		"counts": {tab: sum(1 for r in rows if r["status"] == tab) for tab in TABS},
		"rows": rows,
		# SRC: SRC-IRS-05 p1099.pdf page 1 (data/pub_1099.json)
		"tcc_business_days": load_data("pub_1099")["tables"]["tcc"][0]["business_days"],
		"can_file": bool(set(frappe.get_roles()) & {"Tax Manager", "System Manager"}),
		"has_1042s": any(r.get("w8") for r in rows),
		"pending": pending,
	}
