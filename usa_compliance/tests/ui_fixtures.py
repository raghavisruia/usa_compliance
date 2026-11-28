"""Users of the UI check (spec section 13.4). Test site only: the gate calls this before the UI check.

Run: bench --site usa-compliance.localhost execute usa_compliance.tests.ui_fixtures.make_ui_fixtures
"""

import frappe

PASSWORD = "Ui-Check-2026!usa"
US_COMPANY = "Ridgeline Outfitters Inc"
INDIA_COMPANY = "UI Check India Pvt Ltd"
ACCOUNTS = ["Accounts Manager", "Accounts User"]
# key: (email, roles, default company, language)
USERS = {
	"administrator": ("ui.admin@example.com", ["System Manager", "Tax Manager", *ACCOUNTS], US_COMPANY, "en"),
	"tax_manager": ("ui.taxmanager@example.com", ["Tax Manager", *ACCOUNTS], US_COMPANY, "en"),
	"accounts_manager": ("ui.accountsmanager@example.com", ACCOUNTS, US_COMPANY, "en"),
	"accounts_user": ("ui.accountsuser@example.com", ["Accounts User"], US_COMPANY, "en"),
	"india_user": ("ui.india@example.com", ACCOUNTS, INDIA_COMPANY, "en"),
	"us_terms_user": ("ui.usterms@example.com", ["Purchase User", *ACCOUNTS], US_COMPANY, "en-US"),
}


def make_ui_fixtures():
	if not frappe.conf.allow_tests:
		frappe.throw("UI fixtures run only on a site with allow_tests.", title="USA Compliance UI check")
	make_india_company()
	# The state that install gives a US site; a test may have changed it.
	frappe.db.set_single_value("Print Settings", "use_country_page_size", 1)
	for email, roles, company, language in USERS.values():
		make_user(email, roles, company, language)
	make_payee_fixtures()
	make_check_fixtures()
	make_payment_fixtures()
	make_draft_payment_without_w9()
	# The gate runs this once, outside a request, before a browser reads the users.
	frappe.db.commit()  # nosemgrep


UI_PAYEE = "UI Check Payee Without W-9"
# The W-9 link of the UI check: a fixed test token on the test site only.
UI_W9_TOKEN = "ui-check-w9-token"


def make_payee_fixtures():
	"""A 1099 supplier with no W-9 (the strip of PTP-02) and an open W-9 link (the form of PTP-03)."""
	from frappe.utils import add_days, now_datetime

	from usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request import token_hash

	if not frappe.db.exists("Supplier", UI_PAYEE):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": UI_PAYEE,
				"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
				"us_report_1099": 1,
			}
		).insert(ignore_permissions=True)
	frappe.db.delete("W-9 Request", {"party": UI_PAYEE})
	request = frappe.new_doc("W-9 Request")
	request.update(
		{
			"party_type": "Supplier",
			"party": UI_PAYEE,
			"email": "ui.payee@example.com",
			"status": "Sent",
			"company": US_COMPANY,
		}
	)
	request.token_hash = token_hash(UI_W9_TOKEN)
	request.sent_on = now_datetime()
	request.expires_on = add_days(now_datetime(), 30)
	request.set_new_name()
	request.db_insert()


def make_india_company():
	if not frappe.db.exists("Company", INDIA_COMPANY):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": INDIA_COMPANY,
				"abbr": "UICI",
				"country": "India",
				"default_currency": "INR",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)


def make_user(email, roles, company, language):
	from frappe.utils.password import update_password

	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.language = language
	user.set("roles", [{"role": role} for role in roles])
	user.save(ignore_permissions=True)
	frappe.defaults.set_user_default("company", company, email)
	update_password(email, PASSWORD)


UI_CHECK_PAYMENT = "UI-CHECK-PAY-0001"


def make_check_fixtures():
	"""A US bank account on blank stock with a cheque book, the US voucher layout and its print format,
	and one check payment with a fixed name: the print view of the check (P04, CHK-01 to CHK-04)."""
	from erpnext.accounts.doctype.cheque_print_template.cheque_print_template import (
		create_or_update_cheque_print_format,
	)

	from usa_compliance.us_banking import checks

	ledger = frappe.db.get_value("Account", {"company": US_COMPANY, "account_name": "UI Check Bank Ledger"})
	if not ledger:
		parent = frappe.db.get_value(
			"Account", {"company": US_COMPANY, "account_name": "Bank Accounts", "is_group": 1}
		)
		ledger = (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "UI Check Bank Ledger",
					"account_type": "Bank",
					"parent_account": parent,
					"company": US_COMPANY,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	if not frappe.db.exists("Bank", "UI Check Bank"):
		frappe.get_doc({"doctype": "Bank", "bank_name": "UI Check Bank"}).insert(ignore_permissions=True)
	bank_account = frappe.db.get_value("Bank Account", {"account": ledger, "is_company_account": 1})
	if not bank_account:
		bank_account = (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "UI Check Account",
					"bank": "UI Check Bank",
					"is_company_account": 1,
					"company": US_COMPANY,
					"account": ledger,
					"us_routing_number": "123456780",
					"us_check_stock": "Blank",
					"us_micr_on_us": "1234567890",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
	if not frappe.db.exists("Cheque Book", {"bank_account": bank_account, "docstatus": 1}):
		book = frappe.get_doc(
			{
				"doctype": "Cheque Book",
				"bank_account": bank_account,
				"cheque_start_no": "009001",
				"cheque_end_no": "009050",
			}
		).insert(ignore_permissions=True)
		book.submit()
	checks.make_us_template()
	if not frappe.db.exists("Print Format", checks.US_TEMPLATE):
		create_or_update_cheque_print_format(checks.US_TEMPLATE)
	if frappe.db.exists("Payment Entry", UI_CHECK_PAYMENT):
		return
	for mode in checks.CHECK_MODES:
		if frappe.db.exists("Mode of Payment", mode):
			frappe.db.set_value("Mode of Payment", mode, "requires_cheque_book", 1)
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	bill = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": US_COMPANY,
			"supplier": UI_PAYEE,
			"posting_date": "2026-11-02",
			"set_posting_time": 1,
			"bill_no": "UI-BILL-1",
			"items": [
				{
					"item_name": "UI check service",
					"description": "UI check service",
					"qty": 1,
					"rate": 1250.5,
					"uom": "Nos",
					"expense_account": frappe.db.get_value(
						"Account", {"company": US_COMPANY, "root_type": "Expense", "is_group": 0}
					),
				}
			],
		}
	).insert(ignore_permissions=True)
	bill.submit()
	payment = get_payment_entry("Purchase Invoice", bill.name)
	payment.update(
		{
			"paid_from": ledger,
			"bank_account": bank_account,
			"mode_of_payment": "Check" if frappe.db.exists("Mode of Payment", "Check") else "Cheque",
			"cheque_book": frappe.db.get_value("Cheque Book", {"bank_account": bank_account, "docstatus": 1}),
			"reference_no": None,
			"reference_date": "2026-11-02",
			"posting_date": "2026-11-02",
		}
	)
	payment.insert(ignore_permissions=True, set_name=UI_CHECK_PAYMENT)
	payment.submit()


UI_CHECK_BANK_ACCOUNT = "UI Check Account - UI Check Bank"


def make_payment_fixtures():
	"""P05: the Positive Pay presets, and the UI check bank account set up for ACH and Positive Pay
	(fictitious numbers), so the pages of payment runs and Positive Pay show their cards."""
	from usa_compliance.us_banking.doctype.positive_pay_template.positive_pay_template import make_presets

	make_presets()
	doc = frappe.get_doc("Bank Account", UI_CHECK_BANK_ACCOUNT)
	doc.update(
		{
			"bank_account_no": doc.bank_account_no or "000123456789",
			"us_account_type": doc.us_account_type or "Checking",
			"us_ach_company_id": doc.us_ach_company_id or "1234567890",
			"us_positive_pay_template": doc.us_positive_pay_template or "First Horizon, fixed width",
		}
	)
	doc.save(ignore_permissions=True)


UI_PAYMENT_WITHOUT_W9 = "UI-PAY-WITHOUT-W9"


def make_draft_payment_without_w9():
	"""A draft Payment Entry to the payee without a W-9 (the strip of PTP-02). A saved draft opens
	with its party: a new form filled from the route can lose the party to the party type event."""
	if frappe.db.exists("Payment Entry", UI_PAYMENT_WITHOUT_W9):
		return
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	bill = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"company": US_COMPANY,
			"supplier": UI_PAYEE,
			"posting_date": "2026-11-03",
			"set_posting_time": 1,
			"bill_no": "UI-BILL-W9",
			"items": [
				{
					"item_name": "UI check service",
					"description": "UI check service",
					"qty": 1,
					"rate": 400,
					"uom": "Nos",
					"expense_account": frappe.db.get_value(
						"Account", {"company": US_COMPANY, "root_type": "Expense", "is_group": 0}
					),
				}
			],
		}
	).insert(ignore_permissions=True)
	bill.submit()
	payment = get_payment_entry("Purchase Invoice", bill.name)
	payment.update({"reference_no": "UI-W9", "reference_date": "2026-11-03", "posting_date": "2026-11-03"})
	payment.insert(ignore_permissions=True, set_name=UI_PAYMENT_WITHOUT_W9)
