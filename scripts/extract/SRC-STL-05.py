"""USPS Publication 28: the ZIP Code format -> data/usps_zip_format.json.

Appendix B (SRC-STL-04) gives the Five-Digit ZIP Code, the ZIP+4 Code and its 10 positions;
section 222 (SRC-STL-05) gives the hyphen of the ZIP+4 Code. Thus: 5 digits, or 5 digits, a
hyphen and 4 digits.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import html_text, read_text, require, write

SOURCE = "SRC-STL-05"


def main():
	appendix_b = html_text(read_text("SRC-STL-04", "28apb.htm"))
	section_222 = html_text(read_text(SOURCE, "28c2_007.htm"))
	require(appendix_b, "Five–Digit ZIP Code (or ZIP+4 Code)", "SRC-STL-04")  # noqa: RUF001 (the USPS text has an en dash)
	require(appendix_b, "10 positions for the ZIP+4 Code", "SRC-STL-04")
	require(section_222, "With the exception of the hyphen in the ZIP+4 Code", SOURCE)
	rows = [
		{
			"name": "ZIP Code",
			"pattern": r"^\d{5}$",
			"example": "80202",
			"source": f"{SOURCE} with SRC-STL-04 Appendix B (Five-Digit ZIP Code)",
		},
		{
			"name": "ZIP+4 Code",
			"pattern": r"^\d{5}-\d{4}$",
			"example": "80202-1234",
			"source": f"{SOURCE} section 222 (hyphen); SRC-STL-04 Appendix B (10 positions)",
		},
	]
	write(
		os.path.join("data", "usps_zip_format.json"),
		{
			"$comment": "Built by scripts/extract/SRC-STL-05.py. Do not edit.",
			"extractor": "scripts/extract/SRC-STL-05.py",
			"rows": rows,
		},
	)


if __name__ == "__main__":
	main()
