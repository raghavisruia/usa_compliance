"""States that allow cash basis sales tax reporting -> data/sales_tax_cash_basis_states.json (ST-06).

Source SRC-SST-06: the rule of each state as the state publishes it (stored as fetched):
- Washington, WAC 458-20-199 (2): "Method one, cash basis": only when the books of account are
  regularly kept on a cash receipts basis.
- Kentucky, 103 KAR 31:011: a retailer who keeps records on a cash basis may elect that method.
- Minnesota, Rules 8130.1800: cash basis or accrual basis; the election follows the method of
  the income tax return.
A state that is not in this file reports on the accrual basis in the app; a state is added when
its rule is stored. The extractor stops when the words are no longer in the source.
"""

import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, read_text, write

SOURCE = "SRC-SST-06"
# (state, file, words of the source, condition)
STATES = [
	(
		"WA",
		"wa-wac-458-20-199.htm",
		"Method one, cash basis. A taxpayer may file excise tax returns in each reporting period with figures based upon cash receipts only if the taxpayer's books of account are regularly kept on a cash receipts basis.",
		"The books of account are regularly kept on a cash receipts basis.",
	),
	(
		"KY",
		"ky-103-kar-31-011.html",
		"if the retailer maintains his records on a cash basis and accounts for cash collections rather than sales transactions, he may elect to use that method in reporting his sales and use tax liability",
		"The records are kept on a cash basis; a change of method needs the written consent of the department.",
	),
	(
		"MN",
		"mn-8130-1800.html",
		"on the cash basis as the consideration is received; or § B. on the accrual basis as sales are made.",
		"The election follows the method of the income tax return unless the department permits another.",
	),
]


def plain(text: str) -> str:
	text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
	return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text))).replace("\u2019", "'").strip()


def main():
	rows = []
	for state, name, words, condition in STATES:
		if words not in plain(read_text(SOURCE, name)):
			raise SystemExit(f"{SOURCE}: {name} no longer says: {words!r}")
		rows.append({"state": state, "condition": condition, "source": f"{SOURCE} {name}: {words}"})
	write(
		os.path.join("data", "sales_tax_cash_basis_states.json"),
		{**header(SOURCE), "tables": {"states": rows}},
	)


if __name__ == "__main__":
	main()
