"""Copy A of Forms 1099-NEC, 1099-MISC (Rev. 12-2026) and 1099-INT (Rev. 1-2024): the box list
of each form -> data/1099_forms.json.

SRC-IRS-02 (1099-MISC) and SRC-IRS-04 (1099-INT) have no extractor of their own: this one reads the
three forms, so the box list of all forms is in one file.
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, poppler_page, require, write

FORMS = [
	# form, source, file, revision on the form, first tax year of the revision
	("1099-NEC", "SRC-IRS-01", "f1099nec.pdf", "Form 1099-NEC (Rev. December 2026)", 2026),
	("1099-MISC", "SRC-IRS-02", "f1099msc.pdf", "Form 1099-MISC (Rev. December 2026)", 2026),
	("1099-INT", "SRC-IRS-04", "f1099int.pdf", "Form 1099-INT (Rev. January 2024)", 2024),
]
# A box: its number, its label, and " $" (a lone dollar sign) when it holds an amount.
BOX = re.compile(
	r"(?<![\w$.,/])(\d{1,2}[a-d]?) ((?:[A-Z][\w'/.,()-]*)(?: (?!\d{1,2}[a-d]? [A-Z])(?!\$ )[\w'/.,()$-]+)*?)"
	r"( \$(?= ))?(?= \d{1,2}[a-d]? [A-Z]| \$ | Form 1099)"
)


def boxes(text: str) -> list[tuple[str, str, bool]]:
	start = text.index("2nd TIN not.") + len("2nd TIN not.")
	body = text[start : text.index(" Form 1099", start)] + " Form 1099"
	found = []
	for m in BOX.finditer(body):
		label = m.group(2).strip()
		found.append((m.group(1), label, bool(m.group(3))))
	return found


LEGEND = (
	"This is important tax information and is being furnished to the IRS. If you are required to file a return, "
	"a negligence penalty or other sanction may be imposed on you if this income is taxable and the IRS determines "
	"that it has not been reported."
)


# The pages of the "Instructions for Recipient" (the back of Copy B; the 1099-INT goes on, on the back
# of Copy 2). Pub 1099 (2026) p.18: a substitute Copy B carries the same instructions.
INSTRUCTION_PAGES = {"1099-NEC": (5,), "1099-MISC": (5,), "1099-INT": (5, 7)}
PARAGRAPH = re.compile(
	r" (?=Recipient's taxpayer identification number|Account number\.|FATCA filing requirement\."
	r"|Boxe?s? \d{1,2}[a-d]?(?:[\u2013-]\d{1,2})?\.|Note: |Nominees\.|Future developments\.|Free File Program\.)"
)


def recipient_instructions(form, source, name) -> list[str]:
	"""The "Instructions for Recipient" of the form, in paragraphs."""
	parts = []
	for page in INSTRUCTION_PAGES[form]:
		text = poppler_page(source, name, page)
		marker = "Instructions for Recipient (continued)" if parts else "Instructions for Recipient"
		require(text, marker, source)
		body = text[text.index(marker) + len(marker) :]
		body = body.split("(Continued on the back of Copy 2.)")[0]
		parts.append(body.strip())
	text = " ".join(parts)
	require(text, "Free File Program.", source)
	paragraphs = [p.strip() for p in PARAGRAPH.split(text) if p.strip()]
	if len(paragraphs) < 5:
		raise SystemExit(f"{source}: expected the recipient instructions of {form}")
	return paragraphs


def copy_b(form, source, name, revision) -> dict:
	"""The texts a substitute Copy B carries (Pub 1179, Pub 1099): title, OMB number, the legend and
	the instructions for the recipient."""
	text = pdf_page(source, name, 4)
	require(text, "Copy B For Recipient", source)
	require(text, LEGEND, source)
	omb = re.search(r"OMB No\. (\d{4}-\d{4})", text)
	title = re.search(rf"{re.escape(revision)} (.+?) Copy B For Recipient", text)
	if not omb or not title:
		raise SystemExit(f"{source}: the OMB number or the title of Copy B is missing")
	return {
		"form": form,
		"revision": revision.replace("Form ", ""),
		"title": title.group(1),
		"omb": omb.group(1),
		"legend": LEGEND,
		"instructions": recipient_instructions(form, source, name),
		"source": f"{source} {name} page 4 Copy B; pages {', '.join(map(str, INSTRUCTION_PAGES[form]))} Instructions for Recipient",
	}


def main():
	rows, copies = [], []
	for form, source, name, revision, first_year in FORMS:
		text = pdf_page(source, name, 2)
		require(text, revision, source)
		require(text, "Copy A For Internal Revenue Service Center", source)
		copies.append(copy_b(form, source, name, revision))
		found = boxes(text)
		if len(found) < 7:
			raise SystemExit(f"{source}: expected the boxes of {form}, found {found}")
		for box, label, money in found:
			rows.append(
				{
					"form": form,
					"box": box,
					"label": label,
					"kind": "amount" if money else "text",
					"from_tax_year": first_year,
					"source": f"{source} {name} page 2 Copy A",
				}
			)
	write(
		os.path.join("data", "1099_forms.json"),
		{**header("SRC-IRS-01"), "rows": rows, "tables": {"copy_b": copies}},
	)


if __name__ == "__main__":
	main()
