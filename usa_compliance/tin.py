"""US Taxpayer Identification Numbers: format, check and mask (LOC-04, spec section 4.4).

- EIN: XX-XXXXXXX. The first two digits are a valid prefix of the IRS list (data/ein_prefixes.json).
- SSN and ITIN: XXX-XX-XXXX. An ITIN starts with 9 and has its 4th and 5th digits in the IRS
  ranges (data/itin_format.json).
- A TIN shows masked ("**-***4567", "***-**-6789") except to a Tax Manager.
"""

import re

import frappe
from frappe import _

from usa_compliance.sources import load_data

EIN, SSN, ITIN = "EIN", "SSN", "ITIN"
TIN_ROLE = "Tax Manager"


def digits(value: str | None) -> str:
	return re.sub(r"[^0-9]", "", value or "")


def ein_prefixes() -> set[str]:
	# SRC: SRC-IRS-92 table "Valid EIN prefixes"
	return {row["prefix"] for row in load_data("ein_prefixes")["rows"]}


def itin_ranges() -> list[tuple[int, int]]:
	# SRC: SRC-IRS-93 Pub 1915 "What is an ITIN?"
	return [(row["from"], row["to"]) for row in load_data("itin_format")["rows"]]


def is_itin(number: str) -> bool:
	"""An ITIN starts with 9 and its 4th and 5th digits are in an IRS range."""
	if len(number) != 9 or not number.startswith("9"):
		return False
	group = int(number[3:5])
	return any(low <= group <= high for low, high in itin_ranges())


def tin_type_of(value: str) -> str | None:
	"""EIN when written XX-XXXXXXX; ITIN or SSN when written XXX-XX-XXXX or 9 digits that are an ITIN."""
	text = (value or "").strip()
	number = digits(text)
	if len(number) != 9:
		return None
	if re.fullmatch(r"[0-9]{2}-[0-9]{7}", text):
		return EIN
	if is_itin(number):
		return ITIN
	return SSN


def validate_tin(value: str, tin_type: str) -> str:
	"""Return the TIN in its standard format, or throw with the reason and the fix."""
	number = digits(value)
	title = _("Taxpayer Identification Number")
	if len(number) != 9:
		frappe.throw(
			_("A TIN has 9 digits. Enter it as XX-XXXXXXX (EIN) or XXX-XX-XXXX (SSN, ITIN)."), title=title
		)
	if tin_type == EIN:
		if number[:2] not in ein_prefixes():
			frappe.throw(
				_("{0} is not a valid EIN prefix of the IRS. Check the first two digits of the EIN.").format(
					number[:2]
				),
				title=title,
			)
	elif tin_type == ITIN:
		if not is_itin(number):
			frappe.throw(
				_(
					"An ITIN starts with 9 and has its 4th and 5th digits in the IRS ranges. Check the number."
				),
				title=title,
			)
	elif tin_type == SSN:
		if is_itin(number) or number.startswith("9"):
			frappe.throw(
				_("An SSN does not start with 9. A number that starts with 9 is an ITIN."), title=title
			)
	else:
		frappe.throw(_("Select the TIN type: EIN, SSN or ITIN."), title=title)
	return format_tin(number, tin_type)


def format_tin(value: str, tin_type: str) -> str:
	number = digits(value)
	if tin_type == EIN:
		return f"{number[:2]}-{number[2:]}"
	return f"{number[:3]}-{number[3:5]}-{number[5:]}"


def mask_tin(value: str | None, tin_type: str) -> str:
	"""Show only the last 4 digits."""
	number = digits(value)
	if len(number) != 9:
		return ""
	if tin_type == EIN:
		return f"**-***{number[5:]}"
	return f"***-**-{number[5:]}"


def can_see_full_tin(user: str | None = None) -> bool:
	return TIN_ROLE in frappe.get_roles(user)
