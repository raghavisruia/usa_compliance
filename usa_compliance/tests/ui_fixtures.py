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
