"""The boxes of Forms 1099-NEC, 1099-MISC and 1099-INT (data/1099_forms.json) and their thresholds."""

import frappe
from frappe import _

from usa_compliance import sources

FORMS = ("1099-NEC", "1099-MISC", "1099-INT")
NOT_REPORTABLE = "Not reportable"
# Boxes that the engine fills from other data, not from a bill line.
COMPUTED = ("Federal income tax withheld", "State tax withheld", "State income")


def form_boxes(form: str | None = None) -> list[dict]:
	# SRC: SRC-IRS-01 SRC-IRS-02 SRC-IRS-04 page 2 Copy A (data/1099_forms.json)
	rows = sources.load_data("1099_forms")["rows"]
	return [r for r in rows if form in (None, r["form"])]


def sourced_threshold_boxes() -> set[tuple[str, str]]:
	"""(form, box) of each box that has a threshold row in data/tax_year_values.json."""
	keys = {r["key"] for r in sources.load_data("tax_year_values")["rows"]}
	return {tuple(k.split(":")[1:3]) for k in keys if k.startswith("1099_threshold:")}


def box_options() -> list[str]:
	"""The boxes a bill line or an account can name: the amount boxes that a payment fills and that
	have a sourced threshold (DEC-053). A box with no threshold source cannot be chosen."""
	sourced = sourced_threshold_boxes()
	options = [
		f"{r['form']} {r['box']} {r['label']}"
		for r in form_boxes()
		if r["kind"] == "amount" and r["label"] not in COMPUTED and (r["form"], r["box"]) in sourced
	]
	return [*options, NOT_REPORTABLE]


def parse_box(option: str | None) -> tuple[str, str] | None:
	"""("1099-NEC", "1a") from "1099-NEC 1a Nonemployee compensation"; None when not reportable."""
	if not option or option == NOT_REPORTABLE:
		return None
	form, box = option.split(" ")[:2]
	return form, box


def withheld_box(form: str) -> str:
	return next(r["box"] for r in form_boxes(form) if r["label"] == "Federal income tax withheld")


def form_box_of_year(form: str, box: str, tax_year: int) -> str:
	"""The box number on the form of the tax year. Before tax year 2026 the 1099-NEC had one box 1
	for nonemployee compensation (TY2025 IRIS template: "Box 1 - Nonemployee Compensation")."""
	# SRC: SRC-IRS-90 1099-NEC Template Formatting Guidelines TY2025.pdf column AL
	if form == "1099-NEC" and box in ("1a", "1") and tax_year < 2026:
		return "1"
	if form == "1099-NEC" and box == "1" and tax_year >= 2026:
		return "1a"
	return box


def threshold(form: str, box: str, tax_year: int) -> float | None:
	"""The filing threshold of a box for the tax year (US Tax Year Value), or None when the box has
	no threshold of its own."""
	from usa_compliance.tax_year import TaxYearValueMissing, get_value

	try:
		return float(get_value(f"1099_threshold:{form}:{box}", f"{tax_year}-12-31").value)
	except TaxYearValueMissing:
		return None
