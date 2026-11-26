"""Remove what install.py added outside the app DocTypes (MIG-04)."""

import frappe

from usa_compliance.install import CREATED_ROLES_KEY


def before_uninstall():
	from usa_compliance.tax_year import REMOVED_KEY

	remove_created_roles()
	frappe.defaults.clear_default(REMOVED_KEY)


def remove_created_roles():
	"""Remove the roles that install created, with their user and permission rows.

	A role that existed before install stays.
	"""
	for role in frappe.parse_json(frappe.db.get_default(CREATED_ROLES_KEY) or "[]"):
		frappe.db.delete("Has Role", {"role": role})
		frappe.db.delete("Custom DocPerm", {"role": role})
		if frappe.db.exists("Role", role):
			frappe.delete_doc("Role", role, force=True, ignore_permissions=True)
	frappe.defaults.clear_default(CREATED_ROLES_KEY)
