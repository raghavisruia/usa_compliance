"""BAI2 type codes -> data/bai2_type_codes.json (BNK-02).

Source SRC-BNK-06: BAI Cash Management Balance Reporting Specifications Version 2 (10/2005), the
stored text of the record format and type code pages (the manual may not be redistributed). Each
row of Appendix A, "Uniform BAI Balance Reporting Type Codes", gives the code, the transaction
(NA, CR, DB), the level (Status, Summary, Detail) and a description. Read from the source:
- the balances that a statement shows: status codes 010 Opening Ledger, 015 Closing Ledger,
  040 Opening Available, 045 Closing Available;
- a paid cheque: the detail code whose description is "Check Paid" (475). Its check number is in
  the Customer Reference Number of the 16 record (page of record 16).
The extractor stops when a quoted fact is no longer in the source.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, read_text, require, write

SOURCE = "SRC-BNK-06"
NAME = "cash_management_2005.pdf.pages.txt"
BALANCES = {
	"Opening Ledger": "opening_ledger",
	"Closing Ledger": "closing_ledger",
	"Opening Available": "opening_available",
	"Closing Available": "closing_available",
}
# The transaction column is NA, CR or DB; "----" (890, non-monetary detail) moves no money (NA)
ROW = re.compile(r"^(\d{3}) (NA|CR|DB|----) (Status|Summary|Detail) (.+?)\s*$", re.M)
# Customised type codes: the ranges that the source gives (Appendix A, "Customized type codes")
RANGES = (
	("900\u2013919 Account Status Codes", 900, 919, "NA", "Status"),
	("920\u2013959 Credit Summary and Detail", 920, 959, "CR", "Detail"),
	("960\u2013999 Debit Summary and Detail", 960, 999, "DB", "Detail"),
)


def main():
	text = read_text(SOURCE, NAME)
	require(text, "UNIFORM BAI BALANCE REPORTING TYPE CODES", SOURCE)
	require(text, "Customer Reference Number", SOURCE)
	codes = []
	for code, transaction, level, description in ROW.findall(text):
		description = description.strip()
		row = {
			"code": code,
			"transaction": "NA" if transaction == "----" else transaction,
			"level": level,
			"description": description,
			"source": f"{SOURCE} Appendix A, type code {code}",
		}
		if level == "Status" and description in BALANCES:
			row["balance"] = BALANCES[description]
		if level == "Detail" and transaction == "DB" and description == "Check Paid":
			row["cheque_paid"] = 1
		codes.append(row)
	found = {row["code"]: row for row in codes}
	for code, key in (
		("010", "opening_ledger"),
		("015", "closing_ledger"),
		("040", "opening_available"),
		("045", "closing_available"),
	):
		if found.get(code, {}).get("balance") != key:
			raise SystemExit(f"{SOURCE}: type code {code} is no longer the {key} balance")
	if not found.get("475", {}).get("cheque_paid"):
		raise SystemExit(f"{SOURCE}: type code 475 is no longer Check Paid")
	if len(found) != len(codes):
		raise SystemExit(f"{SOURCE}: a type code is in the table twice")
	if found.get("890", {}).get("transaction") != "NA":
		raise SystemExit(f"{SOURCE}: type code 890 is no longer a non-monetary detail")
	ranges = []
	for quote, start, end, transaction, level in RANGES:
		require(text, quote, SOURCE)
		ranges.append(
			{
				"start": start,
				"end": end,
				"transaction": transaction,
				"level": level,
				"description": quote.split(" ", 1)[1],
				"source": f"{SOURCE} Appendix A, customized type codes {start}-{end}",
			}
		)
	write(
		os.path.join("data", "bai2_type_codes.json"),
		{**header(SOURCE), "tables": {"type_codes": codes, "custom_ranges": ranges}},
	)


if __name__ == "__main__":
	main()
