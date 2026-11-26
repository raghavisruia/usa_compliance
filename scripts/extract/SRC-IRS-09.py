"""Form W-9 (Rev. March 2024) and the Instructions for the Requester -> data/w9_form.json.

The revision, the seven boxes of line 3a, the LLC codes, and the backup withholding rate.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE = "SRC-IRS-09"
BOXES = [
	"Individual/sole proprietor",
	"C corporation",
	"S corporation",
	"Partnership",
	"Trust/estate",
	"LLC",
	"Other",
]


def main():
	form = pdf_page(SOURCE, "fw9.pdf", 1)
	require(form, "Form W-9 (Rev. March 2024)", SOURCE)
	require(form, "Check only one of the following seven boxes.", SOURCE)
	for box in BOXES:
		require(form, box, SOURCE)
	line_3b = re.search(
		r"3b (If on line 3a you checked .+? check this box if you have any foreign partners, owners, or beneficiaries\.)",
		form,
	)
	if not line_3b:
		raise SystemExit(f"{SOURCE}: line 3b is missing")
	codes = re.search(r"\(C = C corporation, S = S corporation, P = Partnership\)", form)
	if not codes:
		raise SystemExit(f"{SOURCE}: the LLC codes of line 3a are missing")
	cert = re.search(r"(Under penalties of perjury, I certify that: .+?) Certification instructions\.", form)
	if not cert:
		raise SystemExit(f"{SOURCE}: the certification of Part II is missing")
	items = re.split(r" (?=[1-4]\. )", cert.group(1))
	if len(items) != 5:
		raise SystemExit(f"{SOURCE}: expected the lead and 4 certification items, found {len(items)}")
	requester = pdf_page(SOURCE, "iw9.pdf", 1)
	rate = re.search(r"The backup withholding rate is (\d+)% for reportable payments\.", requester)
	if not rate:
		raise SystemExit(f"{SOURCE}: the backup withholding rate sentence is missing")
	rows = [{"classification": box, "source": f"{SOURCE} fw9.pdf page 1 line 3a"} for box in BOXES]
	write(
		os.path.join("data", "w9_form.json"),
		{
			**header(SOURCE),
			"rows": rows,
			"tables": {
				"form": [{"revision": "Rev. March 2024", "source": f"{SOURCE} fw9.pdf page 1"}],
				"line_3b": [{"text": line_3b.group(1), "source": f"{SOURCE} fw9.pdf page 1 line 3b"}],
				"llc_codes": [
					{"code": "C", "meaning": "C corporation", "source": f"{SOURCE} fw9.pdf page 1 line 3a"},
					{"code": "S", "meaning": "S corporation", "source": f"{SOURCE} fw9.pdf page 1 line 3a"},
					{"code": "P", "meaning": "Partnership", "source": f"{SOURCE} fw9.pdf page 1 line 3a"},
				],
				"certification": [
					{"text": text, "source": f"{SOURCE} fw9.pdf page 1 Part II"} for text in items
				],
				"backup_withholding": [
					{"rate_percent": int(rate.group(1)), "source": f"{SOURCE} iw9.pdf page 1 Reminders"}
				],
			},
		},
	)


if __name__ == "__main__":
	main()
