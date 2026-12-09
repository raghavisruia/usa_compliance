"""Instructions for Form 1042-S (2026), Appendixes A and B: the codes the app uses for a payment to
a foreign payee -> data/form_1042s.json. Only the codes of a supplier payment are taken; each is
checked against the stored instructions. Also the due date of the form ("Where, When, and How To
File", page 3)."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-IRS-08"
INCOME = [
	("10", "Industrial royalties"),
	("12", "Other royalties (for example, copyright, software, broadcasting, endorsement payments)"),
	("14", "Real property income and natural resources royalties"),
	("17", "Compensation for independent personal services"),
	("23", "Other income"),
]
CH3_EXEMPTION = [
	("01", "Effectively connected income"),
	("02", "Exempt or reduced withholding under IRC"),
	("03", "Income is not from U.S. sources"),
	("04", "Exempt or reduced withholding under tax treaty"),
]
CH4_EXEMPTION = [
	("16", "Excluded nonfinancial payment"),
	("21", "Other payment not subject to chapter 4 withholding"),
]
CH3_STATUS = [
	("08", "Partnership other than withholding foreign partnership"),
	("15", "Corporation"),
	("16", "Individual"),
]


# Appendix C, example of a U.S. corporate withholding agent: boxes 12b and 12c.
AGENT_EXAMPLE = (
	'WA enters "15" in box 12b and "02" in box 12c because it is a U.S. corporate withholding agent '
	"that is not a financial institution"
)
AGENT_STATUS = [("12b", "15"), ("12c", "02")]
WHEN = (
	"Forms 1042-S, whether filed on paper or electronically, must be filed with the IRS and be furnished "
	"to the recipient of the income by March 15 of the following calendar year."
)
MONTHS = {"January": 1, "February": 2, "March": 3}
WEEKEND = (
	"If the 15th falls on a Saturday, Sunday, or legal holiday in the District of Columbia or where the "
	"return is to be filed, the due date is the next business day."
)


def main():
	example = poppler_page(SOURCE, "i1042s.pdf", 43)
	require(example, AGENT_EXAMPLE, SOURCE)
	when = poppler_page(SOURCE, "i1042s.pdf", 3)
	require(when, WHEN, SOURCE)
	require(when, WEEKEND, SOURCE)
	due = re.search(r"by (January|February|March) (\d{1,2}) of the following calendar year", WHEN)
	income = poppler_page(SOURCE, "i1042s.pdf", 39)
	codes = poppler_page(SOURCE, "i1042s.pdf", 40)
	require(income, "Box 1 Income Codes", SOURCE)
	require(codes, "Exemption Codes, Recipient Status Codes", SOURCE)
	for _code, text in INCOME:
		require(income, text, SOURCE)
	for _code, text in CH3_EXEMPTION + CH4_EXEMPTION + CH3_STATUS:
		require(codes, text, SOURCE)

	def rows(kind, pairs, page):
		return [
			{"kind": kind, "code": c, "text": t, "source": f"{SOURCE} i1042s.pdf page {page}"}
			for c, t in pairs
		]

	write(
		os.path.join("data", "form_1042s.json"),
		{
			**header(SOURCE),
			"rows": rows("income", INCOME, 39)
			+ rows("ch3_exemption", CH3_EXEMPTION, 40)
			+ rows("ch4_exemption", CH4_EXEMPTION, 40)
			+ rows("ch3_status", CH3_STATUS, 40)
			+ [
				{
					"kind": "agent_status",
					"box": box,
					"code": c,
					"text": "U.S. corporate withholding agent that is not a financial institution",
					"source": f"{SOURCE} i1042s.pdf page 43 Appendix C",
				}
				for box, c in AGENT_STATUS
			],
			"tables": {
				"due_dates": [
					{
						"form": "Form 1042-S",
						"to": ["irs", "recipient"],
						"filing": "any",
						"month": MONTHS[due.group(1)],
						"day": int(due.group(2)),
						"source": f"{SOURCE} i1042s.pdf page 3 Where, When, and How To File",
						"quote": WHEN,
					}
				],
				"business_day": [
					{
						"rule": "next_business_day",
						"text": WEEKEND,
						"source": f"{SOURCE} i1042s.pdf page 3 Where, When, and How To File",
					}
				],
			},
		},
	)


if __name__ == "__main__":
	main()
