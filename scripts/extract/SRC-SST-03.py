"""Exemption certificate forms and reasons -> data/exemption_certificate_forms.json (ST-01).

Sources:
- SRC-SST-03: SSTGB Form F0003, Streamlined Sales Tax Certificate of Exemption (Revised
  12/21/2021), section 4 "Reason for exemption", letters A to M.
- SRC-SST-04: MTC Uniform Sales & Use Tax Resale Certificate, Multijurisdiction (revised
  October 14, 2022): a certificate for purchases for resale only.
The Exemption Certificate takes its reasons from this file. The extractor stops when the words are
no longer in the source.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SST, MTC = "SRC-SST-03", "SRC-SST-04"
SST_FILE, MTC_FILE = "sst-f0003-certificate-of-exemption.pdf", "mtc-uniform-resale-certificate.pdf"
# (letter, words of the form, reason name in the app)
REASONS = [
	("A", "A Federal government (Department)", "Federal government"),
	("B", "B State or local government (Name)", "State or local government"),
	("C", "C Tribal government (Name)", "Tribal government"),
	("D", "D Foreign diplomat", "Foreign diplomat"),
	("E", "E Charitable organization", "Charitable organization"),
	("F", "F Religious organization", "Religious organization"),
	("G", "G Resale", "Resale"),
	("H", "H Agricultural Production", "Agricultural production"),
	("I", "I Industrial production/manufacturing", "Industrial production or manufacturing"),
	("J", "J Direct pay permit", "Direct pay permit"),
	("K", "K Direct Mail", "Direct mail"),
	("L", "L Other (Explain)", "Other"),
	("M", "M Educational Organization", "Educational organization"),
]
SST_TITLE = "SSTGB Form F0003 Exemption Certificate (Revised 12/21/2021)"
MTC_WORDS = "this certificate is acceptable as a resale/exemption certificate for sales/use tax"
MTC_TITLE = "This form was revised as of October 14, 2022."


def main():
	text = pdf_page(SST, SST_FILE, 1)
	require(text, SST_TITLE, SST)
	reasons = [
		{
			"letter": letter,
			"reason": name,
			"source": f"{SST} {SST_FILE} section 4: {require(text, words, SST)}",
		}
		for letter, words, name in REASONS
	]
	mtc = pdf_page(MTC, MTC_FILE, 1)
	require(mtc, MTC_TITLE, MTC)
	forms = [
		{
			"form": "SST F0003",
			"reasons": [r["reason"] for r in reasons],
			"source": f"{SST} {SST_FILE}: {SST_TITLE}",
		},
		{
			"form": "MTC uniform",
			"reasons": ["Resale"],
			"source": f"{MTC} {MTC_FILE}: {require(mtc, MTC_WORDS, MTC)}",
		},
	]
	write(
		os.path.join("data", "exemption_certificate_forms.json"),
		{**header(SST), "tables": {"reasons": reasons, "forms": forms}},
	)


if __name__ == "__main__":
	main()
