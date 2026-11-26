"""Publication 5717 (Rev. 9-2026), IRIS Taxpayer Portal: the file and submission limits and the
CF/SF states of the portal guide -> data/iris_portal.json."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, read_text, require, write

SOURCE = "SRC-IRS-15"


def main():
	text = re.sub(r"\s+", " ", read_text(SOURCE, "p5717.pdf.pages.txt"))
	require(text, "The file can only contain a maximum of 250 records.", SOURCE)
	require(text, "There is a maximum number of 100 forms per submission.", SOURCE)
	states = re.findall(
		r"([A-Z][a-z]+(?: [A-Za-z]+)*) \(([A-Z]{2})\)",
		text[text.index("participating states in the CF/SF Program") :],
	)
	if len(states) < 30:
		raise SystemExit(f"{SOURCE}: expected the CF/SF states, found {len(states)}")
	write(
		os.path.join("data", "iris_portal.json"),
		{
			**header(SOURCE),
			"rows": [
				{"limit": "records_per_file", "value": 250, "source": f"{SOURCE} p5717.pdf page 20"},
				{"limit": "forms_per_submission", "value": 100, "source": f"{SOURCE} p5717.pdf page 28"},
			],
			"tables": {
				"cfsf_states": [
					{"state": code, "name": name, "source": f"{SOURCE} p5717.pdf page 41"}
					for name, code in states
				]
			},
		},
	)


if __name__ == "__main__":
	main()
