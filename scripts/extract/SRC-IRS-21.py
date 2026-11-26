"""Publication 2108: the bulk TIN Matching file and its result codes -> data/tin_matching.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE = "SRC-IRS-21"


def main():
	codes_page = pdf_page(SOURCE, "p2108.pdf", 10)
	codes = re.findall(r"'(\d)' - (.+?)(?= '\d' -| Federal Agency| 10\.|$)", codes_page)
	if [c for c, _ in codes] != [str(n) for n in range(9)]:
		raise SystemExit(f"{SOURCE}: expected the result codes 0 to 8, found {[c for c, _ in codes]}")
	bulk = pdf_page(SOURCE, "p2108.pdf", 12)
	for quote in (
		"TIN Type (1 = EIN, 2 = SSN, 3 = Unknown)",
		"TIN (9 digits Taxpayer Identification Number)",
		"Name * (up to 40 characters)",
		"up to 20 Alpha/numeric",
		"A semi-colon (;) will be the delimiter between fields.",
		"with up to 100,000 TIN/Name combinations",
		"Hyphens and ampersands will be accepted.",
	):
		require(bulk, quote, SOURCE)
	names = pdf_page(SOURCE, "p2108.pdf", 13)
	require(names, "When naming your .txt file, do not use special characters in the file name.", SOURCE)
	src = f"{SOURCE} p2108.pdf page 12 question 16"
	write(
		os.path.join("data", "tin_matching.json"),
		{
			**header(SOURCE),
			"rows": [
				{
					"code": int(c),
					"meaning": text.strip().rstrip("."),
					"source": f"{SOURCE} p2108.pdf page 10 question 9",
				}
				for c, text in codes
			],
			"tables": {
				"bulk_file": [
					{
						"delimiter": ";",
						"tin_types": {"EIN": 1, "SSN": 2, "Unknown": 3},
						"tin_digits": 9,
						"name_length": 40,
						"account_length": 20,
						"max_records": 100000,
						"name_characters": "letters, digits, spaces, hyphens and ampersands",
						"file_name": "no special characters; only the dot of the .txt extension (page 13 question 18)",
						"source": src,
					}
				]
			},
		},
	)


if __name__ == "__main__":
	main()
