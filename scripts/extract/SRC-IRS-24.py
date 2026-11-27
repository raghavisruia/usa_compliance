"""Form 5472 Part IV lines -> data/form_5472.json (OTH-02).

Source SRC-IRS-24: Form 5472 (stored PDF), page 2, Part IV "Monetary Transactions Between Reporting
Corporations and Foreign Related Party": the lines of amounts received (9 to 22) and paid (23 to 36).
The extractor keeps the lines that the app fills from invoices with a related party.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-IRS-24", "f5472.pdf"
# (line, caption on the form, what the app puts on it)
LINES = [
	("9", "Sales of stock in trade (inventory)", "received:stock"),
	("10", "Sales of tangible property other than stock in trade", "received:fixed_asset"),
	(
		"15",
		"Consideration received for technical, managerial, engineering, construction, scientific, or like services",
		"received:service",
	),
	("22", "Total. Combine amounts on lines 9 through 21", "received:total"),
	("23", "Purchases of stock in trade (inventory)", "paid:stock"),
	("24", "Purchases of tangible property other than stock in trade", "paid:fixed_asset"),
	(
		"29",
		"Consideration paid for technical, managerial, engineering, construction, scientific, or like services",
		"paid:service",
	),
]


def main():
	text = pdf_page(SOURCE, NAME, 2)
	require(
		text, "Part IV Monetary Transactions Between Reporting Corporations and Foreign Related Party", SOURCE
	)
	rows = [
		{
			"line": line,
			"caption": require(text, f"{line} {caption}", SOURCE)[len(line) + 1 :],
			"fills": fills,
			"source": f"{SOURCE} {NAME} page 2 Part IV line {line}",
		}
		for line, caption, fills in LINES
	]
	total_paid = require(text, "36 Total. Combine amounts on lines 23 through 35", SOURCE)
	rows.append(
		{
			"line": "36",
			"caption": total_paid[3:],
			"fills": "paid:total",
			"source": f"{SOURCE} {NAME} page 2 Part IV line 36",
		}
	)
	write(os.path.join("data", "form_5472.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
