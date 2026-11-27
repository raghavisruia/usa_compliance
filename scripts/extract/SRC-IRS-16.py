"""Publication 5718 (Rev. 11-2026), IRIS A2A: table 9-1, the states participating in CF/SF ->
data/cfsf_states.json; section 3 (OAuth with two signed JWTs, the token, intake and status
endpoints of production and ATS) -> data/iris_a2a.json. DEC-042: the app uses this table (the newest IRS document); Pub 5717 leaves
out Missouri, so Missouri carries a note. The state codes come from the stored USPS page
(SRC-STL-04) through its extractor."""

import importlib.util
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

SOURCE = "SRC-IRS-16"


def usps_state_names() -> list[tuple[str, str]]:
	path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "SRC-STL-04.py")
	spec = importlib.util.spec_from_file_location("src_stl_04", path)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module.state_names()


def main():
	text = pdf_page(SOURCE, "p5718.pdf", 65)
	require(text, "Table 9-1 States Participating in CF/SF", SOURCE)
	codes = dict(usps_state_names())
	table = text[text.index("Table 9-1 States Participating in CF/SF") :]
	found = []
	# Longer names first; a matched name is blanked out, so "Virginia" never matches "West Virginia".
	for name in sorted(codes, key=len, reverse=True):
		pattern = rf"\b{re.escape(name)}\b"
		if re.search(pattern, table):
			found.append(name)
			table = re.sub(pattern, " ", table)
	rows = []
	for name in sorted(found):
		row = {"state": codes[name], "name": name, "source": f"{SOURCE} p5718.pdf page 65 table 9-1"}
		if name == "Missouri":
			row["note"] = "Pub 5717 (Rev. 9-2026) leaves it out: confirm with the state (DEC-042)"
		rows.append(row)
	if len(rows) < 30:
		raise SystemExit(f"{SOURCE}: expected the CF/SF states, found {len(rows)}")
	write(os.path.join("data", "cfsf_states.json"), {**header(SOURCE), "rows": rows})
	write(os.path.join("data", "iris_a2a.json"), {**header(SOURCE), "rows": [a2a_rules()]})


def a2a_rules() -> dict:
	"""Section 3 of Pub 5718: the JWT claims and lifetime, the token parameters, the endpoints."""
	p31, p32, p33 = (pdf_page(SOURCE, "p5718.pdf", n) for n in (31, 32, 33))
	p34, p36, p38 = (pdf_page(SOURCE, "p5718.pdf", n) for n in (34, 36, 38))
	require(p31, "RS256 is the supported/expected algorithm.", SOURCE)
	require(p31, "It must be valid for 15 minutes.", SOURCE)
	require(p31, "jti (JWT ID) \u2013 Required.", SOURCE)
	production_token = require(p32, "https://api.www4.irs.gov/auth/oauth/v2/token", SOURCE)
	ats_token = require(p33, "https://api.alt.www4.irs.gov/auth/oauth/v2/token", SOURCE)
	grant = require(p32, "urn:ietf:params:oauth:grant-type:jwt-bearer", SOURCE)
	assertion_type = require(p32, "urn:ietf:params:oauth:client-assertion-type:jwt-bearer", SOURCE)
	require(p34, '"expires_in": 900', SOURCE)
	intake = require(
		p36, "https://api.www4.irs.gov/IRIntakeAcceptanceA2A/1.0/irisa2a/v1/intake-acceptance", SOURCE
	)
	require(
		p36,
		"Test Endpoint (ATS): https://api.alt.www4.irs.gov/IRIntakeAcceptanceA2A/1.0/irisa2a/v1/intake-",
		SOURCE,
	)
	require(p36, "File attachment cannot exceed the 100-MB limit.", SOURCE)
	status = require(p38, "https://api.www4.irs.gov/IRIntakeAcceptanceA2A/1.0/iris/transstatusorack", SOURCE)
	ats_status = require(
		p38, "https://api.alt.www4.irs.gov/IRIntakeAcceptanceA2A/1.0/iris/transstatusorack", SOURCE
	)
	return {
		"jwt_algorithm": "RS256",
		"jwt_lifetime_seconds": 900,
		"grant_type": grant,
		"client_assertion_type": assertion_type,
		"token_url": {"Production": production_token, "ATS": ats_token},
		# The ATS intake URL is printed across a line break on page 36; it is the production URL on
		# the ATS host, as for the token and status endpoints
		"intake_url": {
			"Production": intake,
			"ATS": intake.replace("api.www4.irs.gov", "api.alt.www4.irs.gov"),
		},
		"status_url": {"Production": status, "ATS": ats_status},
		"max_file_bytes": 100 * 1024 * 1024,
		"intake_file_field": "file",
		"intake_file_type": "text/xml",
		"source": f"{SOURCE} p5718.pdf pages 31 to 38, section 3",
	}


if __name__ == "__main__":
	main()
