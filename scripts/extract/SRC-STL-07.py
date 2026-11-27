"""Washington B&O tax rates -> data/gross_receipts_wa.json (SL-03).

Source SRC-STL-07: Washington Department of Revenue, "Business & occupation tax classifications"
(stored page, viewed 27 Nov 2026), table "Major B&O classifications": the rate of each major
classification. The page gives the rates in force when it was viewed: the rows start on 2026-01-01
and the next stored page adds rows (the Department announced new rates from 2027-01-01).
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE, NAME = "SRC-STL-07", "wa_bo_classifications.html"
# (class key, label on the page, prior-year receipts from, to)
CLASSES = [
	("retailing", "Retailing", None, None),
	("wholesaling", "Wholesaling", None, None),
	("service", "Service & other activities (Less than $1,000,000 in the prior year)", 0, 999999.99),
	(
		"service",
		"Service & other activities ($1,000,000 to $4,999,999 in the prior year)",
		1000000,
		4999999.99,
	),
	("service", "Service & other activities ($5 million or more in the prior year)", 5000000, None),
]


def main():
	text = html_text(read_text(SOURCE, NAME))
	require(text, "Major B&O classifications B&O classification Rate", SOURCE)
	body = text[text.index("Major B&O classifications") : text.index("Specialized B&O tax classifications")]
	rows = []
	for key, label, low, high in CLASSES:
		m = re.search(re.escape(label) + r" (\.\d+)", body)
		if not m:
			raise SystemExit(f"{SOURCE}: no rate for {label!r}")
		rows.append(
			{
				"state": "WA",
				"tax": "Business and occupation tax",
				"class": key,
				"label": label,
				"rate": float(m.group(1)),
				"prior_year_receipts_from": low,
				"prior_year_receipts_to": high,
				"effective_from": "2026-01-01",
				"source": f"{SOURCE} {NAME}: Major B&O classifications, {label}",
			}
		)
	write(os.path.join("data", "gross_receipts_wa.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
