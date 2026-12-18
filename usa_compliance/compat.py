"""Release ERPNext compatibility (branch release-v16-compatible).

The main branch of USA Compliance runs on ERPNext `us-accounting-final`, which adds core DocTypes
such as Cheque, Cheque Book and Bank File, the Company accounting method, and more. Release ERPNext
v16 has none of these. On such a site the app installs every part that does not need them, and
skips the custom fields, property setters and setup steps of the parts that do.
"""

import frappe


def doctype_exists(doctype: str) -> bool:
	return bool(frappe.db.exists("DocType", doctype))


def has_core_extensions() -> bool:
	"""True on ERPNext `us-accounting-final`: its Bank File and Cheque DocTypes exist."""
	return doctype_exists("Bank File") and doctype_exists("Cheque")


def existing_only(fields_by_doctype: dict) -> dict:
	"""The custom fields of the DocTypes that exist on this site."""
	return {dt: fields for dt, fields in fields_by_doctype.items() if doctype_exists(dt)}
