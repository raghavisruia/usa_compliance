"""The W-9 web form of a W-9 Request link (PTP-03). A payee with the link fills and signs Form W-9;
the data goes into the US Tax tab of the party and its primary Address. The link works once and
expires after 30 days."""

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import now_datetime, nowdate

from usa_compliance import tin
from usa_compliance.sources import load_data
from usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request import open_request
from usa_compliance.us_payee_tax.payee import ADDRESS_FIELDS, primary_address_name
from usa_compliance.us_payee_tax.payee_fields import PREFIX

TITLE = "Form W-9"
LLC = "LLC"
LLC_CLASSIFICATION = {"C": "LLC (C corporation)", "S": "LLC (S corporation)", "P": "LLC (partnership)"}


def w9_form() -> dict:
	# SRC: SRC-IRS-09 fw9.pdf page 1 (data/w9_form.json)
	data = load_data("w9_form")
	return {
		"classifications": [row["classification"] for row in data["rows"]],
		"llc_codes": data["tables"]["llc_codes"],
		"certification": [row["text"] for row in data["tables"]["certification"]],
		"revision": data["tables"]["form"][0]["revision"],
		"line_3b": data["tables"]["line_3b"][0]["text"],
	}


def classification_of(box: str, llc_code: str | None) -> str:
	form = w9_form()
	if box not in form["classifications"]:
		# No box picked, or a value that is not a box of line 3a.
		frappe.throw(_("Select one federal tax classification of line 3a."), title=_(TITLE))
	if box == LLC:
		if llc_code not in LLC_CLASSIFICATION:
			frappe.throw(_("For an LLC, select its tax classification: C, S or P."), title=_(TITLE))
		return LLC_CLASSIFICATION[llc_code]
	return box


def required(values: dict, *fields):
	labels = {
		"legal_name": _("Name (line 1)"),
		"address_line1": _("Address (line 5)"),
		"city": _("City, state, and ZIP code (line 6)"),
		"tin": _("Taxpayer identification number (Part I)"),
		"signed_name": _("Signature (your full name)"),
	}
	missing = [labels[f] for f in fields if not (values.get(f) or "").strip()]
	if missing:
		frappe.throw(_("Fill in: {0}.").format(", ".join(missing)), title=_(TITLE))


# Reviewed for guest use: the link token is checked first, the link works once, and the call is
# rate limited. A guest can only write the profile of the party of its own link.
@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep
@rate_limit(limit=10, seconds=60 * 60)
def submit_w9(
	token: str,
	legal_name: str,
	tin_value: str,
	tin_type: str,
	address_line1: str,
	city: str,
	state: str,
	pincode: str,
	signed_name: str,
	certified: int | str,
	classification: str | None = None,
	other_classification: str | None = None,
	has_foreign_owners: int | str = 0,
	business_name: str | None = None,
	llc_code: str | None = None,
	exempt_payee_code: str | None = None,
	fatca_code: str | None = None,
	subject_to_backup_withholding: int | str = 0,
	e_delivery_consent: int | str = 0,
) -> dict:
	request = open_request(token, for_update=True)
	if not request:
		frappe.throw(
			_("This link is used or expired. Ask the sender for a new W-9 link."),
			frappe.PermissionError,
			title=_(TITLE),
		)
	values = {
		"legal_name": legal_name,
		"address_line1": address_line1,
		"city": city,
		"tin": tin_value,
		"signed_name": signed_name,
	}
	required(values, *values)
	if not frappe.utils.cint(certified):
		frappe.throw(_("Confirm the certification of Part II to sign the form."), title=_(TITLE))
	if tin_type not in (tin.EIN, tin.SSN, tin.ITIN):
		frappe.throw(_("Select the TIN type: EIN, SSN or ITIN."), title=_(TITLE))
	if classification == "Other" and not (other_classification or "").strip():
		frappe.throw(
			_("For Other, write the federal tax classification next to it (line 3a)."), title=_(TITLE)
		)
	number = tin.validate_tin(tin_value, tin_type)
	save_payee(
		request,
		{
			"legal_name": legal_name.strip(),
			"business_name": (business_name or "").strip(),
			"federal_tax_classification": classification_of(classification, llc_code),
			"other_classification": (other_classification or "").strip() if classification == "Other" else "",
			"has_foreign_owners": frappe.utils.cint(has_foreign_owners),
			"exempt_payee_code": (exempt_payee_code or "").strip(),
			"fatca_code": (fatca_code or "").strip(),
			"tin_type": tin_type,
			"tin": number,
			"address_line1": address_line1.strip(),
			"city": city.strip(),
			"state": (state or "").strip().upper(),
			"pincode": (pincode or "").strip(),
			"country": "United States",
			"signed_on": nowdate(),
			"e_delivery_consent": frappe.utils.cint(e_delivery_consent),
			"e_delivery_consent_on": nowdate() if frappe.utils.cint(e_delivery_consent) else None,
			"e_delivery_disclosure": consent_disclosure(e_delivery_consent),
			# Each company furnishes its own Copy B: the consent is given to the requester.
			"e_delivery_company": request.company
			if request.company and frappe.utils.cint(e_delivery_consent)
			else None,
		},
		frappe.utils.cint(subject_to_backup_withholding),
	)
	request.db_set(
		{
			"status": "Signed",
			"signed_name": signed_name.strip(),
			"signed_at": now_datetime(),
			"signed_ip": frappe.local.request_ip,
		}
	)
	return {"message": _("Thank you. Your Form W-9 is signed and sent.")}


def save_payee(request, values: dict, notified: int):
	"""Write the W-9 to the US Tax tab of the party and its address to the primary Address of the
	party. A payee who crossed out item 2 (the IRS notified backup withholding) gets backup
	withholding with the reason "IRS notice"."""
	address = {field: values.pop(field) for field in ADDRESS_FIELDS if field in values}
	if address:
		save_address(request.party_type, request.party, address)
	doc = frappe.get_doc(request.party_type, request.party)
	doc.update({PREFIX + field: value for field, value in {"form": "W-9", **values}.items()})
	if notified:
		doc.set(PREFIX + "irs_notice", 1)
	doc.flags.ignore_permissions = True
	# An older B-notice row may still wait for its company (patch b_notice_company), and the party
	# may miss a field that only the buyer fills; the payee's own W-9 must still save.
	doc.flags.ignore_mandatory = True
	doc.save()


def save_address(party_type: str, party: str, values: dict):
	"""Update the primary Address of the party, or make one, with the address of line 5 and 6."""
	name = primary_address_name(party_type, party)
	if name:
		doc = frappe.get_doc("Address", name)
	else:
		doc = frappe.new_doc("Address")
		# Form W-9 is for a US person: a new address is in the United States unless it says otherwise.
		doc.update(
			{
				"address_title": party,
				"address_type": "Billing",
				"is_primary_address": 1,
				"country": "United States",
			}
		)
		doc.append("links", {"link_doctype": party_type, "link_name": party})
	doc.update(values)
	doc.flags.ignore_permissions = True
	doc.save()


def consent_disclosure(consent) -> str | None:
	"""The disclosure version the payee saw: the web form shows it above the consent box."""
	from usa_compliance.us_information_returns.copy_b import DISCLOSURE_VERSION

	return DISCLOSURE_VERSION if frappe.utils.cint(consent) else None
