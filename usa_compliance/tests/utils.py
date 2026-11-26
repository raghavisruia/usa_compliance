"""Test helpers. Tests create their own data and use fixed dates (spec section 0.7)."""

import frappe


def source(*source_ids: str):
	"""Tag a test with the sources whose rules it proves (MNT-04).

	`scripts/artifacts_for_source.sh <ID>` and `scripts/tests_for_source.sh <ID>` find the tag.
	"""

	def wrap(obj):
		obj.__sources__ = (*getattr(obj, "__sources__", ()), *source_ids)
		return obj

	return wrap


CURRENCY_OF_COUNTRY = {"United States": "USD", "India": "INR", "Canada": "CAD", "United Kingdom": "GBP"}


def make_company(name: str, country: str = "United States", abbr: str | None = None) -> str:
	if frappe.db.exists("Company", name):
		return name
	currency = CURRENCY_OF_COUNTRY[country]
	frappe.get_doc(
		{
			"doctype": "Company",
			"company_name": name,
			"abbr": abbr or "".join(w[0] for w in name.split())[:5].upper(),
			"country": country,
			"default_currency": currency,
			"chart_of_accounts": "Standard",
		}
	).insert(ignore_permissions=True)
	return name


def set_tax_year_value(
	key: str,
	value,
	*,
	tax_year: int | None = None,
	effective_from: str | None = None,
	value_type: str = "Currency",
	jurisdiction: str = "",
	confirmed: int = 1,
) -> str:
	"""Insert one test row. Call `clear_tax_year_values(key)` first to drop other rows of the key."""
	doc = frappe.get_doc(
		{
			"doctype": "US Tax Year Value",
			"key": key,
			"jurisdiction": jurisdiction,
			"tax_year": tax_year,
			"effective_from": effective_from,
			"value_type": value_type,
			"value": frappe.as_json(value),
			"confirmed": confirmed,
		}
	).insert(ignore_permissions=True)
	return doc.name


def clear_tax_year_values(*keys: str):
	for key in keys:
		frappe.db.delete("US Tax Year Value", {"key": key})


def set_area(area_field: str, on: bool):
	settings = frappe.get_single("USA Compliance Settings")
	settings.set(area_field, 1 if on else 0)
	settings.save(ignore_permissions=True)
