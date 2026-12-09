"""Form 1096 (2026): its boxes, the form type codes of box 6 and its due dates ("When to file")
-> data/form_1096.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-IRS-06"
BOXES = [
	("1", "Employer identification number"),
	("2", "Social security number"),
	("3", "Total number of forms"),
	("4", "Federal income tax withheld"),
	("5", "Total amount reported with this Form 1096"),
]
# When to file (page 2): in the calendar year after the tax year, by the date of the forms it sends.
WHEN = "File Form 1096 in the calendar year following the year for which the information is being reported, as follows."
WEEKEND = (
	"If any date shown falls on a Saturday, Sunday, or legal holiday in the District of Columbia or where "
	"the return is to be filed, the due date is the next business day."
)
DUE = [
	(
		["1097", "1098", "1099", "3921", "3922", "W-2G"],
		"With Forms 1097, 1098, 1099, 3921, 3922, or W-2G, file by February 28.",
	),
	(["1099-NEC"], "With Forms 1099-NEC, file by January 31."),
]
MONTHS = {"January": 1, "February": 2, "March": 3}


def due_dates(text):
	for quote in (WHEN, WEEKEND):
		require(text, quote, SOURCE)
	rows = []
	for forms, quote in DUE:
		require(text, quote, SOURCE)
		month, day = re.search(r"file by (January|February|March) (\d{1,2})\.", quote).groups()
		rows.append(
			{
				"form": "Form 1096",
				"with_forms": forms,
				"to": ["irs"],
				"filing": "paper",
				"month": MONTHS[month],
				"day": int(day),
				"source": f"{SOURCE} f1096.pdf page 2 When to file",
				"quote": quote,
			}
		)
	return rows


def main():
	text = poppler_page(SOURCE, "f1096.pdf", 2)
	require(text, "Annual Summary and Transmittal of U.S. Information Returns", SOURCE)
	require(text, "Photocopies are not acceptable.", SOURCE)
	for box, label in BOXES:
		require(text, f"{box} {label}", SOURCE)
	# The codes of box 6 stand after the form names in the layout of the page.
	require(text, "1099-LTC 1099-MISC 1099-NEC 1099-OID 1099-PATR 93 95 71 96 97", SOURCE)
	require(text, "1099-INT 92", SOURCE)
	codes = {"1099-MISC": "95", "1099-NEC": "71", "1099-INT": "92"}
	# Box 5: the total of the amounts from the boxes that the instructions list for each form.
	instructions = poppler_page(SOURCE, "f1096.pdf", 3, layout=True)
	require(instructions, "enter the total of the amounts", SOURCE)
	total_boxes = []
	for form in codes:
		match = re.search(rf"Form {form}\s+Box(?:es)? ([0-9a-z, and]+?)\s*$", instructions, re.M)
		if not match:
			raise SystemExit(f"{SOURCE}: no box 5 list for {form}")
		listed = [b for b in re.split(r",\s*|\s+and\s+|\s+", match.group(1)) if b and b != "and"]
		total_boxes.append({"form": form, "boxes": listed, "source": f"{SOURCE} f1096.pdf page 3 box 5"})
	write(
		os.path.join("data", "form_1096.json"),
		{
			**header(SOURCE),
			"rows": [
				{"box": box, "label": label, "source": f"{SOURCE} f1096.pdf page 2"} for box, label in BOXES
			],
			"tables": {
				"type_codes": [
					{"form": form, "code": code, "source": f"{SOURCE} f1096.pdf page 2 box 6"}
					for form, code in codes.items()
				],
				"total_boxes": total_boxes,
				"due_dates": due_dates(text),
				"business_day": [
					{
						"rule": "next_business_day",
						"text": WEEKEND,
						"source": f"{SOURCE} f1096.pdf page 2 When to file",
					}
				],
			},
		},
	)


if __name__ == "__main__":
	main()
