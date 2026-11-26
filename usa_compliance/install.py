"""Install, migrate and uninstall steps (idempotent, MIG-04).

Each step that install adds has its reverse in uninstall.py.
"""

import frappe

APP_ROLES = ("Tax Manager",)


def before_install():
	make_roles()


def after_install():
	after_migrate()


def after_migrate():
	from usa_compliance.sources import sync_source_documents
	from usa_compliance.tax_year import sync_shipped_values

	make_roles()
	save_default_settings()
	sync_source_documents()
	sync_shipped_values()


def save_default_settings():
	"""Store the defaults of USA Compliance Settings once, so that the form opens as saved."""
	if not frappe.db.get_singles_dict("USA Compliance Settings"):
		frappe.get_single("USA Compliance Settings").save(ignore_permissions=True)


CREATED_ROLES_KEY = "usa_compliance_created_roles"


def make_roles():
	"""Create the app roles. A role that install creates is recorded, so uninstall removes only those."""
	created = set(frappe.parse_json(frappe.db.get_default(CREATED_ROLES_KEY) or "[]"))
	for role in APP_ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(
				ignore_permissions=True
			)
			created.add(role)
	frappe.db.set_default(CREATED_ROLES_KEY, frappe.as_json(sorted(created)))
