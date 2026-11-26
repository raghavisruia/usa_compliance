"""Users of the UI check (spec section 13.4). Test site only: the gate calls this before the UI check.

Run: bench --site usa-compliance.localhost execute usa_compliance.tests.ui_fixtures.make_ui_fixtures
"""

import frappe

PASSWORD = "Ui-Check-2026!usa"
USERS = {
	"administrator": (
		"ui.admin@example.com",
		["System Manager", "Tax Manager", "Accounts Manager", "Accounts User"],
	),
	"tax_manager": ("ui.taxmanager@example.com", ["Tax Manager", "Accounts Manager", "Accounts User"]),
	"accounts_manager": ("ui.accountsmanager@example.com", ["Accounts Manager", "Accounts User"]),
	"accounts_user": ("ui.accountsuser@example.com", ["Accounts User"]),
}


def make_ui_fixtures():
	if not frappe.conf.allow_tests:
		frappe.throw("UI fixtures run only on a site with allow_tests.", title="USA Compliance UI check")
	from frappe.utils.password import update_password

	for _key, (email, roles) in USERS.items():
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": email.split("@")[0],
					"send_welcome_email": 0,
				}
			).insert(ignore_permissions=True)
		else:
			user = frappe.get_doc("User", email)
		user.set("roles", [{"role": role} for role in roles])
		user.save(ignore_permissions=True)
		update_password(email, PASSWORD)
	frappe.db.commit()
