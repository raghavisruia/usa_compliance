"""Ohio commercial activity tax -> data/gross_receipts_oh.json (SL-03).

Source SRC-STL-08: Ohio Department of Taxation, information release CAT 2023-01: for calendar year
2025 and later the exclusion amount is $6 million, and the rate of 0.26% applies to taxable gross
receipts over the exclusion.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-STL-08", "cat_2023_01.pdf"


def main():
	text = pdf_page(SOURCE, NAME, 1)
	require(text, "Commercial Activity Tax - Information Release CAT 2023-01", SOURCE)
	exclusion = require(
		text,
		"For calendar year 2025 and thereafter, the exclusion amount is increased to $6 million.",
		SOURCE,
	)
	rate = require(text, "The CAT rate of 0.26% remains unchanged", SOURCE)
	write(
		os.path.join("data", "gross_receipts_oh.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"state": "OH",
					"tax": "Commercial activity tax",
					"class": "all",
					"rate": float(re.search(r"([\d.]+)%", rate).group(1)) / 100,
					"exclusion": float(re.search(r"\$(\d+) million", exclusion).group(1)) * 1000000,
					"effective_from": "2025-01-01",
					"source": f"{SOURCE} {NAME} page 1: Major Tax Changes",
				}
			],
		},
	)


if __name__ == "__main__":
	main()
