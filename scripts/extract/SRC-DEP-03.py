"""Form 4797 Part III lines -> data/form_4797.json (FA-08).

Source SRC-DEP-03: Form 4797 (2025), page 2, Part III (gain from disposition of property under
sections 1245 and 1250): lines 20 to 25b, and the line 26 rule that straight line depreciation of
section 1250 property gives no additional depreciation. The extractor stops when a caption is no
longer on the page.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE, NAME = "SRC-DEP-03", "f4797.pdf"
TITLE = "Part III Gain From Disposition of Property Under Sections 1245, 1250, 1252, 1254, and 1255"
LINES = [
	("20", "Gross sales price"),
	("21", "Cost or other basis plus expense of sale"),
	("22", "Depreciation (or depletion) allowed or allowable"),
	("23", "Adjusted basis. Subtract line 22 from line 21."),
	("24", "Total gain. Subtract line 23 from line 20"),
	("25a", "Depreciation allowed or allowable from line 22"),
	("25b", "Enter the smaller of line 24 or 25a"),
]
STRAIGHT_LINE = "If straight line depreciation was used, enter -0- on line 26g"


def main():
	text = pdf_page(SOURCE, NAME, 2)
	require(text, TITLE, SOURCE)
	require(text, STRAIGHT_LINE, SOURCE)
	rows = [
		{
			"line": line,
			"caption": require(text, caption, SOURCE),
			"source": f"{SOURCE} {NAME} page 2 line {line}: {caption}",
		}
		for line, caption in LINES
	]
	rows.append(
		{
			"line": "26g",
			"caption": STRAIGHT_LINE,
			"source": f"{SOURCE} {NAME} page 2 line 26: {STRAIGHT_LINE}",
		}
	)
	write(os.path.join("data", "form_4797.json"), {**header(SOURCE), "tables": {"lines": rows}})


if __name__ == "__main__":
	main()
