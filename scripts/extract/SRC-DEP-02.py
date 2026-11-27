"""Form 4562 lines -> data/form_4562.json (FA-07).

Source SRC-DEP-02: Form 4562 (2025), page 1: Part I (section 179), Part II (special depreciation
allowance), Part III (MACRS: line 17 for earlier years, lines 19a to 19j for property of the year by
class), Part IV (lines 21 and 22) and Part V (listed property: lines 25, 26, 28, 29). Listed property
(a passenger vehicle) is in Part V, not in Parts II and III. Each row is a line the report fills, with the caption as the
form prints it. The extractor stops when a caption is no longer on the page.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-DEP-02", "f4562.pdf"
TITLE = "Form 4562 2025Depreciation and Amortization (Including Information on Listed Property)"
# (line, part, caption, the MACRS class of a line 19 row)
LINES = [
	("1", "Part I", "Maximum amount", None),
	("2", "Part I", "Total cost of section 179 property placed in service", None),
	("3", "Part I", "Threshold cost of section 179 property before reduction in limitation", None),
	("4", "Part I", "Reduction in limitation", None),
	("5", "Part I", "Dollar limitation for tax year", None),
	("7", "Part I", "Listed property. Enter the amount from line 29", None),
	("8", "Part I", "Total elected cost of section 179 property", None),
	("9", "Part I", "Tentative deduction", None),
	("12", "Part I", "Section 179 expense deduction", None),
	(
		"14",
		"Part II",
		"Special depreciation allowance for qualified property (other than listed property) placed in service during the tax year",
		None,
	),
	(
		"17",
		"Part III",
		"MACRS deductions for assets placed in service in tax years beginning before 2025",
		None,
	),
	("19a", "Part III", "3-year property", "3-year"),
	("19b", "Part III", "5-year property", "5-year"),
	("19c", "Part III", "7-year property", "7-year"),
	("19d", "Part III", "10-year property", "10-year"),
	("19e", "Part III", "15-year property", "15-year"),
	("19f", "Part III", "20-year property", "20-year"),
	("19i", "Part III", "Residential rental", "27.5-year residential rental"),
	("19j", "Part III", "Nonresidential real", "39-year nonresidential real"),
	# Section C: ADS property of the year by its ADS recovery period ("ads:<years>", class life is
	# any other period)
	("20a", "Part III", "20a Class life", "ads:other"),
	("20b", "Part III", "b 12-year", "ads:12"),
	("20c", "Part III", "c 30-year", "ads:30"),
	("20d", "Part III", "d 40-year", "ads:40"),
	("20e", "Part III", "e 50-year", "ads:50"),
]


def main():
	text = pdf_page(SOURCE, NAME, 1)
	require(text, TITLE, SOURCE)
	rows = [
		{
			"line": line,
			"part": part,
			"caption": require(text, caption, SOURCE),
			"macrs_class": kind,
			"source": f"{SOURCE} {NAME} page 1 line {line}: {caption}",
		}
		for line, part, caption, kind in LINES
	]
	page2 = pdf_page(SOURCE, NAME, 2)
	summary = (
		"Total. Add amounts from line 12, lines 14 through 17, lines 19 and 20 in column (g), and line 21"
	)
	require(page2, summary, SOURCE)
	for line, part, caption in (
		("21", "Part IV", "Listed property. Enter amount from line 28"),
		("22", "Part IV", summary),
		(
			"25",
			"Part V",
			"Special depreciation allowance for qualified listed property placed in service during the tax year and used more than 50% in a qualified business use",
		),
		("26", "Part V", "Property used more than 50% in a qualified business use"),
		("28", "Part V", "Add amounts in column (h), lines 25 through 27. Enter here and on line 21"),
		("29", "Part V", "Add amounts in column (i), line 26. Enter here and on line 7"),
	):
		rows.append(
			{
				"line": line,
				"part": part,
				"caption": require(page2, caption, SOURCE),
				"macrs_class": None,
				"source": f"{SOURCE} {NAME} page 2 line {line}: {caption}",
			}
		)
	revision = re.search(r"Form 4562 \((\d{4})\)", page2)
	if not revision:
		raise SystemExit(f"{SOURCE}: no form revision year on page 2")
	form = [
		{
			"revision": int(revision.group(1)),
			"source": f"{SOURCE} {NAME} page 2: {revision.group(0)}",
		}
	]
	write(
		os.path.join("data", "form_4562.json"),
		{**header(SOURCE), "tables": {"lines": rows, "form": form}},
	)


if __name__ == "__main__":
	main()
