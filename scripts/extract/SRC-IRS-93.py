"""IRS Publication 1915, "What is an ITIN?": the ITIN ranges -> data/itin_format.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import read_text, require, write

SOURCE = "SRC-IRS-93"


def main():
	text = re.sub(r"\s+", " ", read_text(SOURCE, "p1915.pdf.pages.txt"))
	text = text.replace("“", '"').replace("”", '"')
	require(text, 'nine-digit number beginning with the number "9"', SOURCE)
	m = re.search(r"has a range of numbers from (.+?) for the fourth and fifth digits", text)
	if not m:
		raise SystemExit(f"{SOURCE}: the range sentence is missing")
	pairs = re.findall(r'"(\d{2})" to "(\d{2})"', m.group(1))
	if len(pairs) < 3:
		raise SystemExit(f"{SOURCE}: expected the ITIN ranges, found {pairs}")
	rows = [
		{"from": int(low), "to": int(high), "source": f"{SOURCE} What is an ITIN? (fourth and fifth digits)"}
		for low, high in pairs
	]
	write(
		os.path.join("data", "itin_format.json"),
		{
			"$comment": "Built by scripts/extract/SRC-IRS-93.py. Do not edit.",
			"extractor": "scripts/extract/SRC-IRS-93.py",
			"rows": rows,
		},
	)


if __name__ == "__main__":
	main()
