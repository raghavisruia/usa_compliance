"""Record retention periods -> data/record_retention.json (OTH-03).

Source SRC-IRS-94: the IRS pages "How long should I keep records?" and "Employment tax
recordkeeping" (stored). The years refer to the period after the return was filed (a return filed
before the due date counts as filed on the due date): 3 years in general, 7 years for a claim of a
loss from worthless securities or a bad debt deduction, 4 years for employment tax records after the
tax is due or paid. Form 8300 records: 5 years (SRC-IRS-23, data/form_8300.json).
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE, NAME = "SRC-IRS-94", "keep_records.html"


def years(quote: str) -> int:
	return int(re.search(r"(\d+) years", quote).group(1))


def main():
	text = html_text(read_text(SOURCE, NAME))
	require(
		text,
		"Unless otherwise stated, the years refer to the period after the return was filed. Returns filed before the due date are treated as filed on the due date.",
		SOURCE,
	)
	general = require(
		text, "Keep records for 3 years if situations (4), (5), and (6) below do not apply to you.", SOURCE
	)
	bad_debt = require(
		text,
		"Keep records for 7 years if you file a claim for a loss from worthless securities or bad debt deduction.",
		SOURCE,
	)
	employment = require(
		text,
		"Keep employment tax records for at least 4 years after the date that the tax becomes due or is paid, whichever is later.",
		SOURCE,
	)
	property_rule = require(
		text,
		"Generally, keep records relating to property until the period of limitations expires for the year in which you dispose of the property.",
		SOURCE,
	)
	rows = [
		{
			"group": "Income tax records",
			"years": years(general),
			"basis": "return",
			"source": f"{SOURCE} {NAME}: Period of limitations, (1)",
			"quote": general,
		},
		{
			"group": "Bad debt and worthless securities",
			"years": years(bad_debt),
			"basis": "return",
			"source": f"{SOURCE} {NAME}: Period of limitations, (4)",
			"quote": bad_debt,
		},
		{
			"group": "Employment tax records",
			"years": years(employment),
			"basis": "tax_due",
			"source": f"{SOURCE} {NAME}: employment tax records",
			"quote": employment,
		},
		{
			"group": "Property records",
			"years": years(general),
			"basis": "disposal",
			"source": f"{SOURCE} {NAME}: Are the records connected to property?",
			"quote": property_rule,
		},
	]
	write(os.path.join("data", "record_retention.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
