"""Federal year-end due dates on the Home page (hook usa_compliance_home_due_dates, WS-08).

Each date comes from a rule of a cited source, in the data file of that source:
- data/federal_due_dates.json (scripts/extract/SRC-IRS-96.py): Forms 1099-NEC and 1099-MISC
  (SRC-IRS-03), Form 945 and the income tax return of each tax classification (SRC-IRS-96).
- data/pub_1099.json: Form 1099-INT (SRC-IRS-05). data/form_1096.json: Form 1096 (SRC-IRS-06).
  data/form_1042s.json: Form 1042-S (SRC-IRS-08).
A date on a Saturday, Sunday or legal holiday moves to the next business day: the holidays are those
of the company's default holiday list, and only weekends when it has none.
"""

import re

import frappe
from frappe import _
from frappe.utils import add_days, add_months, comma_and, get_first_day, get_last_day, getdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_locale import tax_return_of
from usa_compliance.us_tax_depreciation.macrs import tax_year_of

YEAR_END_ROUTE = "/app/1099-year-end"
TAX_RETURN_ROUTE = "/app/tax-return-prep"


def home_due_dates(company, on_date) -> list[dict]:
	"""The next date of each federal year-end return of the company, on or after the date."""
	on_date = getdate(on_date)
	payee_tax, income_tax = applies(company, "payee_tax"), applies(company, "income_tax")
	if not (payee_tax or income_tax):
		return []
	holidays = holidays_of(company)
	rows = []
	if payee_tax:
		rows += information_return_dates(on_date, holidays)
	if income_tax:
		rows += income_tax_dates(company, on_date, holidays)
	return sorted(rows, key=lambda row: (row["date"], row["label"]))


def information_return_rules() -> list[dict]:
	# SRC: SRC-IRS-03 SRC-IRS-96 SRC-IRS-05 SRC-IRS-06 SRC-IRS-08 due dates of the information returns
	return (
		load_data("federal_due_dates")["rows"]
		+ load_data("pub_1099")["tables"]["due_dates"]
		+ load_data("form_1042s")["tables"]["due_dates"]
		+ load_data("form_1096")["tables"]["due_dates"]
	)


def income_tax_rules() -> dict:
	# SRC: SRC-IRS-96 page 5 Fiscal-Year Taxpayers
	return load_data("federal_due_dates")["tables"]


def supported_1099_forms() -> list[str]:
	"""The 1099 forms of the app (data/1099_forms.json), in their order."""
	forms = []
	for row in load_data("1099_forms")["rows"]:
		if row["form"] not in forms:
			forms.append(row["form"])
	return forms


def information_return_dates(on_date, holidays) -> list[dict]:
	supported = supported_1099_forms()
	rules = [rule for rule in information_return_rules() if is_supported(rule, supported)]
	per_payee = {rule["form"] for rule in rules if "recipient" in rule["to"]}
	# One row for each form and date (Form 1099-NEC: to the IRS and to payees on one day) ...
	by_form = {}
	for rule in rules:
		tax_year, day = next_date(on_date, holidays, lambda year, rule=rule: calendar_due(rule, year))
		key = (rule["form"], rule["filing"], tuple(rule.get("with_forms", ())), tax_year, day)
		row = by_form.setdefault(key, {**rule, "to": [], "tax_year": tax_year, "date": day})
		row["to"] += [to for to in rule["to"] if to not in row["to"]]
	# ... then one row for the forms that go the same way on the same day.
	grouped = {}
	for row in by_form.values():
		key = (
			tuple(sorted(row["to"])),
			row["filing"],
			tuple(row.get("with_forms", ())),
			row["tax_year"],
			row["date"],
		)
		grouped.setdefault(key, {**row, "forms": []})["forms"].append(row["form"])
	return [
		{
			"date": row["date"],
			"label": _("{0}, tax year {1}").format(
				information_label(row, per_payee, supported), row["tax_year"]
			),
			"route": YEAR_END_ROUTE,
		}
		for row in grouped.values()
	]


def is_supported(rule, supported) -> bool:
	if rule["form"].startswith("Form 1099-"):
		return rule["form"].removeprefix("Form ") in supported
	return not rule.get("with_forms") or bool(forms_of_1096(rule, supported))


def forms_of_1096(rule, supported) -> list[str]:
	"""The 1099 forms of the app that a Form 1096 row sends: those it names, and for "1099" the
	forms that no other Form 1096 row names."""
	named = {form for row in load_data("form_1096")["tables"]["due_dates"] for form in row["with_forms"]}
	return [
		form
		for form in supported
		if form in rule["with_forms"] or ("1099" in rule["with_forms"] and form not in named)
	]


def information_label(row, per_payee, supported) -> str:
	if set(row["forms"]) <= per_payee:
		form = _("Forms {0}").format(
			comma_and([f.removeprefix("Form ") for f in row["forms"]], add_quotes=False)
		)
	else:
		form = comma_and(row["forms"], add_quotes=False)
	if row.get("with_forms"):
		forms = forms_of_1096(row, supported)
		return _("{0} with paper Forms {1}").format(form, comma_and(forms, add_quotes=False))
	if set(row["to"]) == {"irs", "recipient"}:
		return _("{0} to the IRS and to payees").format(form)
	if row["to"] == ["recipient"]:
		return _("{0} to payees").format(form)
	if row["filing"] == "paper":
		return _("Paper {0} to the IRS").format(form)
	if row["filing"] == "electronic":
		return _("{0} filed electronically with the IRS").format(form)
	return form


def calendar_due(rule, tax_year: int):
	"""The date of a rule for a tax year that is the calendar year."""
	if "month" in rule:
		return getdate(f"{tax_year + 1}-{int(rule['month']):02d}-{int(rule['day']):02d}")
	return due_after(getdate(f"{tax_year}-12-31"), rule)


def due_after(year_end, rule):
	"""The day of a month after the end of the tax year: "15th day of the 4th month after the end"."""
	month = add_months(get_first_day(year_end), int(rule["months_after_year_end"]))
	if rule["day"] == "last":
		return get_last_day(month)
	return add_days(month, int(rule["day"]) - 1)


def next_date(on_date, holidays, due_of) -> tuple:
	"""(tax year, date) of the first tax year whose date, moved to a business day, is on or after
	the date: the tax year before the date's year, else the date's year."""
	for tax_year in (on_date.year - 1, on_date.year):
		day = next_business_day(due_of(tax_year), holidays)
		if day >= on_date:
			return tax_year, day
	return tax_year, day


def income_tax_dates(company, on_date, holidays) -> list[dict]:
	return_form = tax_return_of(frappe.get_cached_value("Company", company, "us_tax_classification"))
	tables = income_tax_rules()
	rule = next((r for r in tables["income_tax"] if r["return_form"] == return_form), None)
	if not rule:
		return []
	tax_year, last, day = next_return(company, on_date, holidays, rule, tables)
	return [
		{
			"date": day,
			"label": _("{0}, {1}").format(return_label(rule), tax_year_label(tax_year, last)),
			"route": TAX_RETURN_ROUTE,
		}
	]


def next_return(company, on_date, holidays, rule, tables) -> tuple:
	"""(tax year, its last day, date) of the return of the tax year before the date's tax year when
	it is not past, else of the date's tax year."""
	_year, start, _end = tax_year_of(company, on_date)
	years = (tax_year_of(company, add_days(start, -1)), tax_year_of(company, on_date))
	for tax_year, first, last in years:
		day = next_business_day(due_after(last, rule_of_year(rule, tables, first, last)), holidays)
		if day >= on_date:
			return tax_year, last, day
	return tax_year, last, day


def rule_of_year(rule, tables, first, last) -> dict:
	"""A corporation's tax year that began before the date of the source and ends June 30 has the
	rule of that sentence (the 3rd month)."""
	for short in tables["june_30_short_year"]:
		if (
			short["return_form"] == rule["return_form"]
			and (last.month, last.day) == (short["year_end_month"], short["year_end_day"])
			and first < getdate(short["began_before"])
		):
			return short
	return rule


def return_label(rule) -> str:
	if rule["form"] == rule["return_form"]:
		return rule["form"]
	# Schedule C (Form 1040): the owner files Form 1040 with Schedule C
	return _("{0} with {1}").format(rule["form"], re.sub(r"\s*\(.*\)$", "", rule["return_form"]))


def tax_year_label(tax_year: int, last) -> str:
	if (last.month, last.day) == (12, 31):
		return _("tax year {0}").format(tax_year)
	return _("tax year ending {0}").format(frappe.format(last, {"fieldtype": "Date"}))


def holidays_of(company) -> set:
	holiday_list = frappe.get_cached_value("Company", company, "default_holiday_list")
	if not holiday_list:
		return set()
	return {
		getdate(d) for d in frappe.get_all("Holiday", filters={"parent": holiday_list}, pluck="holiday_date")
	}


def next_business_day(day, holidays: set):
	"""The date, or the next day that is not a Saturday, Sunday or holiday of the company."""
	day = getdate(day)
	while day.weekday() >= 5 or day in holidays:
		day = add_days(day, 1)
	return day
