"""USPS Publication 28, Appendix B: state, possession and military "state" codes -> data/usps_state_codes.json.

LOC-02 lists 50 states, DC, PR, GU, VI, AS, MP, and AA, AE, AP. The freely associated states
(FM, MH, PW) are in the table but not in the app list (DEC-014).
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import html_text, read_text, require, write

SOURCE = "SRC-STL-04"
NOT_IN_APP_LIST = {"FM", "MH", "PW"}


def state_names(text: str | None = None) -> list[tuple[str, str]]:
	"""[(name, code)] of the State/Possession table of the stored page. Other extractors that need
	a state code load this function, so they read the stored source, not a data file."""
	text = text or html_text(read_text(SOURCE, "28apb.htm"))
	require(text, "State/Possession Abbreviation", SOURCE)
	start = text.index("State/Possession Abbreviation") + len("State/Possession Abbreviation")
	directional = text.index("Geographic Directional Abbreviation")
	return [
		(n.strip(), c)
		for n, c in re.findall(r"([A-Z][A-Za-z. ]+?) ([A-Z]{2})(?= |$)", text[start:directional])
	]


def main():
	text = html_text(read_text(SOURCE, "28apb.htm"))
	states = state_names(text)
	military_start = text.index("Military “State” Abbreviation") + len("Military “State” Abbreviation")
	military_end = text.index("HELPFUL LINKS")
	military = re.findall(
		r"(Armed Forces [^A-Z]*?(?:[A-Z][a-z][^A-Z]*?)*?) (A[AEP])(?= |$)", text[military_start:military_end]
	)
	rows = []
	for name, code in states:
		rows.append(
			{
				"code": code,
				"name": name.strip(),
				"kind": "state_or_possession",
				"in_app_list": code not in NOT_IN_APP_LIST,
				"source": f"{SOURCE} Appendix B, State/Possession Abbreviations",
			}
		)
	for name, code in military:
		rows.append(
			{
				"code": code,
				"name": name.strip(),
				"kind": "military",
				"in_app_list": True,
				"source": f"{SOURCE} Appendix B, Military State Abbreviations",
			}
		)
	codes = [row["code"] for row in rows]
	if len(codes) != len(set(codes)) or len([c for c in codes if c not in NOT_IN_APP_LIST]) != 59:
		raise SystemExit(f"{SOURCE}: expected 59 codes for the app list, found {len(codes)}: {codes}")
	write(
		os.path.join("data", "usps_state_codes.json"),
		{
			"$comment": "Built by scripts/extract/SRC-STL-04.py. Do not edit.",
			"extractor": "scripts/extract/SRC-STL-04.py",
			"rows": rows,
		},
	)


if __name__ == "__main__":
	main()
