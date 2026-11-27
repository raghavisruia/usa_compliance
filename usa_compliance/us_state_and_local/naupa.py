"""SL-01: the NAUPA II file of an Unclaimed Property Report.

The layout of each record comes from data/naupa_ii.json (SRC-STL-01): 625 positions, a numeric field
right-justified and zero filled with the decimals assumed, a character field left-justified and space
filled, each record ended by CR/LF. The file has one HOLDER record, one PROPERTY record for each item
and one SUMINFO record. A field that the app has no value for is zero (numeric) or spaces.

Names and addresses keep only A-Z, 0-9, spaces and "&" (the acceptable values of the layout).
"""

import re

import frappe
from frappe import _
from frappe.utils import flt, getdate

from usa_compliance.sources import load_data

SOFTWARE = "USA COMPLIANCE"
CREATOR = "FRAPPE TECHNOLOGIES"
CREATOR_CONTACT = "developers@frappe.io"


def layout() -> dict:
	return {r["record"]: r for r in load_data("naupa_ii")["tables"]["records"]}


def separator() -> str:
	return next(r["value"] for r in load_data("naupa_ii")["tables"]["rules"] if r["rule"] == "separator")


def type_meanings() -> dict:
	return {r["code"]: r["meaning"] for r in load_data("naupa_ii")["tables"]["property_types"]}


def clean(value) -> str:
	text = str(value or "").upper()
	text = re.sub(r"[^A-Z0-9& ]+", " ", text)
	return re.sub(r" +", " ", text).strip()


def digits(value) -> str:
	return re.sub(r"\D", "", str(value or ""))


def cents(amount) -> int:
	return round(flt(amount) * 100)


def record(name: str, values: dict) -> str:
	"""One record of the layout. `values` maps a field ID to its value; numeric values are integers
	(amounts in cents) or digit strings."""
	spec = layout()[name]
	out = []
	for field in spec["fields"]:
		value = values.get(field["field"])
		length = field["length"]
		if field["type"] == "N":
			text = digits(value) if value not in (None, "") else ""
			if len(text) > length:
				frappe.throw(
					_("NAUPA field {0} has {1} digits; it takes {2}.").format(
						field["field"], len(text), length
					),
					title=_("NAUPA II file"),
				)
			out.append(text.rjust(length, "0"))
		else:
			text = str(value or "")
			out.append(text[:length].ljust(length))
	line = "".join(out)
	if len(line) != spec["length"]:
		frappe.throw(
			_("NAUPA record {0} has {1} positions.").format(name, len(line)), title=_("NAUPA II file")
		)
	return line


def address_values(address: str | None) -> dict:
	if not address:
		return {}
	a = frappe.db.get_value(
		"Address",
		address,
		["address_line1", "address_line2", "city", "us_state_code", "state", "pincode", "country"],
		as_dict=True,
	)
	if not a:
		return {}
	return {
		"line1": clean(a.address_line1),
		"line2": clean(a.address_line2),
		"city": clean(a.city),
		# A foreign state has no 2-letter code of the layout: it stays empty
		"state": (a.us_state_code or (a.state if a.state and len(a.state) == 2 else "")).upper()
		if a.country in (None, "", "United States")
		else "",
		"zip": digits(a.pincode)[:9],
		"country": country_code(a.country),
	}


def holder_ein(company: str) -> str:
	from frappe.utils.password import get_decrypted_password

	return digits(get_decrypted_password("Company", company, "us_ein", raise_exception=False))


def check_holder(report):
	"""HOLDER-TAXID is mandatory: the file needs the 9-digit EIN of the company."""
	if len(holder_ein(report.company)) != 9:
		frappe.throw(
			_("Enter the EIN of {0}: the NAUPA II file needs it.").format(frappe.bold(report.company)),
			title=_("NAUPA II file"),
		)


def country_code(country: str | None) -> str:
	"""ISO 3166 alpha-3 code of a country (the appendix of the layout): USA when empty."""
	import pycountry

	if not country or country == "United States":
		return "USA"
	code = frappe.db.get_value("Country", country, "code")
	match = pycountry.countries.get(alpha_2=(code or "").upper()) if code else None
	if not match:
		frappe.throw(_("No ISO country code for {0}.").format(country), title=_("NAUPA II file"))
	return match.alpha_3


def holder_values(report) -> dict:
	from frappe.contacts.doctype.address.address import get_company_address

	company = report.company
	ein = holder_ein(company)
	address = address_values(get_company_address(company).get("company_address"))
	contact = frappe.get_cached_value("Company", company, "us_unclaimed_contact")
	user = (
		frappe.db.get_value("User", contact, ["full_name", "phone", "mobile_no", "email"], as_dict=True)
		if contact
		else None
	)
	phone = digits(
		(user and (user.phone or user.mobile_no)) or frappe.get_cached_value("Company", company, "phone_no")
	)[-10:]
	return {
		"TR-CODE": "1",
		"HOLDER-TAXID": digits(ein),
		"HOLDER-TAXID-EXT": "0001",
		"HOLDER-RPT-YEAR": str(report.report_year),
		# Page 5 of the source: "R" for a remittance report, "T" for a test file
		"HOLDER-RPT-TYPE": "T" if report.report_type == "Test" else "R",
		"HOLDER-RPT-NUMBER": f"{int(report.report_number or 1):02d}",
		"HOLDER-RPT-FORMAT": "R",
		"HOLDER-NAME": clean(company),
		"HOLDER-CITY": address.get("city"),
		"HOLDER-STATE": address.get("state"),
		"HOLDER-CONTACT1-NAME": clean(user.full_name if user else company),
		"HOLDER-CONTACT1-ADDR1": address.get("line1"),
		"HOLDER-CONTACT1-ADDR2": address.get("line2"),
		"HOLDER-CONTACT1-CITY": address.get("city"),
		"HOLDER-CONTACT1-STATE": address.get("state"),
		"HOLDER-CONTACT1-ZIP": address.get("zip"),
		"HOLDER-CONTACT1-COUNTRY": address.get("country") or "USA",
		"HOLDER-CONTACT1-TEL-AC": phone[:3] if len(phone) == 10 else "",
		"HOLDER-CONTACT1-TEL-NBR": phone[3:] if len(phone) == 10 else "",
		"HOLDER-CONTACT1-EMAIL": (user.email if user else "") or "",
	}


def owner_name(item) -> dict:
	"""A business name in the last-name field with PROP-NAME-ID "C"; an individual split in parts."""
	kind = None
	if item.party_type in ("Supplier", "Customer"):
		field = "supplier_type" if item.party_type == "Supplier" else "customer_type"
		kind = frappe.db.get_value(item.party_type, item.party, field)
	name = clean(item.owner_name or item.party)
	if item.party_type == "Employee" or kind == "Individual":
		parts = name.split(" ")
		return {
			"PROP-NAME-ID": "",
			"PROP-OWNER-NAME-LAST": parts[-1],
			"PROP-OWNER-NAME-FIRST": " ".join(parts[:-1][:1]),
			"PROP-OWNER-NAME-MIDDLE": " ".join(parts[1:-1]),
		}
	if name.startswith("THE "):
		name = name[4:] + " THE"
	return {"PROP-NAME-ID": "C", "PROP-OWNER-NAME-LAST": name}


def owner_tin(item) -> str:
	"""The TIN of the owner from its Payee Tax Profile, when it is stored (PROP-OWNER-TAXID)."""
	from frappe.utils.password import get_decrypted_password

	profile = frappe.db.get_value("Payee Tax Profile", {"party_type": item.party_type, "party": item.party})
	tin = (
		get_decrypted_password("Payee Tax Profile", profile, "tin", raise_exception=False)
		if profile
		else None
	)
	tin = digits(tin)
	return tin if len(tin) == 9 else ""


def property_values(item, sequence: int, remit: bool) -> dict:
	address = address_values(item.owner_address)
	last = getdate(item.last_activity_date)
	amount = cents(item.amount)
	return {
		"TR-CODE": "2",
		"PROP-SEQUENCE-NUMBER": str(sequence),
		"PROP-OWNER-TYPE": "P",
		**owner_name(item),
		"PROP-OWNER-ADDRESS1": address.get("line1"),
		"PROP-OWNER-ADDRESS2": address.get("line2"),
		"PROP-OWNER-CITY": address.get("city"),
		"PROP-OWNER-STATE": address.get("state"),
		"PROP-OWNER-ZIP": address.get("zip"),
		"PROP-OWNER-COUNTRY": address.get("country") or "USA",
		"PROP-OWNER-TAXID": owner_tin(item),
		"PROP-ST-TRANS-DATE-CCYY": f"{last.year:04d}",
		"PROP-ST-TRANS-DATE-MM": f"{last.month:02d}",
		"PROP-ST-TRANS-DATE-DD": f"{last.day:02d}",
		"PROP-PROPERTY-TYPE": item.property_type,
		"PROP-AMOUNT-REPORTED": amount,
		"PROP-DEDUCTION-AMOUNT": 0,
		"PROP-AMOUNT-ADVERTISED": 0,
		"PROP-ADDITION-AMOUNT": 0,
		"PROP-DELETION-AMOUNT": 0,
		"PROP-AMOUNT-REMITTED": amount if remit else 0,
		"PROP-INTEREST-FLAG": "N",
		"PROP-CHECK-NUMBER": clean(item.get("cheque_no")),
		"PROP-DESCRIPTION": clean(type_meanings().get(item.property_type)),
		"PROP-RELATIONSHIP-CODE": "SO",
		"PROP-OWNER-TYPE-CODE": "OT",
	}


def app_version() -> str:
	from usa_compliance import __version__

	return __version__


def build(report) -> str:
	"""The text of the NAUPA II file of the report."""
	remit = report.report_type == "Remittance"
	lines = [record("holder", holder_values(report))]
	for i, item in enumerate(report.items, start=1):
		lines.append(record("property", property_values(item, i, remit)))
	total = sum(cents(i.amount) for i in report.items)
	lines.append(
		record(
			"summary",
			{
				"TR-CODE": "9",
				"SUMM-NBR-OF-RECORDS": str(len(lines) + 1),
				"SUMM-NBR-OF-PROPERTIES": str(len(report.items)),
				"SUMM-AMOUNT-REPORTED": total,
				"SUMM-DEDUCTION-AMOUNT": 0,
				"SUMM-AMOUNT-ADVERTISED": 0,
				"SUMM-ADDITION-AMOUNT": 0,
				"SUMM-DELETION-AMOUNT": 0,
				"SUMM-AMOUNT-REMITTED": total if remit else 0,
				"SUMM-NEGATIVE-REPORT": "" if report.items else "Y",
				"SUMM-SOFTWARE-VERSION": f"{SOFTWARE} {app_version()}",
				"SUMM-CREATOR": CREATOR,
				"SUMM-CREATOR-CONTACT": CREATOR_CONTACT,
			},
		)
	)
	sep = separator()
	return sep.join(lines) + sep
