"""Public Positive Pay specifications of three banks -> data/positive_pay_presets.json (PP-02).

Only the specifications that the banks publish (SRC-BNK-11) give presets; the presets of other banks
wait for owner step X1. Each preset row and each field row cites the page it comes from.
- Huntington: the delimited issue file of its sample definitions (page 2): seven fields in order,
  amount $$$$$$$.CC, date MMDDYY, issue type IS or CN; no trailer (page 1).
- Synovus: a mapping profile that the client defines (pages 4 to 7). The preset maps the required
  fields (check number, amount, issued date) and the optional account number, payee and record
  type in a delimited file with column names in the first row; the item codes are the client's
  choice (DEC-073).
- First Horizon: the standard bank-defined fixed-width layout (page 25), positions read from the
  table of the page. Its "Issue/Void Date" is the date of the issue or of the void (page 19), so a
  void record carries the void date.
- Truist: the standard fixed-width check issues file (page 1), positions read from the table of the
  page; record code C or V, amount with two implied decimals, date MMDDYY (DEC-210).
- First Citizens: the Commercial Advantage input CSV for check issues and voids (page 27): bank code,
  ABA, account, record indicator I or V, amount, issue date MMDDYYYY, check number, payee. The page
  gives no amount format; the CSVs of the same document carry the decimal point (page 14 "Validated
  to two decimal places", sample 10100.97), so the amount has one (DEC-210).
The extractor stops when a quoted fact is no longer in the source.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-BNK-11"
HUNTINGTON = "huntington-check-positive-pay.pdf"
SYNOVUS = "synovus-positive-pay-mapping.pdf"
FIRST_HORIZON = "firsthorizon-check-positive-pay.pdf"
TRUIST = "truist-positive-pay-input.pdf"
FIRST_CITIZENS = "firstcitizens-payment-automation-mapping.pdf"


def tag(file, where):
	return f"{SOURCE} {file} {where}"


def huntington():
	page1 = poppler_page(SOURCE, HUNTINGTON, 1)
	page2 = poppler_page(SOURCE, HUNTINGTON, 2)
	require(page1, "There cannot be any trailer or total records at the bottom.", SOURCE)
	require(page1, "IS (Issue), CN (Void)", SOURCE)
	require(page2, "Check Amount 2 Numeric Check amount $$$$$$$.CC (used in this sample)", SOURCE)
	require(page2, "MMDDYY (used in this sample)", SOURCE)
	require(page2, "Issue Type 7 Alphanumeric", SOURCE)
	require(page2, "IS = Issued Check CN = Void / Cancel", SOURCE)
	where = tag(HUNTINGTON, "p.2 Delimited Issue File Upload SAMPLE Definitions")
	preset = {
		"preset": "huntington_delimited",
		"title": "Huntington, delimited",
		"bank": "Huntington",
		"layout": "Delimited",
		"delimiter": ",",
		"header_row": 0,
		"issue_code": "IS",
		"void_code": "CN",
		"codes_source": tag(HUNTINGTON, "p.2 Issue Type: IS = Issued Check CN = Void / Cancel (bank-set)"),
		"date_format": "MMDDYY",
		"amount_format": "Decimal",
		"void_record_date": "Issue date",
		"source": where,
	}
	# (field number, app field, name, the words of the source table that name it)
	order = [
		(1, "account_number", "Account Number", "Account HNB Account"),
		(2, "amount", "Check Amount", "Check Amount 2 Numeric"),
		(3, "check_number", "Serial Number", "Serial Number Issue Date 3 4"),
		(4, "issue_date", "Issue Date", "Serial Number Issue Date 3 4"),
		(5, "payee", "Payee", "Payee* 5 Alphanumeric"),
		(6, "memo", "Additional Data", "Additional Data 6 Alphanumeric"),
		(7, "record_type", "Issue Type", "Issue Type 7 Alphanumeric"),
	]
	for _number, _field, _name, words in order:
		require(page2, words, SOURCE)
	# The maximum lengths the page states: serial number and payee
	require(page2, "Maximum number of digits = 10", SOURCE)
	require(page2, "Maximum number of characters = 80", SOURCE)
	lengths = {
		"check_number": (10, "Serial Number: Maximum number of digits = 10"),
		"payee": (80, "Payee: Maximum number of characters = 80"),
	}
	fields = []
	for number, field, name, _words in order:
		row = {
			"preset": preset["preset"],
			"idx": number,
			"field": field,
			"title": name,
			"source": f"{where} field {number}",
		}
		if field in lengths:
			row["length"] = lengths[field][0]
			row["source"] += f"; {lengths[field][1]}"
		fields.append(row)
	return preset, fields


def synovus():
	page4 = poppler_page(SOURCE, SYNOVUS, 4)
	page5 = poppler_page(SOURCE, SYNOVUS, 5)
	page6 = poppler_page(SOURCE, SYNOVUS, 6)
	page7 = poppler_page(SOURCE, SYNOVUS, 7)
	require(page4, "Note: Delimited or Excel formats are preferred.", SOURCE)
	require(page5, "First Row Contains Column Names", SOURCE)
	require(page5, "Do Not Require File Totals", SOURCE)
	require(page6, "Required Fields (Check Number, Amount, Issued Date)", SOURCE)
	require(page6, "Special Date Type—only required for dates that do not contain separators", SOURCE)
	require(page7, "Issued Item Code—enter the relevant code for any issued items.", SOURCE)
	require(page7, "Void Item Code—enter the relevant code for any voided items.", SOURCE)
	where = tag(SYNOVUS, "p.5-7 Delimited and Excel Formats")
	preset = {
		"preset": "synovus_delimited",
		"title": "Synovus, delimited",
		"bank": "Synovus",
		"layout": "Delimited",
		"delimiter": ",",
		"header_row": 1,
		"issue_code": "I",
		"void_code": "V",
		# Synovus sets no codes: the client enters its own in the mapping screen (page 7)
		"codes_source": "app choice (client maps the file): "
		+ tag(SYNOVUS, "p.7 Issued Item Code and Void Item Code are entered by the client"),
		"date_format": "MM/DD/YYYY",
		"amount_format": "Decimal",
		"void_record_date": "Issue date",
		"source": where,
	}
	order = [
		("account_number", "Account Number", "p.6 Optional Fields"),
		("check_number", "Check Number", "p.6 Required Fields"),
		("amount", "Amount", "p.6 Required Fields"),
		("issue_date", "Issued Date", "p.6 Required Fields"),
		("payee", "Issued Payee", "p.6 Optional Fields"),
		(
			"record_type",
			"Record Type",
			"p.7 Record Type; the codes I and V are an app choice (client maps the file)",
		),
	]
	fields = [
		{
			"preset": preset["preset"],
			"idx": idx,
			"field": field,
			"title": name,
			"source": tag(SYNOVUS, where_in),
		}
		for idx, (field, name, where_in) in enumerate(order, 1)
	]
	return preset, fields


# First Horizon page 25: (name in the source, app field, alignment and fill)
FIRST_HORIZON_FIELDS = [
	("Bank Code", "bank_code", "Left", "Space"),
	("ABA", "routing_number", "Right", "Zero"),
	("Account Number", "account_number", "Left", "Space"),
	("Issue/ Void Indicator", "record_type", "Left", "Space"),
	("Check Amount", "amount", "Right", "Zero"),
	("Issue/Void Date", "issue_date", "Left", "Space"),
	("Check Number", "check_number", "Right", "Zero"),
	("Issue Payee Name", "payee", "Left", "Space"),
]


def first_horizon():
	layout = poppler_page(SOURCE, FIRST_HORIZON, 25, layout=True)
	text = poppler_page(SOURCE, FIRST_HORIZON, 25)
	require(text, "The following tables show the standard bank-defined file layouts", SOURCE)
	require(text, '"V" for void /"I" for issue', SOURCE)
	require(text, "Zero filled, right justified, implied decimal point", SOURCE)
	require(text, "Date MMDDYYYY", SOURCE)
	page19 = poppler_page(SOURCE, FIRST_HORIZON, 19)
	require(page19, "Date - Date of the issue or void", SOURCE)
	fixed = layout.split("Comma-delimited Format")[0]
	where = tag(FIRST_HORIZON, "p.25 Fixed-width Format")
	preset = {
		"preset": "first_horizon_fixed",
		"title": "First Horizon, fixed width",
		"bank": "First Horizon",
		"layout": "Fixed width",
		"delimiter": "",
		"header_row": 0,
		"issue_code": "I",
		"void_code": "V",
		"codes_source": tag(
			FIRST_HORIZON, 'p.25 Issue/Void Indicator: "V" for void /"I" for issue (bank-set)'
		),
		"date_format": "MMDDYYYY",
		"amount_format": "Implied decimal",
		"void_record_date": "Void date",
		"void_record_date_source": tag(FIRST_HORIZON, "p.19 Date - Date of the issue or void"),
		"source": where,
	}
	fields, end = [], 0
	for idx, (name, field, align, pad) in enumerate(FIRST_HORIZON_FIELDS, 1):
		# A name may wrap to the next line ("Issue/ Void" then "Indicator"): match its first line
		first_line = name.split(" Indicator")[0]
		m = re.search(re.escape(first_line) + r"\s+(\d+)\s+(\d+)\s+(\d+)", fixed)
		if not m:
			raise SystemExit(f"{SOURCE}: {FIRST_HORIZON} page 25 has no positions for {name!r}")
		start, stop, length = (int(g) for g in m.groups())
		if stop - start + 1 != length or start != end + 1:
			raise SystemExit(f"{SOURCE}: {FIRST_HORIZON} page 25: {name} {start}-{stop} ({length})")
		end = stop
		fields.append(
			{
				"preset": preset["preset"],
				"idx": idx,
				"field": field,
				"title": name.replace("/ ", "/"),
				"start": start,
				"length": length,
				"align": align,
				"pad": pad,
				"source": f"{where} {name.replace('/ ', '/')}",
			}
		)
	return preset, fields


# Truist page 1: (name in the source, app field, alignment and fill)
TRUIST_FIELDS = [
	("Record Code", "record_type", "Left", "Space"),
	("Account Number", "account_number", "Right", "Zero"),
	("Check Number", "check_number", "Right", "Zero"),
	("Amount", "amount", "Right", "Zero"),
	("Date", "issue_date", "Right", "Zero"),
	("Payee Data", "payee", "Left", "Space"),
]


def truist():
	page1 = poppler_page(SOURCE, TRUIST, 1)
	page2 = poppler_page(SOURCE, TRUIST, 2)
	require(
		page1, "Standard File Format (fixed) You can combine multiple accounts into one input file.", SOURCE
	)
	require(page1, "Contains one of two values: C (Check) or V (Void)", SOURCE)
	require(page1, "Amount 10 Numeric Format: $$$$$$$$cc", SOURCE)
	require(page1, "Date 06 Numeric Format: MMDDYY", SOURCE)
	require(page2, "Numeric fields must be right justified with leading zeros.", SOURCE)
	require(page2, "Alphanumeric fields must be left justified and space (blank) filled.", SOURCE)
	require(page2, "Amount field cannot accept a decimal symbol (two decimals are implied)", SOURCE)
	where = tag(TRUIST, "p.1 Standard File Format (fixed)")
	preset = {
		"preset": "truist_fixed",
		"title": "Truist, fixed width",
		"bank": "Truist",
		"layout": "Fixed width",
		"delimiter": "",
		"header_row": 0,
		"issue_code": "C",
		"void_code": "V",
		"codes_source": tag(TRUIST, "p.1 Record Code: C (Check) or V (Void) (bank-set)"),
		"date_format": "MMDDYY",
		"amount_format": "Implied decimal",
		# The page names one "Date" for both records and says nothing of a void date (DEC-210)
		"void_record_date": "Issue date",
		"source": where,
	}
	table = page1.split("Standard File Format (fixed)")[1]
	fields, end = [], 0
	for idx, (name, field, align, pad) in enumerate(TRUIST_FIELDS, 1):
		m = re.search(rf"{idx} (\d+)-(\d+) {re.escape(name)} (\d+) ", table)
		if not m:
			raise SystemExit(f"{SOURCE}: {TRUIST} page 1 has no positions for {name!r}")
		start, stop, length = (int(g) for g in m.groups())
		if stop - start + 1 != length or start != end + 1:
			raise SystemExit(f"{SOURCE}: {TRUIST} page 1: {name} {start}-{stop} ({length})")
		end = stop
		fields.append(
			{
				"preset": preset["preset"],
				"idx": idx,
				"field": field,
				"title": name,
				"start": start,
				"length": length,
				"align": align,
				"pad": pad,
				"source": f"{where} field {idx} {name}",
			}
		)
	return preset, fields


# First Citizens page 27: (name in the source, app field, maximum length in the source)
FIRST_CITIZENS_FIELDS = [
	("Bank Code", "bank_code", 8),
	("ABA", "routing_number", 9),
	("Account Number", "account_number", 34),
	("Record Indicator", "record_type", 1),
	("Check Amount", "amount", 11),
	("Issue Date", "issue_date", 8),
	("Check Number", "check_number", 10),
	("Payee Name", "payee", 80),
]


def first_citizens():
	page27 = poppler_page(SOURCE, FIRST_CITIZENS, 27)
	page14 = poppler_page(SOURCE, FIRST_CITIZENS, 14)
	require(poppler_page(SOURCE, FIRST_CITIZENS, 1), "Published 04/01/2025", SOURCE)
	require(page27, "Check Issue / Void Mapping for Positive Pay", SOURCE)
	require(page27, "There is no fixed width equivalent. Input CSV Specifications", SOURCE)
	require(page27, "I: Issue. V: Void. MMDDYYYY.", SOURCE)
	require(page14, "Validated to two decimal places.", SOURCE)
	require(page14, "10100.97", SOURCE)
	where = tag(FIRST_CITIZENS, "p.27 Positive Pay Input CSV Specifications")
	preset = {
		"preset": "first_citizens_csv",
		"title": "First Citizens, CSV",
		"bank": "First Citizens",
		"layout": "Delimited",
		"delimiter": ",",
		"header_row": 0,
		"issue_code": "I",
		"void_code": "V",
		"codes_source": tag(FIRST_CITIZENS, "p.27 Record Indicator: I: Issue. V: Void. (bank-set)"),
		"date_format": "MMDDYYYY",
		"amount_format": "Decimal",
		"amount_format_source": tag(
			FIRST_CITIZENS, "p.14 Amount 10100.97, Validated to two decimal places (the CSVs of the document)"
		),
		"void_record_date": "Issue date",
		# Page 27 marks each of the eight fields Mandatory: a record with one of them empty is refused
		"required_fields": [field for _name, field, _length in FIRST_CITIZENS_FIELDS],
		"source": where,
	}
	fields = []
	for idx, (name, field, length) in enumerate(FIRST_CITIZENS_FIELDS, 1):
		require(page27, f"{idx} {name} {length} Mandatory", SOURCE)
		fields.append(
			{
				"preset": preset["preset"],
				"idx": idx,
				"field": field,
				"title": name,
				"length": length,
				"source": f"{where} field {idx} {name} {length}",
			}
		)
	return preset, fields


def main():
	presets, fields = [], []
	for make in (huntington, synovus, first_horizon, truist, first_citizens):
		preset, rows = make()
		presets.append(preset)
		fields += rows
	write(
		os.path.join("data", "positive_pay_presets.json"),
		{**header(SOURCE), "tables": {"presets": presets, "fields": fields}},
	)


if __name__ == "__main__":
	main()
