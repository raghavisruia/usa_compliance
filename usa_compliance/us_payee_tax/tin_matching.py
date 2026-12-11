"""IRS TIN Matching by file (PTP-05).

The IRS has no API for TIN Matching. The user downloads the bulk file here, uploads it on the IRS
e-Services site under the payer's own account, and imports the result file here. The file format
and the result codes come from Pub 2108 (data/tin_matching.json).
"""

import re

import frappe
from frappe import _
from frappe.utils import nowdate

from usa_compliance import tin
from usa_compliance.sources import load_data
from usa_compliance.us_payee_tax.payee import Payee, get_payees, party_tin
from usa_compliance.us_payee_tax.payee_fields import PAYEE_DOCTYPES, PREFIX

TITLE = "TIN Matching"
# The status that each result code gives the payee.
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


def bulk_lines(payees: list[tuple[str, str]]) -> list[str]:
	"""One line for each (party type, party) with a TIN. The account field is the payee ID, so the
	result line names the payee."""
	spec = bulk_format()
	types = spec["tin_types"]
	lines = []
	for party_type, party in payees:
		doc = Payee(frappe.get_doc(party_type, party))
		number = tin.digits(doc.tin())
		if len(number) != spec["tin_digits"]:
			continue
		# Pub 2108 has types for EIN and SSN only; any other TIN (an ITIN) is sent as Unknown.
		tin_type = {tin.EIN: types["EIN"], tin.SSN: types["SSN"]}.get(doc.tin_type, types["Unknown"])
		fields = [
			str(tin_type),
			number,
			bulk_name(doc.legal_name, spec["name_length"]),
			(doc.payee_id or "")[: spec["account_length"]],
		]
		lines.append(spec["delimiter"].join(fields))
	if len(lines) > spec["max_records"]:
		frappe.throw(
			_("A bulk file holds at most {0} names. Select fewer payees.").format(spec["max_records"]),
			title=_(TITLE),
		)
	return lines


@frappe.whitelist(methods=["POST"])
def export_bulk_file(party_type: str = "Supplier", parties: list[str] | str | None = None) -> dict:
	"""The .txt file for the IRS. With no selection: each W-9 payee with a TIN that is not yet
	matched. The full TIN is in the file, so only a Tax Manager can make it."""
	frappe.only_for("Tax Manager")
	if party_type not in PAYEE_DOCTYPES:
		frappe.throw(_("TIN Matching is for a Supplier or a Shareholder."), title=_(TITLE))
	names = frappe.parse_json(parties) if isinstance(parties, str) else parties
	if names:
		for party in names:
			frappe.has_permission(party_type, "read", party, throw=True)
		payees = [(party_type, party) for party in names]
	else:
		rows = get_payees({"form": "W-9", "tin_masked": ("is", "set"), "tin_match_status": ("!=", "Matched")})
		payees = [(row.party_type, row.party) for row in rows]
	lines = bulk_lines(payees)
	if not lines:
		frappe.throw(_("No selected payee has a TIN to match."), title=_(TITLE))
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
	"""Set the match status of each payee named (by its payee ID) in the account field of the result
	file. The browser reads the file and sends its text, so no file with full TINs stays on the
	server."""
	frappe.only_for("Tax Manager")
	codes = result_codes()
	updated, unknown = 0, 0
	for row in parse_result_file(content):
		payee = payee_with_id(row["account"]) if row["code"] in codes else None
		if not payee:
			unknown += 1
			continue
		if tin.digits(party_tin(*payee)) != tin.digits(row["tin"]):
			# The TIN of the payee changed after the export: this result is about the old TIN.
			unknown += 1
			continue
		frappe.db.set_value(
			*payee,
			{
				PREFIX + "tin_match_status": STATUS_OF_CODE[row["code"]],
				PREFIX + "tin_match_code": f"{row['code']} {codes[row['code']]}"[:140],
				PREFIX + "tin_match_date": nowdate(),
			},
		)
		updated += 1
	if not updated:
		frappe.throw(
			_(
				"The file has no result line of a payee of this site. Import the result file of the IRS that answers a file made here."
			),
			title=_(TITLE),
		)
	return {"updated": updated, "skipped": unknown}


def payee_with_id(payee_id: str) -> tuple[str, str] | None:
	"""(party type, party) of the payee with this payee ID."""
	if not payee_id:
		return None
	for doctype in PAYEE_DOCTYPES:
		party = frappe.db.get_value(doctype, {PREFIX + "payee_id": payee_id})
		if party:
			return doctype, party
	return None
