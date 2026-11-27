"""De minimis safe harbor -> data/de_minimis.json (FA-09).

Source SRC-DEP-06: IRS Notice 2015-82: for a taxpayer without an applicable financial statement
(AFS), the de minimis safe harbor limitation of section 1.263(a)-1(f)(1)(ii)(D) is $2,500 per
invoice (or per item as substantiated by invoice), for costs incurred in taxable years beginning on
or after January 1, 2016. The extractor stops when the words are no longer in the source.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-DEP-06", "n-15-82.pdf"
LIMIT = "limitation for a taxpayer without an AFS is increased from $500 to $2,500"
EFFECTIVE = (
	"This Notice is effective for costs incurred during taxable years beginning on or after January 1, 2016"
)


def main():
	text = " ".join(pdf_page(SOURCE, NAME, page) for page in (1, 2, 3, 4, 5))
	require(text, LIMIT, SOURCE)
	require(text, EFFECTIVE, SOURCE)
	rows = [
		{
			"filer": "Without an applicable financial statement",
			"limit": 2500,
			"effective_from": "2016-01-01",
			"source": f"{SOURCE} {NAME}: {LIMIT}. {EFFECTIVE}.",
		}
	]
	write(os.path.join("data", "de_minimis.json"), {**header(SOURCE), "tables": {"limits": rows}})


if __name__ == "__main__":
	main()
