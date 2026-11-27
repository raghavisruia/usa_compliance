"""Nacha return and change codes -> data/nacha_return_codes.json (BNK-04).

Source SRC-BNK-05: the free Nacha guide "ISO 20022 mapping guide: camt.053 for ACH returns"
(2023-08-09). Its section 4, Table 1, maps each Nacha Return Code (R01 to R85) to an ISO code;
section 5, Table 1, maps each Nacha Change Code (C01 to C69). Read: the code and the Nacha name of
each row; for the change codes C01, C02 and C03, where the corrected data stands in the
Corrected Data field (C01: account number in positions 1 to 17; C02: routing number in positions
1 to 9; C03: routing number in 1 to 9 and account number in 13 to 29). The full code list with
its rules is in the paid Nacha Operating Rules (SRC-BNK-02); this guide is the free source.
The extractor stops when a quoted fact is no longer in the source.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, poppler_page, require, write

SOURCE = "SRC-BNK-05"
NAME = "nacha-iso20022-camt053-returns-guide.pdf"
RETURN_PAGES = range(55, 64)
CHANGE_PAGES = range(64, 66)
# Section 3: the return addenda (type 99) and the change addenda (type 98) of CCD, PPD and CTX
RETURN_ADDENDA_PAGES = (48, 49)
CHANGE_ADDENDA_PAGES = (50, 51)
# (key, the words of the field name in its row, length, positions)
RETURN_ADDENDA = [
	("addenda_type_code", "Addenda Type Code", 2, (2, 3)),
	("return_reason_code", "Return Reason Code", 3, (4, 6)),
	("original_entry_trace_number", "Original Entry Trace Number", 15, (7, 21)),
	("date_of_death", "Date of Death", 6, (22, 27)),
	("original_receiving_dfi", "Original Receiving DFI", 8, (28, 35)),
	("addenda_information", "Addenda Information", 44, (36, 79)),
	("trace_number", "Trace Number", 15, (80, 94)),
]
CHANGE_ADDENDA = [
	("addenda_type_code", "Addenda Type Code", 2, (2, 3)),
	("change_code", "Change Code", 3, (4, 6)),
	("original_entry_trace_number", "Original Entry Trace Number", 15, (7, 21)),
	("original_receiving_dfi", "Original Receiving DFI", 8, (28, 35)),
	("corrected_data", "Corrected Data", 29, (36, 64)),
	("trace_number", "Trace Number", 15, (80, 94)),
]


def addenda_layout(pages, fields, type_code, title):
	text = "\n".join(poppler_page(SOURCE, NAME, page, layout=True) for page in pages)
	require(re.sub(r"\s+", " ", text), f'Code identifying the Addenda type is "{type_code}"', SOURCE)
	rows = []
	for key, name, length, (start, end) in fields:
		# The row: the field name (it may wrap to the line above), its length and its positions
		pattern = rf"{re.escape(name.split()[-1])}\s+{length}\s+{start:02d}-{end:02d}\s"
		if not re.search(pattern, text) and not re.search(rf"\s{length}\s+{start:02d}-{end:02d}\s", text):
			raise SystemExit(f"{SOURCE}: the {title} no longer has {name} {length} {start:02d}-{end:02d}")
		require(re.sub(r"\s+", " ", text), name.split()[0], SOURCE)
		rows.append(
			{
				"field": key,
				"title": name,
				"length": length,
				"start": start,
				"end": end,
				"source": f"{SOURCE} {title} {name}",
			}
		)
	return rows


# A code may carry a footnote digit ("R371" is R37 with note 1)
CODE_ROW = re.compile(r"^\s{1,6}([RC]\d{2})\d?(\s|$)")
# Lines of the table head, the page foot and the notes: no part of a row
NOT_A_ROW = (
	"Nacha Name",
	"Description",
	"NOTE:",
	"ISO Code mapped",
	"Entries currently",
	"Invalid entries",
	"\u00a9",
	"Table 1",
)


def segments(line: str):
	"""(start column, text) of each run of text separated by two spaces or more."""
	return [(m.start(), m.group().strip()) for m in re.finditer(r"\S(?:.*?\S)?(?=\s{2,}|$)", line)]


def rows(pages, prefix):
	"""Each row of a code table: its code, its Nacha name and the text of its middle column. A
	name runs over lines next to each other; such a run belongs to the code row that it holds (the
	name of a row may start a line above its code)."""
	lines = []
	started = False
	for page in pages:
		for line in poppler_page(SOURCE, NAME, page, layout=True).splitlines():
			# The table starts after its title; the text before it is no row
			if not started:
				started = "Table 1" in line
				continue
			if any(word in line for word in NOT_A_ROW) or re.match(r"^\s*(Nacha|Code|Codes)\s*$", line):
				line = ""
			lines.append(line)
	parsed = []
	for line in lines:
		match = CODE_ROW.match(line)
		code = match.group(1) if match and match.group(1).startswith(prefix) else None
		names, texts = [], []
		for column, part in segments(line):
			part = re.sub(r"^[RC]\d{2}\d?$", "", part).strip()
			if not part or part in ("Nacha", "Code", "Codes", "ISO"):
				continue
			if 8 <= column < 30:
				names.append(part)
			elif 30 <= column < 76:
				texts.append(part)
		parsed.append((code, names, texts))
	found, run, run_code, texts = [], [], None, []

	def close():
		if run_code:
			found.append(
				{
					"code": run_code,
					"name": re.sub(r"\s+", " ", " ".join(run)).strip(),
					"text": " ".join(texts),
				}
			)

	for code, names, line_texts in parsed:
		if code and run_code:
			# The next code starts: the run so far is the first code's
			close()
			run, texts, run_code = [], [], None
		if run_code and not names and not code and line_texts:
			# After its code row, a line with no name ends the name of the row
			texts += line_texts
			close()
			run, texts, run_code = [], [], None
			continue
		if not run_code and not code and not names and line_texts:
			# Before a code row, a line with no name: the name of the next row starts later
			run, texts = [], []
			continue
		run += names
		texts += line_texts
		run_code = run_code or code
	close()
	return found


def name_words(pages, prefix) -> dict:
	"""The words of the name column near each code row (from the row before to the row after)."""
	lines = [l for page in pages for l in poppler_page(SOURCE, NAME, page, layout=True).splitlines()]
	marks = [
		(i, m.group(1))
		for i, l in enumerate(lines)
		if (m := CODE_ROW.match(l)) and m.group(1).startswith(prefix)
	]
	words, starts = {}, {}
	for n, (i, code) in enumerate(marks):
		# The description of a row starts at the first text of the middle column after the row before
		first = None
		for line in lines[(marks[n - 1][0] + 1) if n else max(i - 6, 0) : i + 1]:
			parts = [part for column, part in segments(line) if 30 <= column < 76]
			names = [part for column, part in segments(line) if 8 <= column < 30]
			if parts and not first and (names or line is lines[i] or True):
				first = parts[0]
		starts[code] = " ".join((first or "").split()[:3])
		start = marks[n - 1][0] if n else max(i - 6, 0)
		end = marks[n + 1][0] if n + 1 < len(marks) else i + 8
		found = set()
		for line in lines[start : end + 1]:
			for column, part in segments(line):
				if 8 <= column < 30:
					found.update(part.split())
		words[code] = found
	return words, starts


def full_names(pages, prefix) -> dict:
	"""The name of each code: the words after the code in the text of the page, as long as they are
	words of the name column next to the code row (the description column follows)."""
	near, starts = name_words(pages, prefix)
	text = " ".join(pdf_page(SOURCE, NAME, page) for page in pages)
	names = {}
	for match in re.finditer(r"\b([RC]\d{2})\d? ", text):
		code = match.group(1)
		if code not in near or code in names:
			continue
		words = []
		rest = text[match.end() :].split()
		for n, word in enumerate(rest):
			pieces = re.split(r"(?<=-)", word)
			if word not in near[code] and not all(p in near[code] for p in pieces):
				break
			if starts.get(code) and " ".join(rest[n : n + 3]).startswith(starts[code]) and words:
				break
			words.append(word)
		# The description may start with the last word of the name ("... Account Account number")
		while len(words) > 1 and words[-1] == words[-2]:
			words.pop()
		if words:
			names[code] = " ".join(words)
	return names


def main():
	require(
		poppler_page(SOURCE, NAME, 55),
		"Mapping of Nacha Return Codes to ISO ExternalStatusReason1 Codes",
		SOURCE,
	)
	require(
		poppler_page(SOURCE, NAME, 64),
		"Mapping of Nacha Change Codes to ISO ExternalStatusReason1 Codes",
		SOURCE,
	)
	return_names, change_names = full_names(RETURN_PAGES, "R"), full_names(CHANGE_PAGES, "C")
	# Section 4: answers to a return, not returns of a payment
	intro = re.sub(r"\s+", " ", poppler_page(SOURCE, NAME, 55))
	require(intro, "Nacha Dishonored Returns (R61-R70)", SOURCE)
	require(intro, "Contested Dishonored Returns (R71-R77)", SOURCE)
	answers = {f"R{n}": "Dishonored" for n in range(61, 71)} | {f"R{n}": "Contested" for n in range(71, 78)}
	returns = [
		{
			"code": r["code"],
			"kind": "Return",
			"name": return_names.get(r["code"]) or r["name"],
			"answer": answers.get(r["code"]),
			"source": f"{SOURCE} section 4 Table 1 {r['code']}",
		}
		for r in rows(RETURN_PAGES, "R")
	]
	for row in returns:
		if not row["answer"]:
			row.pop("answer")
	changes = [
		{
			"code": r["code"],
			"kind": "Change",
			"name": change_names.get(r["code"]) or r["name"],
			"source": f"{SOURCE} section 5 Table 1 {r['code']}",
		}
		for r in rows(CHANGE_PAGES, "C")
	]
	by_code = {r["code"]: r for r in returns + changes}
	for code, name in (
		("R01", "Insufficient funds"),
		("R02", "Account Closed"),
		("R03", "No Account / Unable to Locate Account"),
	):
		if by_code.get(code, {}).get("name") != name:
			raise SystemExit(f"{SOURCE}: {code} is no longer {name!r}: {by_code.get(code)}")
	# Where the corrected data stands (the Corrected Data field of the 98 addenda)
	text = " ".join(
		part
		for page in CHANGE_PAGES
		for line in poppler_page(SOURCE, NAME, page, layout=True).splitlines()
		for column, part in segments(line)
		if 30 <= column < 76
	)
	require(
		text, "Correct DFI Account Number appears in first 17 positions of the Corrected Data Field.", SOURCE
	)
	require(
		text,
		"Correct Routing Number (including Check Digit) appears in the first nine positions of the Corrected Data Field.",
		SOURCE,
	)
	require(
		text, "Correct DFI Account Number appears in the 13th through 29th position of same field", SOURCE
	)
	by_code["C01"]["corrected"] = {"bank_account_no": [1, 17]}
	by_code["C02"]["corrected"] = {"branch_code": [1, 9]}
	by_code["C03"]["corrected"] = {"branch_code": [1, 9], "bank_account_no": [13, 29]}
	if len(by_code) != len(returns) + len(changes):
		raise SystemExit(f"{SOURCE}: a code is in the tables twice")
	addenda = addenda_layout(RETURN_ADDENDA_PAGES, RETURN_ADDENDA, "99", "Return Addenda Record") + [
		{**row, "addenda": "98"}
		for row in addenda_layout(CHANGE_ADDENDA_PAGES, CHANGE_ADDENDA, "98", "COR Addenda Record")
	]
	for row in addenda:
		row.setdefault("addenda", "99")
	write(
		os.path.join("data", "nacha_return_codes.json"),
		{**header(SOURCE), "tables": {"codes": returns + changes, "addenda": addenda}},
	)


if __name__ == "__main__":
	main()
