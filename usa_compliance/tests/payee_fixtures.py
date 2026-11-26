"""Fixtures of the payee tax tests. Fictitious names and TINs (DEC-031); fixed dates."""

import frappe

from usa_compliance.tests.utils import make_company

US_CO = "_Test Payee Tax Co"
DATE = "2026-06-15"
TEST_EIN = "04-5550001"
TEST_SSN = "123-55-0001"


def payee_company() -> str:
	return make_company(US_CO, abbr="_TPT")


def make_supplier(name: str, report_1099: int = 1, email: str | None = None) -> str:
	if not frappe.db.exists("Supplier", name):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": name,
				"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
				"us_report_1099": report_1099,
				"email_id": email,
			}
		).insert(ignore_permissions=True)
	return name


def make_profile(supplier: str, **values) -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Payee Tax Profile",
			"party_type": "Supplier",
			"party": supplier,
			"legal_name": f"{supplier} Legal",
			"form": "W-9",
			"tin_type": "EIN",
			"tin": TEST_EIN,
			"signed_on": "2026-01-10",
			**values,
		}
	)
	return doc.insert(ignore_permissions=True).name


def make_bill(company: str, supplier: str, amount: float, posting_date: str = DATE) -> str:
	expense = frappe.db.get_value(
		"Account", {"company": company, "root_type": "Expense", "is_group": 0}, "name"
	)
	doc = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": company,
			"supplier": supplier,
			"currency": frappe.get_cached_value("Company", company, "default_currency"),
			"posting_date": posting_date,
			"bill_date": posting_date,
			"set_posting_time": 1,
			"items": [
				{
					"item_name": "Test service",
					"description": "Test service",
					"qty": 1,
					"rate": amount,
					"expense_account": expense,
					"uom": "Nos",
				}
			],
		}
	)
	doc.insert(ignore_permissions=True)
	doc.submit()
	return doc.name


def pay(bill: str, posting_date: str = DATE):
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	doc = get_payment_entry("Purchase Invoice", bill)
	doc.posting_date = posting_date
	doc.reference_no = "TEST-1"
	doc.reference_date = posting_date
	return doc


def give_company_ein_and_address(company: str, ein: str = "04-5550009") -> str:
	"""The payer data of an IRIS file: an EIN and a primary US address of the company."""
	from frappe.utils.password import set_encrypted_password

	set_encrypted_password("Company", company, ein, "us_ein")
	names = frappe.get_all(
		"Dynamic Link",
		{"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
		pluck="parent",
	)
	if names:
		return names[0]
	return (
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": company,
				"address_type": "Billing",
				"address_line1": "100 Test Plaza",
				"city": "Denver",
				"country": "United States",
				"us_state_code": "CO",
				"pincode": "80202",
				"phone": "303-555-0100",
				"is_your_company_address": 1,
				"is_primary_address": 1,
				"links": [{"link_doctype": "Company", "link_name": company}],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)
