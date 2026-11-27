"""Page 1 titles of Forms 1120, 1120-S, 1065 and Schedule C -> data/tax_classifications.json.

The title of each return names the entity that files it. Reads the page text with pypdf (run in
the bench Python).
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import require, source_path, write

FORMS = [
	# classification, source, file, return form, title on page 1
	("C corporation", "SRC-ITR-01", "f1120.pdf", "Form 1120", "U.S. Corporation Income Tax Return"),
	(
		"S corporation",
		"SRC-ITR-02",
		"f1120s.pdf",
		"Form 1120-S",
		"U.S. Income Tax Return for an S Corporation",
	),
	("Partnership", "SRC-ITR-03", "f1065.pdf", "Form 1065", "U.S. Return of Partnership Income"),
	(
		"Sole proprietorship",
		"SRC-ITR-04",
		"f1040sc.pdf",
		"Schedule C (Form 1040)",
		"Profit or Loss From Business (Sole Proprietorship)",
	),
]


def page_one(path):
	import logging

	import pypdf

	logging.disable(logging.WARNING)
	return re.sub(r"\s+", " ", pypdf.PdfReader(path).pages[0].extract_text() or "")


def main():
	rows = []
	for classification, source, name, return_form, title in FORMS:
		require(page_one(source_path(source, name)), title, source)
		rows.append(
			{
				"classification": classification,
				"return_form": return_form,
				"title": title,
				"source": f"{source} page 1 title",
			}
		)
	write(
		os.path.join("data", "tax_classifications.json"),
		{
			"$comment": "Built by scripts/extract/SRC-ITR-01.py. Do not edit.",
			"extractor": "scripts/extract/SRC-ITR-01.py",
			"rows": rows,
		},
	)


if __name__ == "__main__":
	main()
	# The tax lines of the same forms (data/us_tax_lines.json) are built by SRC-ITR-05.py, which reads
	# Forms 1120, 1120-S, 1065, Schedule C and 1125-A; it runs here too, so each source of the file
	# has an extractor that writes it.
	import runpy

	runpy.run_path(
		os.path.join(os.path.dirname(os.path.abspath(__file__)), "SRC-ITR-05.py"), run_name="__main__"
	)
