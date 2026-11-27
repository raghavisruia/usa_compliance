"""NAUPA II standard electronic file format -> data/naupa_ii.json (SL-01).

Source SRC-STL-01: the NAUPA Standard Electronic File Format (document of 1/29/2025). Pages 19 to 24
give the layout of each record type (field number, field ID, number of positions, from-thru, type C or
N, class M, R or O). Each record has 625 positions: the extractor checks that the fields of the
HOLDER, PROPERTY and SUMINFO records start where the one before ends and end at position 625. Page 17
gives the property type codes, page 15 the relationship codes and page 18 the ownership codes.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-STL-01", "naupa_ii.pdf"
ROW = r"([0-9]+(?:\([a-z]\))?(?:\(\d\))?) ([A-Z][A-Z0-9-]+) (\d+) (\d+)-(\d+) ([NC]) ([MRO])"
# (record, TR-CODE, title on the page, first PDF page, last PDF page)
RECORDS = [
	("holder", "1", "Holder Record Format", 19, 20),
	("property", "2", "PROPERTY Record", 20, 22),
	("summary", "9", "Summary Record Format", 24, 24),
]
RECORD_LENGTH = 625
# The codes the app reports (each must be on its page with this text)
PROPERTY_TYPES = {
	"CK13": "Vendor Checks",
	"MS01": "Wages, Payroll, Salary",
	"MS05": "Customer Overpayments",
	"MS09": "Credit Balance -- Accounts Receivable",
	"CK12": "Credit Checks or Memos",
}
RELATIONSHIP = {"SO": "Sole Owner"}
OWNERSHIP = {"OT": "All Owners except Aggregate or Unknown", "AP": "Aggregate Property"}


def record_fields(record: str, tr_code: str, first: int, last: int) -> list:
	"""The fields of a record: the rows from the TR-CODE row of the record to its last FILLER."""
	rows = []
	for page in range(first, last + 1):
		rows += re.findall(ROW, pdf_page(SOURCE, NAME, page))
	starts = [
		i
		for i, r in enumerate(rows)
		if r[1] == "TR-CODE" and (record == "holder" or rows[i + 1][1] != "HOLDER-TAXID")
	]
	for i in starts:
		block = []
		for r in rows[i:]:
			if block and r[1] == "TR-CODE":
				break
			block.append(r)
		if record == "holder" and block[1][1] == "HOLDER-TAXID":
			break
		if (
			record == "property"
			and block[1][1] == "PROP-SEQUENCE-NUMBER"
			and block[2][1] == "PROP-OWNER-TYPE"
		):
			break
		if record == "summary" and block[1][1] == "SUMM-NBR-OF-RECORDS":
			break
	else:
		raise SystemExit(f"{SOURCE}: no {record} record layout on pages {first} to {last}")
	fields, at = [], 1
	for number, field, length, start, end, kind, cls in block:
		length, start, end = int(length), int(start), int(end)
		if start != at or end - start + 1 != length:
			raise SystemExit(f"{SOURCE}: {record} field {field} is at {start}-{end}, {at} expected")
		fields.append(
			{"number": number, "field": field, "start": start, "length": length, "type": kind, "class": cls}
		)
		at = end + 1
	if at != RECORD_LENGTH + 1:
		raise SystemExit(f"{SOURCE}: the {record} record ends at {at - 1}, not {RECORD_LENGTH}")
	if fields[0]["field"] != "TR-CODE":
		raise SystemExit(f"{SOURCE}: the {record} record does not start with TR-CODE")
	return fields


def codes(page: int, wanted: dict) -> list:
	text = pdf_page(SOURCE, NAME, page)
	return [
		{"code": code, "meaning": require(text, f"{code} {meaning}", SOURCE)[len(code) + 1 :]}
		for code, meaning in wanted.items()
	]


def main():
	text = pdf_page(SOURCE, NAME, 3)
	require(text, "The records are based upon a 625-byte record layout developed by NAUPA.", SOURCE)
	rules = pdf_page(SOURCE, NAME, 2)
	numeric = require(
		rules,
		"All numeric fields (type code N) must be right-justified, zero filled, with decimal points assumed.",
		SOURCE,
	)
	character = require(
		rules, "All character fields (type code C) must be left-justified, space filled.", SOURCE
	)
	separator = require(
		rules, "Each record will be separated by a Carriage-Return and Line-Feed (CR/LF).", SOURCE
	)
	records = []
	for record, tr_code, title, first, last in RECORDS:
		require(
			pdf_page(SOURCE, NAME, first if record != "property" else 20),
			title if record != "property" else "PROP-SEQUENCE-NUMBER",
			SOURCE,
		)
		records.append(
			{
				"record": record,
				"tr_code": tr_code,
				"length": RECORD_LENGTH,
				"fields": record_fields(record, tr_code, first, last),
				"source": f"{SOURCE} {NAME} pages {first} to {last}: {title}",
			}
		)
	write(
		os.path.join("data", "naupa_ii.json"),
		{
			**header(SOURCE),
			"tables": {
				"records": records,
				"rules": [
					{"rule": "numeric", "text": numeric, "source": f"{SOURCE} {NAME} page 2: Standards"},
					{"rule": "character", "text": character, "source": f"{SOURCE} {NAME} page 2: Standards"},
					{
						"rule": "separator",
						"text": separator,
						"value": "\r\n",
						"source": f"{SOURCE} {NAME} page 2: Standards",
					},
				],
				"property_types": [
					{**row, "source": f"{SOURCE} {NAME} page 17: Property Type Codes"}
					for row in codes(17, PROPERTY_TYPES)
				],
				"relationship_codes": [
					{**row, "source": f"{SOURCE} {NAME} page 16: Relationship Codes"}
					for row in codes(16, RELATIONSHIP)
				],
				"ownership_codes": [
					{**row, "source": f"{SOURCE} {NAME} page 18: Ownership Codes"}
					for row in codes(18, OWNERSHIP)
				],
			},
		},
	)


if __name__ == "__main__":
	main()
