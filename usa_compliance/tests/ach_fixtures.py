"""Fixtures of the P05 tests (ACH, Positive Pay, payment controls). Fictitious bank numbers that pass
the ABA check (spec section 0.7); fixed dates; fixed document names, so the golden files hold."""

import frappe

from usa_compliance.tests.payee_fixtures import make_supplier, payee_company

BANK = "_Test ACH Bank"
COMPANY_ROUTING = "123456780"
COMPANY_ACCOUNT_NO = "000123456789"
MODE = "_Test ACH"
GOLDEN_DIR = frappe.get_app_path("usa_compliance", "tests", "golden", "2026")


def golden(name: str) -> str:
	with open(f"{GOLDEN_DIR}/{name}", encoding="utf-8", newline="") as fh:
		return fh.read()


def bank():
	if not frappe.db.exists("Bank", BANK):
		frappe.get_doc({"doctype": "Bank", "bank_name": BANK}).insert(ignore_permissions=True)
	return BANK


def ledger(name: str) -> str:
	company = payee_company()
	existing = frappe.db.get_value("Account", {"company": company, "account_name": name})
	if existing:
		return existing
	parent = frappe.db.get_value(
		"Account", {"company": company, "account_type": "Bank", "is_group": 1}
	) or frappe.db.get_value("Account", {"company": company, "account_name": "Bank Accounts", "is_group": 1})
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"account_type": "Bank",
				"parent_account": parent,
				"company": company,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def company_bank_account(name: str = "_T ACH Company", **values) -> tuple[str, str]:
	"""A US company bank account set up for ACH and Positive Pay; returns (bank account, ledger)."""
	account = ledger(name)
	existing = frappe.db.get_value("Bank Account", {"account": account})
	if existing:
		return existing, account
	doc = frappe.get_doc(
		{
			"doctype": "Bank Account",
			"account_name": name,
			"bank": bank(),
			"is_company_account": 1,
			"company": payee_company(),
			"account": account,
			"bank_account_no": COMPANY_ACCOUNT_NO,
			"us_routing_number": COMPANY_ROUTING,
			"us_account_type": "Checking",
			"us_ach_company_id": "1234567890",
			"us_ach_company_name": "TEST PAYER CO",
			"us_ach_immediate_origin": "1234567890",
			"us_ach_destination_name": "TEST BANK",
			"us_ach_origin_name": "TEST PAYER CO",
			"us_ach_cutoff_time": "14:00:00",
			"bank_file_format": "NACHA",
			**values,
		}
	).insert(ignore_permissions=True)
	return doc.name, account


def party_bank_account(party_type, party, account_name, routing, account_no, account_type="Checking") -> str:
	name = f"{account_name} - {bank()}"
	if frappe.db.exists("Bank Account", name):
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": account_name,
				"bank": bank(),
				"party_type": party_type,
				"party": party,
				"us_routing_number": routing,
				"bank_account_no": account_no,
				"us_account_type": account_type,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def supplier(name: str) -> str:
	return make_supplier(name, report_1099=0)


def employee(name: str = "_T-ACH-EMP", first_name: str = "_Test ACH Employee") -> str:
	if not frappe.db.exists("Employee", name):
		frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": first_name,
				"gender": frappe.db.get_value("Gender", {}, "name") or "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": "2020-01-01",
				"company": payee_company(),
				"status": "Active",
			}
		).insert(ignore_permissions=True, set_name=name)
	return name


def mode() -> str:
	if not frappe.db.exists("Mode of Payment", MODE):
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": MODE, "type": "Bank"}).insert(
			ignore_permissions=True
		)
	return MODE


def bill(party: str, amount: float, bill_no: str, posting_date: str = "2026-03-02") -> str:
	company = payee_company()
	doc = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": company,
			"supplier": party,
			"bill_no": bill_no,
			"posting_date": posting_date,
			"bill_date": posting_date,
			"set_posting_time": 1,
			"items": [
				{
					"item_name": "Test service",
					"description": "Test service",
					"qty": 1,
					"rate": amount,
					"uom": "Nos",
					"expense_account": frappe.db.get_value(
						"Account", {"company": company, "root_type": "Expense", "is_group": 0}
					),
				}
			],
		}
	).insert(ignore_permissions=True)
	doc.submit()
	return doc.name


def ach_payment(
	name, invoice, company_bank, ledger_account, party_bank, posting_date="2026-03-03", submit=True, **values
):
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	doc = get_payment_entry("Purchase Invoice", invoice)
	doc.update(
		{
			"posting_date": posting_date,
			"paid_from": ledger_account,
			"bank_account": company_bank,
			"party_bank_account": party_bank,
			"mode_of_payment": mode(),
			"reference_no": name,
			"reference_date": posting_date,
			**values,
		}
	)
	doc.insert(ignore_permissions=True, set_name=name)
	if submit:
		doc.submit()
	return doc


def payment_order(company_bank, payments, posting_date="2026-03-02", submit=True):
	doc = frappe.get_doc(
		{
			"doctype": "Payment Order",
			"payment_order_type": "Payment Entry",
			"company": payee_company(),
			"company_bank_account": company_bank,
			"posting_date": posting_date,
			"references": [
				{
					"reference_doctype": "Payment Entry",
					"reference_name": p.name,
					"amount": p.paid_amount,
					"supplier": p.party if p.party_type == "Supplier" else None,
					"bank_account": p.party_bank_account,
					"account": p.paid_to,
					"mode_of_payment": p.mode_of_payment,
				}
				for p in payments
			],
		}
	).insert(ignore_permissions=True)
	if submit:
		doc.submit()
	return doc


def make_user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	frappe.get_doc("User", email).add_roles(*roles)
	return email


def set_bank_detail_control(on: bool, hold_days: int = 0):
	"""Only the two rows of tabSingles: a save of the whole Accounts Settings rewrites all its rows,
	which a concurrent writer of tabSingles can deadlock with."""
	frappe.db.set_single_value(
		"Accounts Settings",
		{"bank_detail_change_control": 1 if on else 0, "bank_detail_hold_days": hold_days},
	)
