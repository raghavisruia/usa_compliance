"""Copy B for the recipient (INF-09): a substitute statement on plain Letter paper, by mail or
electronically to a payee who consented.

- The statement carries what Pub 1179 asks of a substitute: the form number and title, the tax
  year, the OMB number, "Copy B For Recipient", the legend of the official form, the payer and the
  recipient, and each box with its number and caption (data/1099_forms.json). No red Copy A.
- Electronic delivery follows Pub 1099 "Electronic recipient statements": a consent given
  electronically after the disclosures, a page that shows the statement until October 15 of the
  next year, and a notice of the posting (data/pub_1099.json).
"""

import hashlib
import json
import secrets
from datetime import date

import frappe
from frappe import _
from frappe.utils import flt, get_url, getdate, nowdate

from usa_compliance.sources import load_data
from usa_compliance.us_information_returns import boxes
from usa_compliance.us_payee_tax.payee import payee_of

RECORD = "US 1099 Form Record"
TITLE = "Copy B"
# The disclosures the W-9 web form shows before the consent, one for each item of Pub 1099.
DISCLOSURE_VERSION = "Pub 1099 (2026), Electronic recipient statements"
DISCLOSURES = {
	"paper_copy_without_consent": "If you do not consent, we mail your Form 1099 on paper.",
	"scope_and_duration": "Your consent covers each Form 1099 we furnish to you, for this year and each later year, until you withdraw it.",
	"paper_copy_after_consent": "You can ask us for a paper copy at any time, also after you consent, by email or by mail to us. A paper copy does not withdraw your consent.",
	"withdrawal": "You can withdraw your consent at any time in writing (by email or on paper) to us. We confirm the withdrawal in writing.",
	"termination": "We stop furnishing your forms electronically when you withdraw your consent, when we no longer pay you, or when we stop electronic delivery; we tell you in writing.",
	"update_information": "To change your email address or other information, send us a new Form W-9 or write to us.",
	"hardware_and_software": "You need a device with a web browser that shows PDF files, and a printer or storage to keep the form. Each form is on a web page until October 15 of the year after the tax year.",
}


def disclosure_items() -> list[dict]:
	"""Each required disclosure (data/pub_1099.json) with the text the app shows for it."""
	# SRC: SRC-IRS-05 p1099.pdf page 20 Consent (data/pub_1099.json)
	return [
		{"key": row["key"], "rule": row["text"], "text": DISCLOSURES[row["key"]]}
		for row in load_data("pub_1099")["rows"]
	]


def copy_b_texts(form: str) -> dict:
	# SRC: SRC-IRS-01 SRC-IRS-02 SRC-IRS-04 page 4 Copy B (data/1099_forms.json)
	return next(c for c in load_data("1099_forms")["tables"]["copy_b"] if c["form"] == form)


def copy_b_context(record) -> dict:
	"""What the print format of Copy B shows (also used by the e-delivery page). The payer TIN is in
	full and the recipient TIN truncated: "A filer's TIN may not be truncated on any form"."""
	# SRC: SRC-IRS-05 p1099.pdf page 16 Truncating payee's TIN on payee statements
	from usa_compliance.us_information_returns.filing import payer

	doc = frappe.get_doc(RECORD, record) if isinstance(record, str) else record
	first_year = min(r["from_tax_year"] for r in boxes.form_boxes(doc.form))
	if doc.tax_year < first_year:
		# The stored revision starts later; an older form needs the revision of its own year.
		frappe.throw(
			_("The app keeps Form {0} from tax year {1}. Use the IRS form of tax year {2}.").format(
				doc.form, first_year, doc.tax_year
			),
			title=_("Copy B"),
		)
	amounts = json.loads(doc.boxes or "{}")
	states = json.loads(doc.state_rows or "[]")
	rows = []
	for row in boxes.form_boxes(doc.form):
		number = row["box"]
		value = amounts.get(boxes.form_box_of_year(doc.form, number, doc.tax_year))
		if row["label"] == "Federal income tax withheld":
			value = doc.federal_withheld
		rows.append(
			{
				"box": boxes.form_box_of_year(doc.form, number, doc.tax_year),
				"label": row["label"],
				"amount": value,
				"kind": row["kind"],
			}
		)
	# An empty stored TIN (a lock of an older version) is read now.
	payer_data = payer(doc.company, tin=doc.payer_tin or None)
	return {
		"texts": copy_b_texts(doc.form),
		"tax_year": doc.tax_year,
		"corrected": bool(doc.original),
		"payer": payer_data,
		"recipient_name": doc.legal_name,
		"recipient_tin": doc.tin_masked,
		"recipient_address": doc.address,
		"account_number": doc.record_id,
		"boxes": rows,
		"states": states,
		"money": lambda v: frappe.format(flt(v), "Currency") if v not in (None, "") else "",
	}


def posted_until(tax_year: int) -> date:
	# SRC: SRC-IRS-05 p1099.pdf page 20 Format, posting, and notification (October 15)
	month, day = (int(x) for x in load_data("pub_1099")["tables"]["posting"][0]["available_until"].split("-"))
	return date(tax_year + 1, month, day)


def token_hash(token: str) -> str:
	return hashlib.sha256((token or "").encode()).hexdigest()


def has_consent(profile, company: str) -> bool:
	"""A consent given to this company after the disclosures of this version (Pub 1099)."""
	return bool(
		profile.e_delivery_consent
		and profile.e_delivery_disclosure == DISCLOSURE_VERSION
		and profile.e_delivery_company == company
	)


@frappe.whitelist(methods=["POST"])
def furnish(record: str) -> dict:
	"""Furnish Copy B: by email (a link to the posted statement) when the payee consented after the
	disclosures, else it is marked for mail. Returns how it was furnished."""
	frappe.only_for(("Tax Manager", "System Manager"))
	doc = frappe.get_doc(RECORD, record)
	frappe.has_permission("Company", "read", doc.company, throw=True)
	if doc.status in ("Corrected", "Withdrawn"):
		frappe.throw(
			_("Form {0} is {1}: it gets no Copy B.").format(doc.name, _(doc.status)), title=_("Copy B")
		)
	profile = payee_of(doc.party_type, doc.party)
	email = frappe.db.get_value("Supplier", doc.party, "email_id")
	if not has_consent(profile, doc.company) or not email:
		doc.db_set({"furnished_on": nowdate(), "furnished_by": "Mail"})
		return {"furnished_by": "Mail"}
	token = secrets.token_urlsafe(32)
	doc.db_set({"copy_b_token_hash": token_hash(token), "furnished_on": nowdate(), "furnished_by": "Email"})
	link = get_url(f"/copy-b?token={token}")
	frappe.sendmail(
		recipients=[email],
		subject=_("Your Form {0} for {1}").format(doc.form, doc.tax_year),
		message=_(
			'<p>Your Form {0} for {1} is posted. Open it, print it or save it here until {2}:</p><p><a href="{3}">{3}</a></p><p>To get a paper copy or to withdraw your consent, write to us.</p>'
		).format(doc.form, doc.tax_year, frappe.format(posted_until(doc.tax_year), "Date"), link),
		reference_doctype=RECORD,
		reference_name=doc.name,
	)
	return {"furnished_by": "Email"}


def record_of_token(token: str):
	"""The record of a Copy B link while it is posted, else None."""
	name = frappe.db.get_value(RECORD, {"copy_b_token_hash": token_hash(token)}) if token else None
	if not name:
		return None
	doc = frappe.get_doc(RECORD, name)
	# A corrected form is replaced and a withdrawn form is not filed: the old link shows nothing
	# (review P03-1, final review 6)
	if doc.status in ("Corrected", "Withdrawn"):
		return None
	return doc if getdate(nowdate()) <= posted_until(doc.tax_year) else None


def total_boxes_of(data: dict, form: str) -> set[str]:
	"""The boxes whose amounts make box 5 of Form 1096 for a form (f1096.pdf page 3). The list names
	box "1" for the 1099-NEC, which tax year 2026 splits into 1a to 1d: box 1a, the nonemployee
	compensation, stands for it (DEC-054)."""
	# SRC: SRC-IRS-06 f1096.pdf page 3 box 5 (data/form_1096.json)
	listed = next(r["boxes"] for r in data["tables"]["total_boxes"] if r["form"] == form)
	own = {r["box"] for r in boxes.form_boxes(form)}
	return {b if b in own else f"{b}a" for b in listed} | set(listed)


def form_1096_context(year) -> dict:
	"""INF-14: the values of Form 1096 for each form type of a filing year (DEC-046: a worksheet)."""
	from usa_compliance.us_information_returns.filing import payer

	doc = frappe.get_doc("US 1099 Filing Year", year) if isinstance(year, str) else year
	# SRC: SRC-IRS-06 f1096.pdf page 2 (data/form_1096.json)
	data = load_data("form_1096")
	codes = {r["form"]: r["code"] for r in data["tables"]["type_codes"]}
	forms = []
	for form in boxes.FORMS:
		records = frappe.get_all(
			RECORD,
			{
				"filing_year": doc.name,
				"form": form,
				"original": ("is", "not set"),
				"status": ("!=", "Withdrawn"),
			},
			["boxes", "federal_withheld"],
		)
		if not records:
			continue
		listed = total_boxes_of(data, form)
		total = sum(
			flt(v) for r in records for box, v in json.loads(r.boxes or "{}").items() if box in listed
		)
		forms.append(
			{
				"form": form,
				"code": codes[form],
				"count": len(records),
				"withheld": sum(flt(r.federal_withheld) for r in records),
				"total": total,
			}
		)
	return {"payer": payer(doc.company, tin=doc.payer_tin or ""), "boxes": data["rows"], "forms": forms}
