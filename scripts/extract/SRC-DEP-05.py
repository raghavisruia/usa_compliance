"""Bonus depreciation percentages -> data/bonus_depreciation.json (FA-06).

Source SRC-DEP-05: IRS Notice 2026-11 (interim guidance on OBBBA section 70301):
- property acquired after January 19, 2025 (the date of the written binding contract counts as the
  acquisition) has a permanent 100 percent additional first year depreciation;
- other property follows the TCJA phase-down: 100 percent through 2022, then 20 percentage points
  less each year by the year placed in service (40 percent in 2025);
- the taxpayer may elect 40 percent instead of 100 percent for property placed in service in the
  first taxable year ending after January 19, 2025.
The extractor stops when the words are no longer in the source.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-DEP-05", "n-26-11.pdf"
PERMANENT = (
	"a permanent 100 percent additional first year depreciation deduction for qualified property acquired "
	"and placed in service, and specified plants planted or grafted, after January 19, 2025"
)
PHASE_DOWN = (
	"has phased down by 20 percentage points annually beginning with qualified property acquired after "
	"September 27, 2017, and placed in service after December 31, 2022"
)
YEAR_2025 = "40 percent for qualified property placed in service during 2025"
ELECTION = "to elect to deduct 40 percent"
CONTRACT = "property is not treated as acquired after the date a written binding contract is entered into"


def text_of_notice() -> str:
	return " ".join(pdf_page(SOURCE, NAME, page) for page in range(1, 6))


def main():
	text = text_of_notice()
	for words in (PERMANENT, PHASE_DOWN, YEAR_2025, ELECTION, CONTRACT):
		require(text, words, SOURCE)
	# The phase-down by the year placed in service: 100 through 2022, then 20 points less a year
	phase = [{"placed_in_service_year": 2022 + n, "percent": max(100 - 20 * n, 0)} for n in range(0, 6)]
	if next(r["percent"] for r in phase if r["placed_in_service_year"] == 2025) != 40:
		raise SystemExit(f"{SOURCE}: the phase-down does not give 40 percent for 2025")
	rules = {
		"acquired_after": "2025-01-19",
		# The phase-down covers property acquired after September 27, 2017; for earlier property no
		# stored source gives the percent, and the app figures none
		"phase_down_acquired_from": "2017-09-28",
		"percent_after": 100,
		"election_percent": 40,
		"phase_down": phase,
		"source": f"{SOURCE} {NAME}: {PERMANENT}; {PHASE_DOWN}; {YEAR_2025}; {CONTRACT}",
	}
	write(os.path.join("data", "bonus_depreciation.json"), {**header(SOURCE), "tables": {"rules": [rules]}})


if __name__ == "__main__":
	main()
