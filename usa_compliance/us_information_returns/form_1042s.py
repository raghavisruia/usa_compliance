"""Form 1042-S data (INF-15): the payments of a year to foreign payees with a W-8 in effect.

Each row has the boxes the codes of the Instructions for Form 1042-S ask for: income code (box 1),
gross income (box 2), chapter indicator (box 3), exemption codes and tax rates (boxes 3a, 3b, 4a,
4b), federal tax withheld (box 7a), and the recipient's status code (box 13f). The app withholds no
NRA tax, so box 7a is the tax of the core withholding entries of the payment (often zero) and an
exemption code says why. Filing goes through the IRIS CSV when the template of the tax year has
1042-S (owner step X12 for tax year 2026), else A2A in P12.
"""

import csv
import hashlib
import io
import re

import frappe
from frappe import _
from frappe.utils import cint, flt

from usa_compliance.us_information_returns import engine
from usa_compliance.us_payee_tax.payee import payee_of
from usa_compliance.us_payee_tax.payee_tax import is_w8, w8_in_effect

TITLE = "Form 1042-S"
CHAPTER_3 = "3"


def status_code(profile) -> str:
	"""Box 13f: an individual (W-8BEN) or a corporation (W-8BEN-E); the profile can name another."""
	# SRC: SRC-IRS-08 i1042s.pdf page 40 Appendix B, Chapter 3 Status Codes (data/form_1042s.json)
	if profile.chapter3_status and profile.chapter3_status[:2].isdigit():
		return profile.chapter3_status[:2]
	return "16" if profile.form == "W-8BEN" else "15"


def code(value: str | None) -> str:
	return (value or "")[:2]


def agent_status() -> dict[str, str]:
	"""Boxes 12b and 12c of a U.S. corporate withholding agent that is not a financial institution."""
	from usa_compliance.sources import load_data

	# SRC: SRC-IRS-08 i1042s.pdf page 43 Appendix C (data/form_1042s.json)
	rows = load_data("form_1042s")["rows"]
	return {r["box"]: r["code"] for r in rows if r["kind"] == "agent_status"}


def unique_form_identifier(tax_year: int, payee_id: str) -> str:
	"""Exactly 10 digits (i1042s: "Be numeric ... Be exactly 10 digits"), the same for a payee and
	year on each export, so an amended form can name it."""
	digest = int(hashlib.sha256(f"{tax_year}:{payee_id}".encode()).hexdigest(), 16)
	return f"{tax_year % 100:02d}{digest % 10**8:08d}"


def split_name(name: str) -> tuple[str, str]:
	first, _sep, last = (name or "").strip().rpartition(" ")
	return (first, last) if first else ("", last)


# Columns that the template marks required but that apply only to some agents or recipients: a
# GIIN, a foreign TIN "if any", an account number, an intermediary and a payer other than the agent.
CONDITIONAL = ("GIIN", "if any", "account number", "Box 15", "Box 16")


def nra_withheld(payee) -> float:
	"""Box 7a: the tax of the core withholding entries of the payments to the payee. Backup
	withholding never applies to a W-8 payee, and the state categories of the app are state tax."""
	from usa_compliance.us_payee_tax.withholding import BACKUP_CATEGORY, RULE

	app = {BACKUP_CATEGORY, *frappe.get_all(RULE, pluck="tax_withholding_category")}
	if not payee.payments:
		return 0.0
	total = frappe.get_all(
		"Tax Withholding Entry",
		{
			"parenttype": "Payment Entry",
			"parent": ("in", payee.payments),
			"tax_withholding_category": ("not in", list(app)),
			"status": ("!=", "Duplicate"),
			"docstatus": 1,
		},
		[{"SUM": "withholding_amount", "as": "total"}],
	)
	return flt(total[0].total if total else 0, 2)


def rows(company: str, tax_year: int) -> list[dict]:
	out = []
	for party, payee in sorted(engine.collect(company, tax_year).items()):
		profile = payee_of("Supplier", party)
		if not is_w8(profile) or not w8_in_effect(profile, f"{tax_year}-12-31"):
			continue
		# All payments are income of the foreign payee, also those for lines with no 1099 box.
		gross = flt(sum(payee.amounts.values()) + payee.no_box, 2)
		if not gross:
			continue
		withheld = nra_withheld(payee)
		missing = []
		if not profile.income_code_1042s:
			missing.append(_("Form 1042-S Income Code"))
		if not withheld and not profile.ch3_exemption_code:
			missing.append(_("Chapter 3 Exemption Code"))
		if not (profile.city and profile.state and profile.pincode):
			missing.append(_("City, state or province, and postal code of the payee"))
		out.append(
			{
				"party": party,
				"payee_id": profile.payee_id,
				"name": profile.legal_name,
				"country": profile.w8_country,
				"address": profile.address_line1,
				"city": profile.city,
				"state": profile.state,
				"zip": profile.pincode,
				"foreign_tin": profile.foreign_tin,
				"income_code": code(profile.income_code_1042s),
				"gross_income": gross,
				"chapter": CHAPTER_3,
				"ch3_exemption": "" if withheld else code(profile.ch3_exemption_code),
				"ch3_rate": flt(profile.treaty_rate)
				if profile.treaty_rate
				else (round(withheld / gross * 100, 2) if withheld else 0.0),
				"ch4_exemption": code(profile.ch4_exemption_code) or "16",
				"ch4_rate": 0.0,
				"withheld": withheld,
				"status_code": status_code(profile),
				"missing": ", ".join(missing),
			}
		)
	return out


def csv_text(company: str, tax_year: int, data: list[dict]) -> tuple[str, bool]:
	"""The rows in the IRIS CSV template of 1042-S (TY2025 columns until X12 is done)."""
	from usa_compliance.us_information_returns.filing import (
		clean_address,
		clean_city,
		clean_name,
		clean_person,
		payer,
		template,
	)

	tpl, provisional = template("1042-S", tax_year)
	payer_data = payer(company)
	agent = agent_status()
	columns = [c["name"] for c in tpl["columns"]]
	person = lambda r: r["status_code"] == "16"  # noqa: E731
	starts = {
		"Ch. 3 status code": lambda r: agent["12b"],
		"Ch. 4 status code": lambda r: agent["12c"],
		"Withholding agent's Country code": lambda r: "US",
		"Withholding agent Address": lambda r: clean_address(payer_data["address_line1"]),
		"[Domestic] [Withholding agent] City/Town": lambda r: clean_city(payer_data["city"]),
		"[Domestic] [Withholding agent] State/Territory": lambda r: payer_data["state"] or "",
		"Withholding agent Country": lambda r: "US",
		"[Domestic] [Withholding agent] ZIP/Postal Code": lambda r: payer_data["zip"] or "",
		"Recipient First Name": lambda r: clean_person(split_name(r["name"])[0]) if person(r) else "",
		"Recipient Last Name (Surname)": lambda r: (
			clean_person(split_name(r["name"])[1]) if person(r) else ""
		),
		"Box 13c - Recipient Address": lambda r: clean_address(r["address"]),
		"[Domestic] [Recipient] City/Town": lambda r: clean_city(r["city"]),
		"[Domestic] [Recipient] State/Territory": lambda r: r["state"] or "",
		"[Domestic] [Recipient] ZIP/Postal Code": lambda r: re.sub(r"[^0-9A-Za-z -]", "", r["zip"] or ""),
		"Box 8 - Tax withheld by other agents": lambda r: "0.00",
		"Box 9 - Overwithheld tax repaid": lambda r: "0.00",
		"Form Type": lambda r: "1042-S",
		"Tax Year": lambda r: str(tax_year),
		"Withholding agent TIN Type": lambda r: "EIN",
		"Withholding agent EIN": lambda r: payer_data["tin"],
		"Withholding agent Name Type": lambda r: "B",
		"Withholding agent Business or Entity Name Line 1": lambda r: clean_name(payer_data["name"]),
		"Unique Form Identifier": lambda r: unique_form_identifier(tax_year, r["payee_id"]),
		"Box 13a - Recipient Name Type": lambda r: "I" if r["status_code"] == "16" else "B",
		"Recipient Business or Entity Name Line 1": lambda r: "" if person(r) else clean_name(r["name"]),
		"Box 13f - Ch. 3 status code": lambda r: r["status_code"],
		"Box 13i - Recipient\u2019s foreign tax identification number": lambda r: r["foreign_tin"] or "",
		"Box 1 - Income code": lambda r: r["income_code"],
		"Box 2 - Gross income": lambda r: f"{r['gross_income']:.2f}",
		"Box 3 - Chapter indicator": lambda r: r["chapter"],
		"Box 3a - Exemption code": lambda r: r["ch3_exemption"],
		"Box 3b - Tax Rate": lambda r: f"{r['ch3_rate']:.2f}",
		"Box 4a - Exemption code": lambda r: r["ch4_exemption"],
		"Box 4b - Tax rate": lambda r: f"{r['ch4_rate']:.2f}",
		"Box 7a - Federal tax withheld": lambda r: f"{r['withheld']:.2f}",
	}
	out = io.StringIO()
	writer = csv.writer(out, lineterminator="\r\n")
	writer.writerow(columns)
	for row in data:
		values = []
		for name in columns:
			fill = next((f for start, f in starts.items() if name.startswith(start)), None)
			values.append(fill(row) if fill else "")
		writer.writerow(values)
	return out.getvalue(), provisional


def missing_required(text: str) -> list[str]:
	"""The required columns of the 1042-S template that a row leaves empty, without the conditional
	ones (CONDITIONAL) and the name lines (one of business or person names is filled)."""
	rows = list(csv.DictReader(io.StringIO(text)))
	if not rows:
		return []
	from usa_compliance.us_information_returns.filing import template

	tpl, _provisional = template("1042-S", int(rows[0]["Tax Year"]))
	required = [
		c["name"]
		for c in tpl["columns"]
		if c["required"] and not any(part in c["name"] for part in CONDITIONAL)
	]
	return sorted({name[:60] for row in rows for name in required if not (row.get(name) or "").strip()})


@frappe.whitelist(methods=["POST"])
def export_csv(company: str, tax_year: int) -> str:
	"""The 1042-S CSV of the year, attached to the 1099 filing year. A row with a missing code
	stops the export, and the message names the payee and the code."""
	frappe.only_for(("Tax Manager", "System Manager"))
	frappe.has_permission("Company", "read", company, throw=True)
	from usa_compliance.us_information_returns.filing import filing_year

	tax_year = cint(tax_year)
	data = rows(company, tax_year)
	if not data:
		frappe.throw(_("No payment to a foreign payee with a W-8 in {0}.").format(tax_year), title=_(TITLE))
	incomplete = [f"{r['name']}: {r['missing']}" for r in data if r["missing"]]
	if incomplete:
		frappe.throw(
			_("Set the codes on the US Tax tab of the supplier first: {0}.").format("; ".join(incomplete)),
			title=_(TITLE),
		)
	text, _provisional = csv_text(company, tax_year, data)
	missing = missing_required(text)
	if missing:
		frappe.throw(
			_(
				"The 1042-S file needs: {0}. Set the EIN and the address of the company, and the address of each payee, then export again."
			).format(", ".join(missing)),
			title=_(TITLE),
		)
	year = filing_year(company, tax_year, create=True)
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"1042-S {tax_year}.csv",
			"content": text,
			"is_private": 1,
			"attached_to_doctype": year.doctype,
			"attached_to_name": year.name,
		}
	).insert(ignore_permissions=True)
	return file.file_url
