"""Rules of a US Tax Year Value, with no Frappe import (the controller and the source check use them).

Each function returns a problem code, or None. The controller turns a code into a message.
A Percent is a percentage from 0 to 100: 24 means 24% (DEC-011).
"""

import math
from datetime import date

NUMBER_TYPES = ("Currency", "Percent", "Integer")


def value_problem_code(value_type: str, value) -> str | None:
	is_number = isinstance(value, int | float) and not isinstance(value, bool)
	if value_type in NUMBER_TYPES and not (is_number and math.isfinite(value)):
		return "not_a_number"
	if value_type == "Integer" and not float(value).is_integer():
		return "not_whole"
	if value_type == "Percent" and not 0 <= value <= 100:
		return "percent_range"
	if value_type == "Currency" and value < 0:
		return "negative_currency"
	if value_type == "Text" and not isinstance(value, str):
		return "not_text"
	if value_type == "Object" and not isinstance(value, dict | list):
		return "not_object"
	if value_type not in (*NUMBER_TYPES, "Text", "Object"):
		return "unknown_type"
	return None


def period_problem_code(tax_year, effective_from) -> str | None:
	"""A row has a tax year or an effective date, one of the two."""
	if bool(tax_year) == bool(effective_from):
		return "one_period"
	return None


def period_format_code(tax_year, effective_from) -> str | None:
	"""A shipped row writes the tax year as an integer and the date as YYYY-MM-DD."""
	if tax_year and (not isinstance(tax_year, int) or isinstance(tax_year, bool)):
		return "tax_year_not_integer"
	if effective_from:
		try:
			if date.fromisoformat(str(effective_from)).isoformat() != str(effective_from):
				return "date_not_iso"
		except ValueError:
			return "date_not_iso"
	return None


def row_identity(row) -> tuple:
	"""(key, jurisdiction, tax year, effective date) in one form for a data row and a stored row."""
	tax_year = int(row.get("tax_year") or 0)
	effective = row.get("effective_from") or ""
	effective = effective.isoformat() if hasattr(effective, "isoformat") else str(effective)
	return (row.get("key"), row.get("jurisdiction") or "", tax_year, effective)
