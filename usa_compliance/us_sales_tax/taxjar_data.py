"""MIG-02: the exemption data of the TaxJar app (`taxjar_exemption_type`, exempt regions) becomes
Exemption Certificate drafts. The TaxJar data is only read, never changed."""

import frappe
from frappe import _

from usa_compliance.us_sales_tax.provider import TaxJarProvider

# The TaxJar exemption type of a customer and the reason of the certificate
REASONS = {"Wholesale": "Resale", "Government": "State or local government", "Other": "Other"}


@frappe.whitelist(methods=["GET"])
def get_taxjar_exemptions(company: str) -> list[dict]:
	"""The customers that the TaxJar app marks exempt and that have no certificate of the company."""
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("Customer", "read", throw=True)
	provider = TaxJarProvider()
	if not provider.installed() or not frappe.db.has_column("Customer", "taxjar_exemption_type"):
		return []
	rows = []
	for customer in frappe.get_list(
		"Customer",
		filters={"taxjar_exemption_type": ["not in", ["", "Non Exempt"]]},
		pluck="name",
	):
		if frappe.db.exists("Exemption Certificate", {"customer": customer, "company": company}):
			continue
		data = provider.exemption_data(customer)
		if data.get("exemption_type") and data["exemption_type"] != "Non Exempt":
			rows.append({"customer": customer, **data})
	return rows


@frappe.whitelist(methods=["POST"])
def make_certificate_drafts(company: str, customers: list[str] | str | None = None) -> list[str]:
	"""An Exemption Certificate draft for each customer of the list: the states and the reason from
	the TaxJar data; the user adds the number, the dates and the file."""
	frappe.has_permission("Exemption Certificate", "create", throw=True)
	wanted = set(frappe.parse_json(customers) if isinstance(customers, str) else customers or [])
	made = []
	for row in get_taxjar_exemptions(company):
		if wanted and row["customer"] not in wanted:
			continue
		if not row["states"]:
			continue
		doc = frappe.get_doc(
			{
				"doctype": "Exemption Certificate",
				"customer": row["customer"],
				"company": company,
				"reason": REASONS.get(row["exemption_type"], "Other"),
				"form": "SST F0003",
				"issued_on": frappe.utils.nowdate(),
				"taxjar_exemption_type": row["exemption_type"],
				"received": 0,
				"states": [{"state": state} for state in row["states"]],
				"notes": _("Draft from the TaxJar data: add the certificate number, dates and file."),
			}
		)
		doc.flags.from_taxjar = True
		doc.insert()
		made.append(doc.name)
	return made
