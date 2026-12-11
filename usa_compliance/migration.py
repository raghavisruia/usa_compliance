"""Fields that a QuickBooks migration app maps into the app (LOC-08, DEC-043).

A QuickBooks Online vendor has the flag "Vendor1099" (track payments for 1099) and a tax ID. The
migration app calls `qbo_vendor_fields` for each vendor and sets the returned fields on the
Supplier; `save_qbo_tax_id` keeps the tax ID on the US Tax tab of the Supplier (encrypted, masked).
"""

import frappe

from usa_compliance import tin


def qbo_vendor_fields(vendor: dict) -> dict:
	"""The Supplier fields of a QBO vendor: "Report on Form 1099" from its 1099 flag."""
	return {"us_report_1099": 1 if vendor.get("Vendor1099") else 0}


def save_qbo_tax_id(supplier: str, vendor: dict) -> str | None:
	"""The tax ID of the vendor on the US Tax tab of the Supplier, when the vendor has one and the
	supplier has no tax form yet. There is no signed date: it is a W-9 that is not signed, so backup
	withholding applies until the payee signs a W-9 (W-9 Request). Returns the supplier."""
	from usa_compliance.us_payee_tax.payee_fields import PREFIX

	tax_id = (vendor.get("TaxIdentifier") or "").strip()
	if not tax_id or frappe.db.get_value("Supplier", supplier, PREFIX + "form"):
		return None
	doc = frappe.get_doc("Supplier", supplier)
	doc.update(
		{
			PREFIX + "legal_name": vendor.get("CompanyName") or vendor.get("DisplayName") or supplier,
			PREFIX + "form": "W-9",
			PREFIX + "tin_type": tin.tin_type_of(tax_id),
			PREFIX + "tin": tax_id,
		}
	)
	doc.save(ignore_permissions=True)
	return doc.name
