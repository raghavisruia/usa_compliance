"""IRS "How EINs are assigned and valid EIN prefixes" -> data/ein_prefixes.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import html_text, read_text, require, write

SOURCE = "SRC-IRS-92"


def main():
	text = html_text(read_text(SOURCE, "how-eins-are-assigned-and-valid-ein-prefixes.html"))
	head = require(text, "IRS campus or other location Valid EIN prefixes", SOURCE)
	table = text[text.index(head) + len(head) : text.index(" Related ", text.index(head))]
	locations = {}
	for name, numbers in re.findall(r"([A-Z][A-Za-z ()]+?) ((?:\d{2}(?:, )?)+)", table):
		for prefix in re.findall(r"\d{2}", numbers):
			locations.setdefault(prefix, []).append(name.strip())
	if len(locations) < 80:
		raise SystemExit(f"{SOURCE}: only {len(locations)} prefixes found; check the table")
	rows = [
		{"prefix": prefix, "locations": locations[prefix], "source": f"{SOURCE} table Valid EIN prefixes"}
		for prefix in sorted(locations)
	]
	write(
		os.path.join("data", "ein_prefixes.json"),
		{
			"$comment": "Built by scripts/extract/SRC-IRS-92.py. Do not edit.",
			"extractor": "scripts/extract/SRC-IRS-92.py",
			"rows": rows,
		},
	)


if __name__ == "__main__":
	main()
