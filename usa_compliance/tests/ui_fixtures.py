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
	frappe.db.commit()  # nosemgrep: the gate runs this once, outside a request, before a browser reads the users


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
