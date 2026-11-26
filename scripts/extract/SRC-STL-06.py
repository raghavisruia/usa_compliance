"""FTB Publication 1017: California nonresident withholding -> data/state_withholding_rules.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE = "SRC-STL-06"


def main():
	text = html_text(read_text(SOURCE, "1017.html"))
	require(text, "Revised: 02/2026", SOURCE)
	rate = re.search(
		r"The withholding rate is (\d+) percent of the following: Gross payments made to nonresident independent contractors for services performed in California\.",
		text,
	)
	if not rate:
		raise SystemExit(f"{SOURCE}: the rate sentence for services performed in California is missing")
	threshold = re.search(
		r"The withholding agent is required to withhold once the total payments exceed \$([\d,]+) in a calendar year\.",
		text,
	)
	if not threshold:
		raise SystemExit(f"{SOURCE}: the threshold sentence is missing")
	write(
		os.path.join("data", "state_withholding_rules.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"state": "CA",
					"income": "Services performed in the state",
					"rate_percent": int(rate.group(1)),
					"threshold": int(threshold.group(1).replace(",", "")),
					"threshold_period": "calendar year",
					"source": f"{SOURCE} 1017.html question 13 and question 10",
				}
			],
		},
	)


if __name__ == "__main__":
	main()
