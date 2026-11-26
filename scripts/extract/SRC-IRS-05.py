"""Publication 1099 (2026), General Instructions for Certain Information Returns: the TCC
processing time, and the rules for an electronic recipient statement -> data/pub_1099.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, poppler_page, require, write

SOURCE = "SRC-IRS-05"
# The disclosures the payer must show before an electronic statement (page 20, "Consent"), with
# the start of each bullet as it stands in the source.
DISCLOSURES = [
	(
		"paper_copy_without_consent",
		"If the recipient does not consent to receive the statement electronically, a paper copy will be provided.",
	),
	("scope_and_duration", "The scope and duration of the consent."),
	("paper_copy_after_consent", "How to obtain a paper copy after giving consent."),
	("withdrawal", "How to withdraw the consent."),
	("termination", "Notice of termination."),
	("update_information", "Procedures to update the recipient's information."),
	(
		"hardware_and_software",
		"A description of the hardware and software required to access, print, and retain a statement",
	),
]


def main():
	cover = poppler_page(SOURCE, "p1099.pdf", 1)
	tcc = re.search(r"The typical TCC application will be processed within (\d+) business days", cover)
	if not tcc:
		raise SystemExit(f"{SOURCE}: the TCC processing sentence is missing")
	page = poppler_page(SOURCE, "p1099.pdf", 20)
	require(page, "The recipient must consent in the affirmative", SOURCE)
	for _key, text in DISCLOSURES:
		require(page, text, SOURCE)
	require(page, "accessible to the recipient through October 15 of that year", SOURCE)
	truncation = poppler_page(SOURCE, "p1099.pdf", 16)
	require(truncation, "A filer's TIN may not be truncated on any form.", SOURCE)
	require(truncation, "Filers of information returns are permitted to truncate a payee's TIN", SOURCE)
	write(
		os.path.join("data", "pub_1099.json"),
		{
			**header(SOURCE),
			"rows": [
				{"key": key, "text": text, "source": f"{SOURCE} p1099.pdf page 20 Consent"}
				for key, text in DISCLOSURES
			],
			"tables": {
				"tcc": [
					{"business_days": int(tcc.group(1)), "source": f"{SOURCE} p1099.pdf page 1 What's New"}
				],
				"posting": [
					{
						"available_until": "10-15",
						"source": f"{SOURCE} p1099.pdf page 20 Format, posting, and notification",
					}
				],
				"tin_truncation": [
					{
						"payee_tin": "may be truncated on Copy B",
						"filer_tin": "may not be truncated on any form",
						"source": f"{SOURCE} p1099.pdf page 16 Truncating payee's TIN on payee statements",
					}
				],
			},
		},
	)


if __name__ == "__main__":
	main()
