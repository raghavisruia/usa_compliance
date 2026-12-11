"""Remove what install.py added outside the app DocTypes (MIG-04)."""

import frappe

from usa_compliance.install import CREATED_ROLES_KEY


def before_uninstall():
	from usa_compliance.tax_year import REMOVED_KEY
	from usa_compliance.workspace import remove_accounting_rows, remove_app_shell, remove_us_sidebar

	remove_created_roles()
	frappe.defaults.clear_default(REMOVED_KEY)
	remove_accounting_rows()
	remove_us_sidebar()
	remove_app_shell()
	remove_custom_fields()
	remove_payee_permissions()
	remove_property_setters()
	restore_print_defaults()
	clear_app_keys()


def clear_app_keys():
	"""The defaults that the app keeps, so that a new install starts again."""
	from usa_compliance.install import COPIED_1099_KEY
	from usa_compliance.us_payee_tax.withholding import APP_CATEGORIES_KEY

	for key in (COPIED_1099_KEY, APP_CATEGORIES_KEY):
		frappe.defaults.clear_default(key)


def restore_core_1099_field():
	"""The custom field irs_1099 that install removed (MIG-01)."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_field

	from usa_compliance.install import CORE_1099_FIELD_KEY

	definition = frappe.parse_json(frappe.db.get_default(CORE_1099_FIELD_KEY) or "null")
	if definition and not frappe.db.exists("Custom Field", {"dt": "Supplier", "fieldname": "irs_1099"}):
		keep = ("fieldname", "fieldtype", "label", "insert_after", "options", "default", "description")
		create_custom_field("Supplier", {k: definition.get(k) for k in keep if definition.get(k) is not None})
	frappe.defaults.clear_default(CORE_1099_FIELD_KEY)


def remove_payee_permissions():
	from usa_compliance.us_payee_tax.payee_fields import PAYEE_DOCTYPES, PREFIX, remove_permissions

	remove_permissions()
	# The encrypted TIN of each payee is kept in __Auth, not in the field.
	frappe.db.delete("__Auth", {"doctype": ("in", PAYEE_DOCTYPES), "fieldname": PREFIX + "tin"})


def remove_custom_fields():
	from usa_compliance.custom_fields import get_custom_fields

	# The core field irs_1099 comes back with the 1099 flags of the app.
	restore_core_1099_field()
	if frappe.db.has_column("Supplier", "irs_1099") and frappe.db.has_column("Supplier", "us_report_1099"):
		supplier = frappe.qb.DocType("Supplier")
		frappe.qb.update(supplier).set(supplier.irs_1099, supplier.us_report_1099).run()

	# The encrypted EIN of each company is kept in __Auth, not in the field.
	frappe.db.delete("__Auth", {"doctype": "Company", "fieldname": "us_ein"})
	for doctype, fields in get_custom_fields().items():
		for field in fields:
			name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": field["fieldname"]})
			if name:
				frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)


def remove_property_setters():
	from usa_compliance.custom_fields import PROPERTY_SETTERS

	for ps in PROPERTY_SETTERS:
		frappe.db.delete(
			"Property Setter",
			{
				"doc_type": ps["doctype"],
				"field_name": ps["fieldname"],
				"property": ps["property"],
				"value": ps["value"],
			},
		)
	restore_old_property_setters()


def restore_old_property_setters():
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	from usa_compliance.custom_fields import PROPERTY_SETTERS
	from usa_compliance.install import OLD_PROPERTY_SETTERS_KEY, WRITTEN_PROPERTY_SETTERS_KEY

	for key, value in frappe.parse_json(frappe.db.get_default(OLD_PROPERTY_SETTERS_KEY) or "{}").items():
		doctype, fieldname, prop = key.split(".")
		current = {"doc_type": doctype, "field_name": fieldname, "property": prop}
		# Only where the app value was still in place (and is now removed); an admin value stays.
		if not frappe.db.exists("Property Setter", current):
			kind = next(
				(ps.get("property_type", "Code") for ps in PROPERTY_SETTERS if ps["fieldname"] == fieldname),
				"Code",
			)
			make_property_setter(doctype, fieldname, prop, value, kind, validate_fields_for_doctype=False)
	frappe.defaults.clear_default(OLD_PROPERTY_SETTERS_KEY)
	frappe.defaults.clear_default(WRITTEN_PROPERTY_SETTERS_KEY)


def restore_print_defaults():
	"""Put back each default that install changed (install.set_us_print_defaults)."""
	from usa_compliance.install import CHANGED_DEFAULTS_KEY

	changed = frappe.parse_json(frappe.db.get_default(CHANGED_DEFAULTS_KEY) or "[]")
	if "use_country_page_size" in changed:
		frappe.db.set_single_value("Print Settings", "use_country_page_size", 0)
	if "usd_unit" in changed and frappe.db.get_value("Currency", "USD", "money_in_words_unit") == "Dollars":
		frappe.db.set_value("Currency", "USD", "money_in_words_unit", None)
	frappe.defaults.clear_default(CHANGED_DEFAULTS_KEY)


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
