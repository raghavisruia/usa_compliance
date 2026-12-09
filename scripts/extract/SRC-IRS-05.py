"""Publication 1099 (2026), General Instructions for Certain Information Returns: the TCC
processing time, the rules for an electronic recipient statement, and the due dates of Form 1099-INT
from the Guide to Information Returns -> data/pub_1099.json. (The dates of Forms 1099-NEC and
1099-MISC come from their own instructions, scripts/extract/SRC-IRS-96.py.)"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-IRS-05"
# The disclosures the payer must show before an electronic statement (page 20, "Consent"), with
# the start of each bullet as it stands in the source.
DISCLOSURES = [
	(
		"paper_copy_without_consent",
		"If the recipient does not consent to receive the statement electronically, a paper copy will be provided.",
	),
	("scope_and_duration", "The scope and duration of the consent."),
	("paper_copy_after_consent", "How to obtain a paper copy after giving consent."),
	("withdrawal", "How to withdraw the consent."),
	("termination", "Notice of termination."),
	("update_information", "Procedures to update the recipient's information."),
	(
		"hardware_and_software",
		"A description of the hardware and software required to access, print, and retain a statement",
	),
]


GUIDE_PAGE = 30
WEEKEND = (
	"If any filing due date in these instructions falls on a Saturday, Sunday, or a legal holiday, you will "
	"be considered to have timely filed if you file by the next day that is not a Saturday, Sunday, or a "
	"legal holiday."
)
ELECTRONIC = "* The due date is March 31 if filed electronically."
MONTHS = {"January": 1, "February": 2, "March": 3}


def guide_dates(form: str) -> list[dict]:
	"""The row of a form in the Guide to Information Returns: the date to the IRS (a "*" is the paper
	date; the footnote gives the electronic one) and the date to the recipient."""
	layout = poppler_page(SOURCE, "p1099.pdf", GUIDE_PAGE, layout=True)
	block = re.search(rf"^{re.escape(form)}\s.*?(?=^1099-)", layout, re.S | re.M)
	if not block:
		raise SystemExit(f"{SOURCE}: no row of {form} in the Guide to Information Returns")
	dates = re.search(
		r"(January|February|March) (\d{1,2})(\*?)\s+(January|February|March) (\d{1,2})\**", block.group(0)
	)
	if not dates or not dates.group(3):
		raise SystemExit(f"{SOURCE}: the due dates of {form} changed")
	text = poppler_page(SOURCE, "p1099.pdf", GUIDE_PAGE)
	require(text, ELECTRONIC, SOURCE)
	irs_month, irs_day, _star, to_month, to_day = dates.groups()
	electronic = re.search(r"(January|February|March) (\d{1,2})", ELECTRONIC)
	source = f"{SOURCE} p1099.pdf page {GUIDE_PAGE} Guide to Information Returns, {form}"
	return [
		{
			"form": f"Form {form}",
			"to": ["irs"],
			"filing": "paper",
			"month": MONTHS[irs_month],
			"day": int(irs_day),
			"source": source,
		},
		{
			"form": f"Form {form}",
			"to": ["irs"],
			"filing": "electronic",
			"month": MONTHS[electronic.group(1)],
			"day": int(electronic.group(2)),
			"source": source,
		},
		{
			"form": f"Form {form}",
			"to": ["recipient"],
			"filing": "any",
			"month": MONTHS[to_month],
			"day": int(to_day),
			"source": source,
		},
	]


def main():
	cover = poppler_page(SOURCE, "p1099.pdf", 1)
	tcc = re.search(r"The typical TCC application will be processed within (\d+) business days", cover)
	if not tcc:
		raise SystemExit(f"{SOURCE}: the TCC processing sentence is missing")
	page = poppler_page(SOURCE, "p1099.pdf", 20)
	require(page, "The recipient must consent in the affirmative", SOURCE)
	for _key, text in DISCLOSURES:
		require(page, text, SOURCE)
	require(page, "accessible to the recipient through October 15 of that year", SOURCE)
	truncation = poppler_page(SOURCE, "p1099.pdf", 16)
	require(truncation, "A filer's TIN may not be truncated on any form.", SOURCE)
	require(truncation, "Filers of information returns are permitted to truncate a payee's TIN", SOURCE)
	guide = poppler_page(SOURCE, "p1099.pdf", GUIDE_PAGE - 1)
	require(guide, WEEKEND, SOURCE)
	write(
		os.path.join("data", "pub_1099.json"),
		{
			**header(SOURCE),
			"rows": [
				{"key": key, "text": text, "source": f"{SOURCE} p1099.pdf page 20 Consent"}
				for key, text in DISCLOSURES
			],
			"tables": {
				"tcc": [
					{"business_days": int(tcc.group(1)), "source": f"{SOURCE} p1099.pdf page 1 What's New"}
				],
				"posting": [
					{
						"available_until": "10-15",
						"source": f"{SOURCE} p1099.pdf page 20 Format, posting, and notification",
					}
				],
				"tin_truncation": [
					{
						"payee_tin": "may be truncated on Copy B",
						"filer_tin": "may not be truncated on any form",
						"source": f"{SOURCE} p1099.pdf page 16 Truncating payee's TIN on payee statements",
					}
				],
				"due_dates": guide_dates("1099-INT"),
				"business_day": [
					{
						"rule": "next_business_day",
						"text": WEEKEND,
						"source": f"{SOURCE} p1099.pdf page {GUIDE_PAGE - 1} Guide to Information Returns",
					}
				],
			},
		},
	)


if __name__ == "__main__":
	main()
