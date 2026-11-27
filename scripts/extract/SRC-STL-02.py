"""State unclaimed property rules -> data/unclaimed_property_rules.json (SL-01).

Source SRC-STL-02: the state-by-state reporting information of NAUPA (the association of the state
unclaimed property administrators), one stored page for each state. Each page lists the dormancy
period of each property type in years, the report and payment due dates, whether a negative report is
required, the aggregate amount and whether the state takes the NAUPA 2 format. The page says that each
state agency verifies the data: a state whose page gives no period for a type keeps no row for it.

The app uses three property types of the page: Vendor-Vendor Payments (outstanding vendor checks),
Wages (payroll checks) and Credit Memos (customer credit balances), and the due date of "All Others".
The state is the file name of the page; its postal code comes from USPS Publication 28 (the
stored source of SRC-STL-04).
"""

import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, source_path, write

SOURCE = "SRC-STL-02"
TYPES = {"Vendor-Vendor Payments": "vendor", "Wages": "wages", "Credit Memos": "credit"}
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def state_codes() -> dict:
	"""{name: code} of USPS Publication 28 (the stored source of SRC-STL-04)."""
	import importlib.util

	spec = importlib.util.spec_from_file_location(
		"stl04", os.path.join(os.path.dirname(os.path.abspath(__file__)), "SRC-STL-04.py")
	)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return {name.lower(): code for name, code in module.state_names()}


def page_rule(name: str, text: str, codes: dict) -> dict | None:
	# The page names that differ from the Publication 28 names
	state_name = {"us-virgin-islands": "virgin islands"}.get(name, name.replace("-", " "))
	code = codes.get(state_name)
	if not code:
		raise SystemExit(f"{SOURCE}: {name} is not a name of data/usps_state_codes.json")
	require(
		text,
		"Dormancy Periods The following dormancy periods are listed in years, unless otherwise noted.",
		SOURCE,
	)
	body = text[text.index("Dormancy Periods") : text.index("Reporting and Payment Due Dates")]
	dormancy = {}
	for label, key in TYPES.items():
		m = re.search(re.escape(label) + r": (\d+(?:\.\d+)?)\b(?! ?(?:day|month))", body)
		if m:
			dormancy[key] = float(m.group(1))
	due = re.search(r"Report Due—All Others: (" + MONTHS + r") (\d{1,2})\b", text)
	aggregate = re.search(r"Aggregate Amount: \$?(\d+(?:\.\d+)?)", text)
	negative = re.search(r"Negative Report Required: (Yes|No)", text)
	naupa2 = re.search(r"NAUPA 2 Format: (Yes|No)", text)
	if not dormancy or not due:
		return None
	return {
		"state": code,
		"dormancy_years": dormancy,
		"report_due": {"month": MONTHS.split("|").index(due.group(1)) + 1, "day": int(due.group(2))},
		"aggregate_amount": float(aggregate.group(1)) if aggregate else None,
		"negative_report_required": (negative.group(1) == "Yes") if negative else None,
		"naupa_ii": (naupa2.group(1) == "Yes") if naupa2 else None,
		"source": f"{SOURCE} {name}.html: Dormancy Periods; Reporting and Payment Due Dates",
	}


def main():
	codes = state_codes()
	folder = os.path.dirname(source_path(SOURCE, "colorado.html"))
	rows, skipped = [], []
	for path in sorted(glob.glob(os.path.join(folder, "*.html"))):
		name = os.path.basename(path)[: -len(".html")]
		rule = page_rule(name, html_text(read_text(SOURCE, f"{name}.html")), codes)
		if rule:
			rows.append(rule)
		else:
			skipped.append(name)
	colorado = next((r for r in rows if r["state"] == "CO"), None)
	if not colorado or colorado["dormancy_years"].get("vendor") is None:
		raise SystemExit(f"{SOURCE}: the Colorado page gives no vendor payment period")
	if len(rows) < 40:
		raise SystemExit(f"{SOURCE}: {len(rows)} states read, 40 or more expected (skipped: {skipped})")
	write(os.path.join("data", "unclaimed_property_rules.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
