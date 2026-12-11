"""The payee tax record of a Supplier or a Shareholder.

The payee tax data is on the party itself (us_payee_tax/payee_fields.py). A party is a payee once its
tax form (us_form) is set. `Payee` reads the fields of the party by their short names (form,
tin_masked, b_notices) and reads the address from the primary Address of the party.
"""

import frappe
from frappe.utils.password import get_decrypted_password

from usa_compliance.us_payee_tax.payee_fields import PAYEE_DOCTYPES, PREFIX

# The short names of the payee tax fields (each is PREFIX + name on the party).
FIELDS = frozenset(
	{
		"legal_name",
		"business_name",
		"form",
		"signed_on",
		"form_file",
		"payee_id",
		"federal_tax_classification",
		"other_classification",
		"has_foreign_owners",
		"exempt_payee_code",
		"fatca_code",
		"tin_type",
		"tin_masked",
		"w8_country",
		"chapter3_status",
		"chapter4_status",
		"treaty_article",
		"treaty_rate",
		"foreign_tin",
		"expires_on",
		"income_code_1042s",
		"ch3_exemption_code",
		"ch4_exemption_code",
		"tin_match_status",
		"tin_match_date",
		"tin_match_code",
		"backup_withholding",
		"backup_withholding_reason",
		"irs_notice",
		"b_notices",
		"e_delivery_consent",
		"e_delivery_consent_on",
		"e_delivery_company",
		"e_delivery_disclosure",
		"state_withholding_rule",
		"nonresident_state",
		"w8_alerted_on",
	}
)
ADDRESS_FIELDS = ("address_line1", "city", "state", "pincode", "country")


class Payee:
	"""A read view of the payee tax fields of one party. Write to `doc` with the PREFIX names."""

	def __init__(self, doc):
		self.doc = doc

	@property
	def party_type(self) -> str:
		return self.doc.doctype

	@property
	def party(self) -> str:
		return self.doc.name

	def __getattr__(self, name):
		if name in FIELDS:
			return self.doc.get(PREFIX + name)
		if name in ADDRESS_FIELDS:
			return self.address().get(name)
		raise AttributeError(name)

	def tin(self) -> str:
		"""The full TIN. The caller checks that the user may see it."""
		return party_tin(self.party_type, self.party)

	def address(self) -> dict:
		if "_address" not in self.__dict__:
			self.__dict__["_address"] = primary_address(self.party_type, self.party)
		return self.__dict__["_address"]


def payee_of(party_type: str, party: str) -> Payee | None:
	"""The payee record of the party, or None when the party has no tax form on file."""
	if party_type not in PAYEE_DOCTYPES or not party:
		return None
	if not frappe.db.get_value(party_type, party, PREFIX + "form"):
		return None
	return Payee(frappe.get_doc(party_type, party))


def party_tin(party_type: str, party: str) -> str:
	return get_decrypted_password(party_type, party, PREFIX + "tin", raise_exception=False) or ""


def primary_address(party_type: str, party: str) -> dict:
	"""The primary (else the first) Address of the party, with the fields of a 1099 address."""
	name = primary_address_name(party_type, party)
	if not name:
		return {}
	return frappe.db.get_value("Address", name, ADDRESS_FIELDS, as_dict=True) or {}


def primary_address_name(party_type: str, party: str) -> str | None:
	from frappe.contacts.doctype.address.address import get_default_address

	name = None
	if party_type == "Supplier":
		name = frappe.db.get_value("Supplier", party, "supplier_primary_address")
	return name or get_default_address(party_type, party)


def get_payees(filters=None, fields=None, or_filters=None, order_by="modified desc", limit=None, check=True):
	"""The payees of all payee doctypes, as rows with the short field names and party_type and
	party. `filters` and `or_filters` are lists of [field, operator, value] or a dict with the short
	names. With `check`, only the rows the user can read (frappe.get_list)."""
	get = frappe.get_list if check else frappe.get_all
	rows = []
	for doctype in PAYEE_DOCTYPES:
		if check and not frappe.has_permission(doctype, "read"):
			continue
		rows += [
			frappe._dict(row, party_type=doctype)
			for row in get(
				doctype,
				filters=[[PREFIX + "form", "is", "set"], *long_filters(filters)],
				or_filters=long_filters(or_filters) or None,
				fields=["name as party", "modified", *(f"{PREFIX}{f} as {f}" for f in fields or [])],
				order_by=order_by,
				limit=limit,
			)
		]
	rows.sort(key=lambda row: row.modified, reverse=order_by.endswith("desc"))
	return rows[:limit] if limit else rows


def count_payees(filters=None, check=True) -> int:
	return len(get_payees(filters, check=check))


def long_filters(filters) -> list:
	if not filters:
		return []
	if isinstance(filters, dict):
		filters = [
			[key, *(value if isinstance(value, list | tuple) else ("=", value))]
			for key, value in filters.items()
		]
	return [[PREFIX + field, *rest] for field, *rest in filters]


def can_read_payees() -> bool:
	return any(frappe.has_permission(doctype, "read") for doctype in PAYEE_DOCTYPES)
