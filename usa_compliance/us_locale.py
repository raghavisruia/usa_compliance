"""US locale on standard forms: Address state code and ZIP, Company tax classification and EIN
(LOC-02, LOC-03, LOC-04, LOC-06). Each handler starts with the scope check."""

import re

import frappe
from frappe import _

from usa_compliance import tin
from usa_compliance.scope import US_COUNTRY, is_us_company
from usa_compliance.sources import load_data

ZIP_ERROR = "A US ZIP code has 5 digits, or 5 + 4 (80202-1234)."


def zip_patterns() -> list[str]:
	# SRC: SRC-STL-05 section 222; SRC-STL-04 Appendix B
	return [row["pattern"] for row in load_data("usps_zip_format")["rows"]]


def is_valid_zip(value: str | None) -> bool:
	return any(re.fullmatch(p.strip("^$"), (value or "").strip(), re.ASCII) for p in zip_patterns())


def state_codes() -> dict[str, str]:
	# SRC: SRC-STL-04 Appendix B
	return {row["code"]: row["name"] for row in load_data("usps_state_codes")["rows"] if row["in_app_list"]}


def validate_address(doc, method=None):
	"""A US address stores the USPS state code and a valid ZIP code.

	It acts only on a site with a US company. A changed State that maps to a code sets the code,
	so an import or an API call that sets State is kept. The ZIP is checked only when it is new or
	changed, so an old address with another format can still be edited."""
	if doc.country != US_COUNTRY or not frappe.db.exists("Company", {"country": US_COUNTRY}):
		return
	state_code = state_code_of(doc.state)
	state_changed = doc.is_new() or doc.has_value_changed("state")
	if state_changed and doc.state and not state_code and doc.state != doc.get("us_state_code"):
		frappe.throw(
			_("{0} is not a US state. Select the state in State (USPS code).").format(doc.state),
			title=_("US Address"),
		)
	if state_code and state_changed:
		doc.us_state_code = state_code
	elif not doc.get("us_state_code"):
		doc.us_state_code = state_code
	if doc.get("us_state_code"):
		doc.state = doc.us_state_code
	zip_changed = doc.is_new() or doc.has_value_changed("pincode")
	if zip_changed and doc.pincode and not is_valid_zip(doc.pincode):
		frappe.throw(_("A US ZIP code has 5 digits, or 5 + 4 (80202-1234)."), title=_("US Address"))


def state_code_of(text: str | None) -> str | None:
	"""The USPS code of a state written as its code or its name ("co", "Colorado")."""
	value = (text or "").strip().lower()
	for code, name in state_codes().items():
		if value in (code.lower(), name.lower()):
			return code
	return None


def tax_return_of(classification: str | None) -> str | None:
	# SRC: SRC-ITR-01 SRC-ITR-02 SRC-ITR-03 SRC-ITR-04 page 1 titles
	for row in load_data("tax_classifications")["rows"]:
		if row["classification"] == classification:
			return row["return_form"]
	return None


def validate_company(doc, method=None):
	"""The tax return follows the classification; the EIN is checked and stored masked."""
	if doc.country != US_COUNTRY:
		return
	doc.us_tax_return = tax_return_of(doc.get("us_tax_classification"))
	ein = doc.get("us_ein")
	if ein and not set(ein) <= {"*"}:
		doc.us_ein = tin.validate_tin(ein, tin.EIN)
		doc.us_ein_masked = tin.mask_tin(doc.us_ein, tin.EIN)
	elif not ein:
		doc.us_ein_masked = None


@frappe.whitelist(methods=["GET"])
def get_company_ein(company: str) -> str:
	"""The full EIN, for a Tax Manager only (spec section 4.4)."""
	frappe.has_permission("Company", "read", company, throw=True)
	if not tin.can_see_full_tin():
		frappe.throw(_("Only a Tax Manager can see the full EIN."), frappe.PermissionError, title=_("US Tax"))
	if not is_us_company(company):
		return ""
	from frappe.utils.password import get_decrypted_password

	return get_decrypted_password("Company", company, "us_ein", raise_exception=False) or ""
