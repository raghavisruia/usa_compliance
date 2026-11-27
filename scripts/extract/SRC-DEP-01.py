"""MACRS percentage tables -> data/macrs_tables.json (FA-02, FA-03).

Source SRC-DEP-01: Publication 946 (2025), Appendix A:
- Table A-1: 3-, 5-, 7-, 10-, 15- and 20-year property, half-year convention (GDS 200% or 150%
  declining balance with the switch to straight line).
- Tables A-2 to A-5: the same property, mid-quarter convention, placed in service in the first to
  the fourth quarter.
- Tables A-6 and A-7a: residential rental property (27.5 years) and nonresidential real property
  (39 years), mid-month convention, straight line: the 12 first-year rates (by the month placed in
  service) and the annual rate of the later years; the last year takes the rest.

The text of each table page lists each column of rates in order; a column of an n-year class has
n + 1 rates (the half or quarter year at each end). The extractor checks that each column adds to
100% and stops when a table title is no longer on its page.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-DEP-01", "p946.pdf"
CLASSES = (3, 5, 7, 10, 15, 20)
# (table, PDF page, convention, quarter, title on the page)
TABLES = [
	(
		"A-1",
		71,
		"Half-year",
		None,
		"Table A-1. 3-, 5-, 7-, 10-, 15-, and 20-Year Property Half-Year Convention",
	),
	(
		"A-2",
		71,
		"Mid-quarter",
		1,
		"Table A-2. 3-, 5-, 7-, 10-, 15-, and 20-Year Property Mid-Quarter Convention Placed in Service in First Quarter",
	),
	(
		"A-3",
		72,
		"Mid-quarter",
		2,
		"Table A-3. 3-, 5-, 7-, 10-, 15-, and 20-Year Property Mid-Quarter Convention Placed in Service in Second Quarter",
	),
	(
		"A-4",
		72,
		"Mid-quarter",
		3,
		"Table A-4. 3-, 5-, 7-, 10-, 15-, and 20-Year Property Mid-Quarter Convention Placed in Service in Third Quarter",
	),
	(
		"A-5",
		73,
		"Mid-quarter",
		4,
		"Table A-5. 3-, 5-, 7-, 10-, 15-, and 20-Year Property Mid-Quarter Convention Placed in Service in Fourth Quarter",
	),
]
REAL = [
	# (table, PDF page, years, title)
	("A-6", 73, 27.5, "Table A-6. Residential Rental Property Mid-Month Convention Straight Line—27.5 Years"),
	("A-7a", 74, 39, "Table A-7a. Nonresidential Real Property Mid-Month Convention Straight Line—39 Years"),
]
COLUMNS = "3-year 5-year 7-year 10-year 15-year 20-year"


def table_rates(text: str, title: str, table: str) -> dict:
	"""{class: [rates in percent]} of one table on a page."""
	start = text.index(title)
	following = [m.start() for m in re.finditer(r"Table A-\d+a?\. ", text) if m.start() > start]
	body = text[start : following[0] if following else len(text)]
	body = body[body.index(COLUMNS) + len(COLUMNS) :]
	numbers = [float(n.rstrip("%")) for n in re.findall(r"\d+\.\d+%?", body)]
	needed = sum(n + 1 for n in CLASSES)
	if len(numbers) < needed:
		raise SystemExit(f"{SOURCE}: Table {table} has {len(numbers)} rates, {needed} expected")
	rates, at = {}, 0
	for n in CLASSES:
		rates[n] = numbers[at : at + n + 1]
		at += n + 1
		total = sum(rates[n])
		if abs(total - 100) > 0.02:
			raise SystemExit(f"{SOURCE}: Table {table}, {n}-year column adds to {total}, not 100")
	return rates


ADS_PAGE = 75
ADS_TITLE = "Table A-8. Straight Line Method Half-Year Convention"


def percent_values(body: str) -> list[float]:
	return [float(v) for v in re.findall(r"(\d+\.\d+)%", body)]


def residential_rental() -> dict:
	"""Table A-6: the rates of each month of placing in service, by year (years 2 to 9 are one row
	of the table). The text lists the first-year rates (with a percent sign), then one column for
	each month: years 2 to 9, 10 to 28, and 29 for the months 7 to 12."""
	table, page, years, title = REAL[0]
	text = pdf_page(SOURCE, NAME, page)
	require(text, title, SOURCE)
	body = text[text.index(title) + len(title) : text.index("Publication 946", text.index(title))]
	first = sorted(percent_values(body), reverse=True)
	after = list(re.finditer(r"\d+\.\d+%", body))[-1].end()
	rest = [float(v) for v in re.findall(r"\d+\.\d+", body[after:])]
	by_month, at = {}, 0
	for month in range(1, 13):
		count = 20 if month <= 6 else 21
		column = rest[at : at + count]
		at += count
		rates = [first[month - 1]] + [column[0]] * 8 + column[1:]
		if abs(sum(rates) - 100) > 0.01:
			raise SystemExit(f"{SOURCE}: Table {table}, month {month} adds to {sum(rates)}, not 100")
		by_month[str(month)] = rates
	if at != len(rest):
		raise SystemExit(f"{SOURCE}: Table {table} has {len(rest)} rates after the first year, {at} expected")
	return {
		"table": table,
		"system": "GDS",
		"method": "SL",
		"recovery_period": years,
		"convention": "Mid-month",
		"rates_by_month": by_month,
		"source": f"{SOURCE} {NAME} page {page}: {title}",
	}


def nonresidential_real() -> dict:
	"""Table A-7a: the first-year rate of each month, the same rate for years 2 to 39, and the rest
	in year 40 (each year-40 rate must be in the table)."""
	table, page, years, title = REAL[1]
	text = pdf_page(SOURCE, NAME, page)
	require(text, title, SOURCE)
	body = text[text.index(title) + len(title) :]
	first = sorted(percent_values(body)[:12], reverse=True)
	annual = round(100 / years, 3)
	if f"{annual:.3f}" not in body:
		raise SystemExit(f"{SOURCE}: Table {table} has no annual rate {annual:.3f}")
	by_month = {}
	for month in range(1, 13):
		last = round(100 - first[month - 1] - annual * 38, 3)
		if f"{last:.3f}" not in body:
			raise SystemExit(f"{SOURCE}: Table {table} has no year-40 rate {last:.3f} for month {month}")
		by_month[str(month)] = [first[month - 1]] + [annual] * 38 + [last]
	return {
		"table": table,
		"system": "GDS",
		"method": "SL",
		"recovery_period": years,
		"convention": "Mid-month",
		"rates_by_month": by_month,
		"source": f"{SOURCE} {NAME} page {page}: {title}",
	}


def main():
	tables = []
	for table, page, convention, quarter, title in TABLES:
		text = pdf_page(SOURCE, NAME, page)
		require(text, title, SOURCE)
		for n, rates in table_rates(text, title, table).items():
			tables.append(
				{
					"table": table,
					"system": "GDS",
					"method": "200DB" if n <= 10 else "150DB",
					"recovery_period": n,
					"convention": convention,
					"quarter": quarter,
					"rates": rates,
					"source": f"{SOURCE} {NAME} page {page}: {title}",
				}
			)
	real = [residential_rental(), nonresidential_real()]
	# ADS (FA-02): straight line over the ADS recovery period with the half-year, mid-quarter or
	# mid-month convention, as Tables A-8 to A-13 list it; the app figures the straight line rates
	page = pdf_page(SOURCE, NAME, ADS_PAGE)
	require(page, ADS_TITLE, SOURCE)
	body = page[page.index("Recovery periods in years") :]
	checked = []
	for period, first, second in re.findall(r"(\d+(?:\.\d+)?) (\d+\.\d+)% (\d+\.\d+)", body):
		years = float(period)
		# Half-year straight line: half a year's rate in year 1, a full year's rate in year 2 (the
		# text runs the cells together, so a pair that does not read as a row is skipped)
		if abs(float(first) - 50 / years) <= 0.01 and abs(float(second) - 100 / years) <= 0.01:
			checked.append(years)
	if len(checked) < 10:
		raise SystemExit(f"{SOURCE}: Table A-8 gives {len(checked)} recovery periods, 10 or more expected")
	ads = {
		"method": "SL",
		"checked_periods": checked,
		"source": f"{SOURCE} {NAME} page {ADS_PAGE}: {ADS_TITLE}",
	}
	write(
		os.path.join("data", "macrs_tables.json"),
		{**header(SOURCE), "tables": {"percentage_tables": tables, "real_property": real, "ads": [ads]}},
	)


if __name__ == "__main__":
	main()
