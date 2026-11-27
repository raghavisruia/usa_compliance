"""Section 481(a) adjustment periods -> data/method_change_rules.json (TAX-08).

Source SRC-ITR-07: Instructions for Form 3115 (Rev. December 2022), Part IV, lines 25 and 28. A
negative adjustment is taken in the year of change; a positive adjustment is spread over the year of
change and the next 3 tax years; a positive adjustment of less than $50,000 may be taken in one year
by election. The extractor stops when the words are no longer in the source.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-ITR-07", "i3115.pdf"
TITLE = "Instructions for Form 3115 (Rev. December 2022)"
PERIODS = (
	"The section 481(a) adjustment period is generally 1 tax year (year of change) for a negative section "
	"481(a) adjustment and 4 tax years (year of change and next 3 tax years) for a positive section 481(a) "
	"adjustment."
)
ELECTION = (
	"An applicant may elect a 1-year section 481(a) adjustment period for a positive section 481(a) "
	"adjustment that is less than $50,000."
)


def main():
	require(pdf_page(SOURCE, NAME, 1), TITLE, SOURCE)
	require(pdf_page(SOURCE, NAME, 9), PERIODS, SOURCE)
	require(pdf_page(SOURCE, NAME, 10), ELECTION, SOURCE)
	rules = [
		{"rule": "negative_years", "value": 1, "source": f"{SOURCE} {NAME} page 9 line 25: {PERIODS}"},
		{"rule": "positive_years", "value": 4, "source": f"{SOURCE} {NAME} page 9 line 25: {PERIODS}"},
		{
			"rule": "one_year_election_below",
			"value": 50000,
			"source": f"{SOURCE} {NAME} page 10 line 28: {ELECTION}",
		},
	]
	write(os.path.join("data", "method_change_rules.json"), {**header(SOURCE), "tables": {"rules": rules}})


if __name__ == "__main__":
	main()
