"""UCC Article 4 (Cornell LII): the six-month rules of checks -> data/check_rules.json.

- 4-403(b): a stop-payment order is effective for six months (CHK-12: the reminder to renew it).
- 4-404: a bank need not pay a check presented more than six months after its date (CHK-13: a stale
  check, and "Void after 6 months" on the check face).
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE = "SRC-BNK-13"
STOP = "A stop-payment order is effective for six months"
STALE = "which is presented more than six months after its date"


def main():
	stop = re.sub(r"\s+", " ", html_text(read_text(SOURCE, "ucc-4-403.html")))
	stale = re.sub(r"\s+", " ", html_text(read_text(SOURCE, "ucc-4-404.html")))
	require(stop, STOP, SOURCE)
	require(stale, STALE, SOURCE)
	write(
		os.path.join("data", "check_rules.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"key": "stop_payment_months",
					"value": 6,
					"text": STOP,
					"source": f"{SOURCE} ucc-4-403.html (b)",
				},
				{
					"key": "stale_check_months",
					"value": 6,
					"text": STALE,
					"source": f"{SOURCE} ucc-4-404.html",
				},
			],
		},
	)


if __name__ == "__main__":
	main()
