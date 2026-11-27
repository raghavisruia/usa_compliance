"""Texas franchise tax -> data/gross_receipts_tx.json (SL-03).

Source SRC-STL-09: Texas Comptroller, franchise tax page (stored), table "Tax Rates, Thresholds and
Deduction Limits" for the report years 2026 and 2027: the no tax due threshold (total revenue) and the
rates for retail or wholesale and for other entities. The tax is on the margin, not on gross
receipts: the app compares total revenue with the threshold and shows the rate.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE, NAME = "SRC-STL-09", "tx_franchise.html"


def main():
	text = html_text(read_text(SOURCE, NAME))
	table = require(text, "2026 and 2027 Item Amount No Tax Due Threshold", SOURCE)
	body = text[text.index(table) : text.index("Tax Rates, Thresholds and Deduction Limits for Prior Years")]
	threshold = re.search(r"No Tax Due Threshold \$([\d,]+)", body)
	retail = re.search(r"Tax Rate \(retail or wholesale\) ([\d.]+)%", body)
	other = re.search(r"Tax Rate \(other than retail or wholesale\) ([\d.]+)%", body)
	if not (threshold and retail and other):
		raise SystemExit(f"{SOURCE}: the 2026 and 2027 table changed")
	rows = [
		{
			"state": "TX",
			"tax": "Franchise tax",
			"class": key,
			"rate": float(value) / 100,
			"no_tax_due_threshold": float(threshold.group(1).replace(",", "")),
			"report_years": [2026, 2027],
			"source": f"{SOURCE} {NAME}: Tax Rates, Thresholds and Deduction Limits, 2026 and 2027",
		}
		for key, value in (("retail_wholesale", retail.group(1)), ("other", other.group(1)))
	]
	write(os.path.join("data", "gross_receipts_tx.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
