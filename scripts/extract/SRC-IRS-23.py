"""Form 8300 rules -> data/form_8300.json (OTH-01).

Source SRC-IRS-23: the IRS Form 8300 reference guide (stored page). It states the threshold (more
than $10,000 of cash), the window of related payments (installments within one year of the first
payment; a new count after each filed form), the due date (within 15 days after the cash is received,
the next business day when the 15th day is a Saturday, Sunday or holiday), the customer statement
(by January 31 of the year after the cash transaction) and the record period (five years).
The threshold is also the US Tax Year Value form_8300_threshold (data/tax_year_values.json).
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE, NAME = "SRC-IRS-23", "form_8300_reference_guide.html"


def main():
	text = html_text(read_text(SOURCE, NAME))
	threshold = require(
		text, "The law requires trades and businesses report cash payments of more than $10,000", SOURCE
	)
	due = require(
		text,
		"Generally, a business must file Form 8300 within 15 days after they receive the cash. If the 15th day falls on a Saturday, Sunday, or holiday the business must file the report on the next business day.",
		SOURCE,
	)
	window = require(
		text,
		"If the first payment is not more than $10,000, the business adds the first payment and any later payments made within one year of the first payment.",
		SOURCE,
	)
	recount = require(
		text,
		"After business files first Form 8300, it must start a new count of cash payments received from the buyer.",
		SOURCE,
	)
	statement = require(
		text,
		"Notification statements must be provided to customers by January 31 of the year following the cash transaction.",
		SOURCE,
	)
	keep = require(
		text,
		"A business should keep a copy of every Form 8300 it files, supporting documentation and the required statement it sends to customers, for at least five years from the date filed.",
		SOURCE,
	)
	rule = {
		"threshold": int(re.search(r"\$([\d,]+)", threshold).group(1).replace(",", "")),
		"threshold_rule": "more than",
		"due_days": int(re.search(r"within (\d+) days", due).group(1)),
		"due_moves_to_next_business_day": True,
		"window_months": 12,
		"new_count_after_filing": True,
		"statement_due": {
			"month": 1,
			"day": int(re.search(r"January (\d+)", statement).group(1)),
			"year_offset": 1,
		},
		"keep_years": 5,
		"source": f"{SOURCE} {NAME}: Introduction; When to report payments; Multiple payments; Required written statement for customers; Recordkeeping",
		"quotes": [threshold, due, window, recount, statement, keep],
	}
	write(os.path.join("data", "form_8300.json"), {**header(SOURCE), "rows": [rule]})


if __name__ == "__main__":
	main()
