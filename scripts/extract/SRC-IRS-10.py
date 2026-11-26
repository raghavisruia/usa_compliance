"""Instructions for Form W-8BEN and W-8BEN-E: the expiry rule -> data/w8_forms.json.

SRC-IRS-11 has no extractor of its own: this one reads both instructions, so the rule of the two
forms stays in one file.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE = "SRC-IRS-10"
RULE = "ending on the last day of the third succeeding calendar year"


def main():
	ben = pdf_page(SOURCE, "iw8ben.pdf", 3)
	require(ben, "Expiration of Form W-8BEN.", SOURCE)
	require(ben, RULE, SOURCE)
	bene = pdf_page("SRC-IRS-11", "iw8bene.pdf", 4)
	require(bene, RULE, "SRC-IRS-11")
	write(
		os.path.join("data", "w8_forms.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"form": "W-8BEN",
					"revision": "Rev. October 2021",
					"expires_after_years": 3,
					"expires_on": "last day of the calendar year",
					"source": f"{SOURCE} iw8ben.pdf page 3 Expiration of Form W-8BEN",
				},
				{
					"form": "W-8BEN-E",
					"revision": "Rev. October 2021",
					"expires_after_years": 3,
					"expires_on": "last day of the calendar year",
					"source": "SRC-IRS-11 iw8bene.pdf page 4 Expiration of Form W-8BEN-E",
				},
			],
		},
	)


if __name__ == "__main__":
	main()
