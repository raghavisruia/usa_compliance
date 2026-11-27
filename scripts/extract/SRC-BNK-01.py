"""Nacha ACH Guide for Developers (factual excerpt) -> data/nacha_layout.json (ACH-02, ACH-03, ACH-05).

The stored excerpt lists the file rules, the transaction and service class codes, and the fields of
each record: number, name, positions, length, required, content. This extractor keeps each field as
data (start, length, kind, constant), so the NACHA generator holds no position in code:
- kind N: numeric, right-justified, zero-filled; AN: alphanumeric, left-justified, space-filled; the
  routing field "bnnnnnnnnn" of the file header is RB: right-justified, space-filled (a blank and
  9 digits). A reserved field is blank.
- a field whose content is only digits ("094", "10", "05") is a constant of the record.
The extractor stops when a record does not cover positions 1 to the record length exactly once.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, read_text, require, write

SOURCE = "SRC-BNK-01"
FILE = "ach-file-layout.txt"
TAG = f"{SOURCE} {FILE}"

# Section title of the excerpt -> record key of the generator
RECORDS = {
	"file header record (type 1)": "file_header",
	"file control record (type 9)": "file_control",
	"batch header record (type 5, except IAT)": "batch_header",
	"batch control record (type 8, except IAT)": "batch_control",
	"PPD and CCD entry detail record (type 6)": "entry",
	"WEB and TEL entry detail record (type 6)": "entry_web",
	"PPD, CCD and WEB addenda record (type 7)": "addenda",
}
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def sections(text):
	"""{title: [lines]} of the "== <kind>: <title>" sections."""
	out, current = {}, None
	for line in text.splitlines():
		m = re.match(r"== (?:overview|details): (.+)$", line)
		if m:
			current = m.group(1).strip()
			out[current] = []
		elif current and line.strip():
			out[current].append(line)
	return out


def key_of(name):
	return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def kind_of(content):
	content = content.strip()
	if content.startswith("bnnnnnnnnn"):
		return "RB"
	if content.startswith(("alphanumeric", "A-Z")):
		return "AN"
	if content.startswith("blank"):
		return "AN"
	return "N"


def field_rows(record, title, lines, record_length):
	rows, covered = [], []
	for line in lines:
		if line.startswith("#"):
			continue
		number, name, positions, length, required, content = (line.split("\t") + [""] * 6)[:6]
		start, _sep, end = positions.partition("-")
		start, end, length = int(start), int(end or start), int(length)
		if end - start + 1 != length:
			raise SystemExit(f"{SOURCE}: {title} field {number}: positions {positions} and length {length}")
		covered += list(range(start, end + 1))
		row = {
			"record": record,
			"field": key_of(name),
			"name": name,
			"start": start,
			"length": length,
			"kind": kind_of(content),
			"required": required,
			"content": content,
			"source": f"{TAG} details: {title} field {number}",
		}
		if re.fullmatch(r"\d+", content.strip()):
			row["constant"] = content.strip()
		rows.append(row)
	if sorted(covered) != list(range(1, record_length + 1)):
		raise SystemExit(f"{SOURCE}: {title} does not cover positions 1 to {record_length} once")
	return rows


def main():
	text = read_text(SOURCE, FILE)
	parts = sections(text)
	rules = dict(line.split("\t", 1) for line in parts["file rules"])
	record_length = int(rules["record_length"])
	blocking_factor = int(rules["blocking_factor"])
	lead = require(rules["prenote_lead"], "recommended at least three business days", SOURCE)
	tag_rules = f"{TAG} overview: file rules"
	rule_rows = [
		{"key": "record_length", "value": record_length, "source": f"{tag_rules} record_length"},
		{"key": "blocking_factor", "value": blocking_factor, "source": f"{tag_rules} blocking_factor"},
		{
			"key": "padding_character",
			"value": "9",
			"text": rules["padding"],
			"source": f"{tag_rules} padding",
		},
		{
			"key": "prenote_lead_business_days",
			"value": WORDS[lead.split()[3]],
			"text": rules["prenote_lead"],
			"source": f"{tag_rules} prenote_lead",
		},
	]
	require(rules["padding"], "lines of 9s until the line count is a multiple of 10", SOURCE)
	require(rules["alphanumeric"], "left-justified, padded with spaces on the right", SOURCE)
	require(rules["numeric"], "right-justified, padded with zeros on the left", SOURCE)

	codes = []
	for line in parts["transaction codes (entry detail positions 02-03)"]:
		code, meaning = line.split("\t")
		account_type, direction = meaning.split()[:2]
		codes.append(
			{
				"code": code,
				"account_type": account_type.capitalize(),
				"direction": direction,
				"prenote": "prenote" in meaning,
				"source": f"{TAG} overview: transaction codes {code}",
			}
		)
	service = [
		{
			"code": code,
			"kind": meaning,
			"source": f"{TAG} overview: service class codes {code}",
		}
		for code, meaning in (
			line.split("\t")
			for line in parts["service class codes (batch header and control positions 02-04)"]
		)
	]
	fields = []
	for title, record in RECORDS.items():
		fields += field_rows(record, title, parts[title], record_length)
	sec = []
	for line in parts["SEC codes used by the app"]:
		code, meaning = line.split("\t")
		sec.append({"code": code, "text": meaning, "source": f"{TAG} details: SEC codes {code}"})

	write(
		os.path.join("data", "nacha_layout.json"),
		{
			**header(SOURCE),
			"tables": {
				"rules": rule_rows,
				"transaction_codes": codes,
				"service_class_codes": service,
				"sec_codes": sec,
				"fields": fields,
			},
		},
	)


if __name__ == "__main__":
	main()
