"""IRS TIN Matching by file (PTP-05).

The IRS has no API for TIN Matching. The user downloads the bulk file here, uploads it on the IRS
e-Services site under the payer's own account, and imports the result file here. The file format
and the result codes come from Pub 2108 (data/tin_matching.json).
"""

import re

import frappe
from frappe import _
from frappe.utils import nowdate
from frappe.utils.password import get_decrypted_password

from usa_compliance import tin
from usa_compliance.sources import load_data

PROFILE = "Payee Tax Profile"
TITLE = "TIN Matching"
# The status that each result code gives the profile.
STATUS_OF_CODE = {
	0: "Matched",
	6: "Matched",
	7: "Matched",
	8: "Matched",
	2: "Not issued",
	3: "Not matched",
	1: "Invalid request",
	4: "Invalid request",
	5: "Invalid request",
}


def bulk_format() -> dict:
	# SRC: SRC-IRS-21 p2108.pdf page 12 question 16 (data/tin_matching.json)
	return load_data("tin_matching")["tables"]["bulk_file"][0]


def result_codes() -> dict[int, str]:
	# SRC: SRC-IRS-21 p2108.pdf page 10 question 9 (data/tin_matching.json)
	return {row["code"]: row["meaning"] for row in load_data("tin_matching")["rows"]}


def bulk_name(name: str, length: int) -> str:
	"""Only letters, digits, spaces, hyphens and ampersands; other characters are left out."""
	text = re.sub(r"[^A-Za-z0-9 &-]", "", name or "")
	return re.sub(r"\s+", " ", text).strip()[:length]


def bulk_lines(profiles: list[str]) -> list[str]:
	spec = bulk_format()
	types = spec["tin_types"]
	lines = []
	for name in profiles:
		doc = frappe.get_doc(PROFILE, name)
		number = tin.digits(get_decrypted_password(PROFILE, name, "tin", raise_exception=False))
		if len(number) != spec["tin_digits"]:
			continue
		# Pub 2108 has types for EIN and SSN only; any other TIN (an ITIN) is sent as Unknown.
		tin_type = {tin.EIN: types["EIN"], tin.SSN: types["SSN"]}.get(doc.tin_type, types["Unknown"])
		fields = [
			str(tin_type),
			number,
			bulk_name(doc.legal_name, spec["name_length"]),
			doc.name[: spec["account_length"]],
		]
		lines.append(spec["delimiter"].join(fields))
	if len(lines) > spec["max_records"]:
		frappe.throw(
			_("A bulk file holds at most {0} names. Select fewer profiles.").format(spec["max_records"]),
			title=_(TITLE),
		)
	return lines


@frappe.whitelist(methods=["POST"])
def export_bulk_file(profiles: list[str] | str | None = None) -> dict:
	"""The .txt file for the IRS. With no selection: each W-9 profile with a TIN that is not yet
	matched. The full TIN is in the file, so only a Tax Manager can make it."""
	frappe.only_for("Tax Manager")
	names = frappe.parse_json(profiles) if isinstance(profiles, str) else profiles
	if not names:
		names = frappe.get_list(
			PROFILE,
			{"form": "W-9", "tin_masked": ("is", "set"), "tin_match_status": ("!=", "Matched")},
			pluck="name",
		)
	lines = bulk_lines(names)
	if not lines:
		frappe.throw(_("No selected profile has a TIN to match."), title=_(TITLE))
	return {
		# SRC: SRC-IRS-21 p2108.pdf page 13 question 18 (no special characters in the file name)
		"filename": f"TIN Matching {nowdate().replace('-', '')}.txt",
		"content": "\r\n".join(lines) + "\r\n",
		"count": len(lines),
	}


def parse_result_file(text: str) -> list[dict]:
	"""Each result line is the line we sent with one more field: the result code."""
	spec = bulk_format()
	rows = []
	for line in (text or "").splitlines():
		parts = [p.strip() for p in line.split(spec["delimiter"])]
		if len(parts) < 4 or not parts[-1].isdigit():
			continue
		rows.append({"tin": parts[1], "account": parts[3] if len(parts) > 4 else "", "code": int(parts[-1])})
	return rows


@frappe.whitelist(methods=["POST"])
def import_result_file(content: str) -> dict:
	"""Set the match status of each profile named in the account field of the result file. The
	browser reads the file and sends its text, so no file with full TINs stays on the server."""
	frappe.only_for("Tax Manager")
	codes = result_codes()
	updated, unknown = 0, 0
	for row in parse_result_file(content):
		if row["code"] not in codes or not row["account"] or not frappe.db.exists(PROFILE, row["account"]):
			unknown += 1
			continue
		stored = tin.digits(get_decrypted_password(PROFILE, row["account"], "tin", raise_exception=False))
		if stored != tin.digits(row["tin"]):
			# The TIN of the profile changed after the export: this result is about the old TIN.
			unknown += 1
			continue
		frappe.db.set_value(
			PROFILE,
			row["account"],
			{
				"tin_match_status": STATUS_OF_CODE[row["code"]],
				"tin_match_code": f"{row['code']} {codes[row['code']]}"[:140],
				"tin_match_date": nowdate(),
			},
		)
		updated += 1
	if not updated:
		frappe.throw(
			_(
				"The file has no result line of a profile of this site. Import the result file of the IRS that answers a file made here."
			),
			title=_(TITLE),
		)
	return {"updated": updated, "skipped": unknown}
