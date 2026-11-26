"""IRIS CSV Template Formatting Guidelines (TY2025 ZIP): the columns of each template ->
data/iris_csv_templates.json.

The ZIP of tax year 2026 is not posted (owner step X12): the app uses the TY2025 columns as a
provisional layout. Reads the PDFs with pdftotext -bbox (poppler), so the field names are cut at
the "Example" column by position.
"""

import html
import os
import re
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, source_path, write

SOURCE = "SRC-IRS-90"
ZIP = "ty2025-template-formatting-guidelines.zip"
TAX_YEAR = 2025
TEMPLATES = {
	"1099-NEC": "1099-NEC Template Formatting Guidelines TY2025.pdf",
	"1099-MISC": "1099-MISC Template Formatting Guidelines.pdf",
	"1099-INT": "1099-INT Template Formatting Guidelines.pdf",
	"1042-S": "1042-S Template Formatting Guidelines.pdf",
}


def words(path):
	xml = subprocess.run(["pdftotext", "-bbox", path, "-"], capture_output=True, text=True, check=True).stdout
	pages = []
	for page in re.findall(r"<page[^>]*>(.*?)</page>", xml, re.S):
		found = re.findall(
			r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="[\d.]+" yMax="[\d.]+">([^<]*)</word>', page
		)
		pages.append([(float(x), float(y), html.unescape(t)) for x, y, t in found])
	return pages


def columns(path):
	pages = words(path)
	head = {t: x for x, y, t in pages[0] if t in ("Field", "Example")}
	if set(head) != {"Field", "Example"}:
		raise SystemExit(f"{SOURCE}: {os.path.basename(path)} has no Field and Example header")
	field_x, example_x = head["Field"], head["Example"]
	out, current = [], None
	for page in pages:
		rows = {}
		for x, y, t in page:
			rows.setdefault(round(y), []).append((x, t))
		for y in sorted(rows):
			row = sorted(rows[y])
			letter = [t for x, t in row if x < field_x - 2]
			name = " ".join(t for x, t in row if field_x - 2 <= x < example_x - 2)
			if letter and re.fullmatch(r"[A-Z]{1,2}", letter[0]):
				current = {"column": letter[0], "name": name}
				out.append(current)
			elif current and name and not letter:
				current["name"] += " " + name
	for col in out:
		col["required"] = "*" in col["name"]
		col["name"] = re.sub(r"\s*\*\s*", " ", col["name"]).strip()
	return out


def main():
	rows = []
	with tempfile.TemporaryDirectory() as tmp:
		with zipfile.ZipFile(source_path(SOURCE, ZIP)) as archive:
			archive.extractall(tmp)
		for form, name in TEMPLATES.items():
			cols = columns(os.path.join(tmp, name))
			if cols[0]["name"] != "Form Type" or len(cols) < 40:
				raise SystemExit(f"{SOURCE}: unexpected columns in {name}: {cols[:3]}")
			rows.append(
				{
					"form": form,
					"tax_year": TAX_YEAR,
					"columns": cols,
					"source": f"{SOURCE} {ZIP} {name}",
				}
			)
	write(os.path.join("data", "iris_csv_templates.json"), {**header(SOURCE), "rows": rows})


if __name__ == "__main__":
	main()
