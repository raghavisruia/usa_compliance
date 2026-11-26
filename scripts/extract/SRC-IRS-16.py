"""Publication 5718 (Rev. 11-2026), IRIS A2A: table 9-1, the states participating in CF/SF ->
data/cfsf_states.json. DEC-042: the app uses this table (the newest IRS document); Pub 5717 leaves
out Missouri, so Missouri carries a note. The state codes come from the stored USPS page
(SRC-STL-04) through its extractor."""

import importlib.util
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE = "SRC-IRS-16"


def usps_state_names() -> list[tuple[str, str]]:
	path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "SRC-STL-04.py")
	spec = importlib.util.spec_from_file_location("src_stl_04", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module.state_names()


def main():
	text = pdf_page(SOURCE, "p5718.pdf", 65)
	require(text, "Table 9-1 States Participating in CF/SF", SOURCE)
	codes = dict(usps_state_names())
	table = text[text.index("Table 9-1 States Participating in CF/SF") :]
	found = []
	# Longer names first; a matched name is blanked out, so "Virginia" never matches "West Virginia".
	for name in sorted(codes, key=len, reverse=True):
		pattern = rf"\b{re.escape(name)}\b"
		if re.search(pattern, table):
			found.append(name)
			table = re.sub(pattern, " ", table)
	rows = []
	for name in sorted(found):
		row = {"state": codes[name], "name": name, "source": f"{SOURCE} p5718.pdf page 65 table 9-1"}
		if name == "Missouri":
			row["note"] = "Pub 5717 (Rev. 9-2026) leaves it out: confirm with the state (DEC-042)"
		rows.append(row)
	if len(rows) < 30:
		raise SystemExit(f"{SOURCE}: expected the CF/SF states, found {len(rows)}")
	write(os.path.join("data", "cfsf_states.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
