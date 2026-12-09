"""Federal year-end due dates -> data/federal_due_dates.json (WS-08, the Home page).

Sources:
- SRC-IRS-96, Publication 509 (2026), Tax Calendars: Form 945 is due the last day of the first
  calendar month after the calendar year ends; the income tax return of each classification is due
  on the 15th day of a month after the end of the tax year (Form 1120: 4th; a short year of a
  corporation that began before the date of the sentence and ends June 30: by September 15, the 3rd
  month; Form 1120-S and Form 1065: 3rd; Form 1040 with Schedule C: 4th); a due date on a Saturday,
  Sunday or legal holiday moves to the next day that is not one.
- SRC-IRS-03, Instructions for Forms 1099-MISC and 1099-NEC (Rev. December 2026): Form 1099-NEC to
  the IRS and to the payee by January 31; Form 1099-MISC to the payee by January 31 and to the IRS
  by February 28 on paper or March 31 electronically; the same rule for a weekend or holiday.

SRC-IRS-03 has no extractor of its own, so its dates are taken here. The dates of Form 1096
(data/form_1096.json), Form 1099-INT (data/pub_1099.json) and Form 1042-S (data/form_1042s.json)
are in the data file of their own source.
"""

import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-IRS-96"
PUB = "p509.pdf"
MEC, MEC_FILE = "SRC-IRS-03", "i1099mec.pdf"
MONTHS = {
	"January": 1,
	"February": 2,
	"March": 3,
	"April": 4,
	"May": 5,
	"June": 6,
	"July": 7,
	"August": 8,
	"September": 9,
	"October": 10,
	"November": 11,
	"December": 12,
}
ORDINAL = re.compile(r"due on the (\d+)th day of the (\d)(?:st|nd|rd|th) month after the end of")
DATE = re.compile(
	r"(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2})"
)
# The income tax return of each classification (data/tax_classifications.json): its sentence on
# page 5 of Pub 509, and the form the sentence names when it is not the return form itself.
RETURNS = [
	(
		"Form 1120",
		"Form 1120",
		"Form 1120 (or Form 7004). This form is due on the 15th day of the 4th month after the end of the corporation's tax year.",
		"Corporations and S Corporations",
	),
	(
		"Form 1120-S",
		"Form 1120-S",
		"Form 1120-S (or Form 7004). This form is due on the 15th day of the 3rd month after the end of the corporation's tax year.",
		"Corporations and S Corporations",
	),
	(
		"Form 1065",
		"Form 1065",
		"Form 1065. This form is due on the 15th day of the 3rd month after the end of the partnership's tax year.",
		"Partnerships",
	),
	(
		"Schedule C (Form 1040)",
		"Form 1040",
		"Form 1040 or Form 1040-SR. This form is due on the 15th day of the 4th month after the end of your tax year.",
		"Individuals",
	),
]
SHORT_YEAR = re.compile(
	r"However, corporations with a short tax year that began before (\w+ \d{1,2}, \d{4}), and ends on "
	r"(\w+) (\d{1,2}), \d{4}, must file by (\w+) (\d{1,2}), \d{4}\."
)
WEEKEND = (
	"Generally, if a due date for performing any act for tax purposes falls on a Saturday, Sunday, or "
	"legal holiday, the act is considered to be performed timely if it is performed no later than the "
	"next day that isn't a Saturday, Sunday, or legal holiday."
)
LEGAL_HOLIDAY = 'The term "legal holiday" means any legal holiday in the District of Columbia.'
FORM_945 = (
	"Form 945, Annual Return of Withheld Federal Income Tax. This form is due the last day of the first "
	"calendar month after the calendar year ends."
)
MEC_WEEKEND = (
	"If any date shown falls on a Saturday, Sunday, or legal holiday in the District of Columbia or where "
	"the return is to be filed, the due date is the next business day."
)
NEC = "Section 6071(c) requires you to file Form 1099-NEC on or before January 31, using either paper or electronic filing procedures."
NEC_STATEMENT = "You are required to furnish the payee statements and file with the IRS by January 31."
MISC = "File Form 1099-MISC by February 28, if you file on paper, or March 31, if you file electronically."
MISC_STATEMENT = (
	"You are required to furnish the payee statements by January 31 and file with the IRS by February 28 "
	"(March 31, if filing electronically)."
)


def month_day(text: str) -> tuple[int, int]:
	month, day = DATE.search(text).groups()
	return MONTHS[month], int(day)


def calendar_row(form, to, filing, quote, page, after=""):
	"""A date in the calendar year after the tax year: the first date the quote names after `after`."""
	month, day = month_day(quote[quote.index(after) :] if after else quote)
	return {
		"form": form,
		"to": to,
		"filing": filing,
		"month": month,
		"day": day,
		"source": f"{MEC} {MEC_FILE} page {page}",
		"quote": quote,
	}


def information_rows() -> list[dict]:
	first = poppler_page(MEC, MEC_FILE, 1)
	nec_page = poppler_page(MEC, MEC_FILE, 9)
	misc_page = poppler_page(MEC, MEC_FILE, 4)
	for text, quote in ((first, NEC), (first, MISC), (first, MEC_WEEKEND), (nec_page, NEC_STATEMENT)):
		require(text, quote, MEC)
	require(misc_page, MISC_STATEMENT, MEC)
	text = poppler_page(SOURCE, PUB, 6)
	require(text, FORM_945, SOURCE)
	return [
		calendar_row("Form 1099-NEC", ["irs"], "any", NEC, 1),
		calendar_row("Form 1099-NEC", ["recipient"], "any", NEC_STATEMENT, 9),
		calendar_row("Form 1099-MISC", ["recipient"], "any", MISC_STATEMENT, 4),
		calendar_row("Form 1099-MISC", ["irs"], "paper", MISC, 1),
		calendar_row("Form 1099-MISC", ["irs"], "electronic", MISC, 1, after="paper"),
		{
			"form": "Form 945",
			"to": ["irs"],
			"filing": "any",
			"months_after_year_end": 1,
			"day": "last",
			"source": f"{SOURCE} {PUB} page 6 Employer's Tax Calendar, Forms you may need to file, 5",
			"quote": FORM_945,
		},
	]


def income_tax_rows(text: str) -> list[dict]:
	rows = []
	for return_form, form, quote, heading in RETURNS:
		require(text, quote, SOURCE)
		day, months = ORDINAL.search(quote).groups()
		rows.append(
			{
				"return_form": return_form,
				"form": form,
				"months_after_year_end": int(months),
				"day": int(day),
				"source": f"{SOURCE} {PUB} page 5 Fiscal-Year Taxpayers, {heading}",
				"quote": quote,
			}
		)
	return rows


def short_year_rows(text: str) -> list[dict]:
	"""A corporation's short tax year that began before the date and ends June 30: the 3rd month."""
	match = SHORT_YEAR.search(re.sub(r"\s+", " ", text))
	if not match:
		raise SystemExit(f"{SOURCE}: the June 30 sentence of Form 1120 is missing")
	began, end_month, end_day, due_month, due_day = match.groups()
	return [
		{
			"return_form": "Form 1120",
			"year_end_month": MONTHS[end_month],
			"year_end_day": int(end_day),
			"began_before": datetime.strptime(began, "%B %d, %Y").date().isoformat(),
			"months_after_year_end": MONTHS[due_month] - MONTHS[end_month],
			"day": int(due_day),
			"source": f"{SOURCE} {PUB} page 5 Fiscal-Year Taxpayers, Corporations and S Corporations",
			"quote": match.group(0),
		}
	]


def main():
	text = poppler_page(SOURCE, PUB, 5)
	background = poppler_page(SOURCE, PUB, 3)
	require(background, WEEKEND, SOURCE)
	require(background, LEGAL_HOLIDAY, SOURCE)
	write(
		os.path.join("data", "federal_due_dates.json"),
		{
			**header(SOURCE),
			"rows": information_rows(),
			"tables": {
				"income_tax": income_tax_rows(text),
				"june_30_short_year": short_year_rows(text),
				"business_day": [
					{
						"rule": "next_business_day",
						"text": WEEKEND,
						"source": f"{SOURCE} {PUB} page 3 Saturday, Sunday, or legal holiday",
					},
					{
						"rule": "legal_holiday",
						"text": LEGAL_HOLIDAY,
						"source": f"{SOURCE} {PUB} page 3 Saturday, Sunday, or legal holiday",
					},
					{
						"rule": "next_business_day",
						"text": MEC_WEEKEND,
						"source": f"{MEC} {MEC_FILE} page 1 Filing dates",
					},
				],
			},
		},
	)


if __name__ == "__main__":
	main()
