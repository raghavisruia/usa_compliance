"""Form 945 (2026): the line of backup withholding -> data/form_945.json."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-IRS-07"


def main():
	text = poppler_page(SOURCE, "f945.pdf", 1)
	require(text, "2 Backup withholding", SOURCE)
	require(text, "3 Total taxes. Add lines 1 and 2", SOURCE)
	write(
		os.path.join("data", "form_945.json"),
		{
			**header(SOURCE),
			"rows": [
				{"line": "2", "label": "Backup withholding", "source": f"{SOURCE} f945.pdf page 1 line 2"},
				{
					"line": "3",
					"label": "Total taxes. Add lines 1 and 2",
					"source": f"{SOURCE} f945.pdf page 1 line 3",
				},
			],
		},
	)


if __name__ == "__main__":
	main()
