"""Install, migrate and uninstall steps (idempotent, MIG-04).

Each step that install adds has its reverse in uninstall.py.
"""

import frappe

APP_ROLES = ("Tax Manager",)


def before_install():
	make_roles()


def after_install():
	from usa_compliance.maintenance.data_notice import mark_all_shown

	# MNT-11: a new site shows no notice of the records of the release it starts with
	mark_all_shown()
	after_migrate()


def after_migrate():
	from usa_compliance.tax_year import sync_shipped_values
	from usa_compliance.us_payee_tax.withholding import setup_withholding
	from usa_compliance.workspace import make_us_sidebar, remove_accounting_rows, sync_app_shell

	make_roles()
	save_default_settings()
	sync_shipped_values()
	make_custom_fields()
	set_default_retention()
	sync_unclaimed_rules()
	notify_data_update()
	set_us_print_defaults()
	copy_core_1099_flags()
	setup_payee_permissions()
	setup_withholding()
	make_positive_pay_presets()
	make_nexus_rules()
	make_tax_lines()
	make_tax_book()
	make_us_sidebar()
	remove_accounting_rows()
	sync_app_shell()


def setup_payee_permissions():
	"""The roles of the US Tax tab of Supplier and Shareholder (us_payee_tax/payee_fields.py)."""
	from usa_compliance.us_payee_tax.payee_fields import setup_permissions

	setup_permissions()


def make_tax_book():
	"""FA-01: the federal tax book, only on a site with a US company and the area turned on (the
	settings make it when the area is turned on later)."""
	from usa_compliance.scope import area_enabled
	from usa_compliance.us_tax_depreciation.assets import make_tax_book_for_site

	make_tax_book_for_site(area_enabled("tax_depreciation"))


def make_tax_lines():
	from usa_compliance.us_income_tax.tax_lines import sync_tax_lines

	sync_tax_lines()


def make_nexus_rules():
	from usa_compliance.us_sales_tax.nexus import make_rules

	make_rules()


def make_positive_pay_presets():
	from usa_compliance.us_banking.doctype.positive_pay_template.positive_pay_template import make_presets

	make_presets()


def copy_core_1099_flags():
	"""MIG-01, C12: us_report_1099 replaces the core field irs_1099 of the ERPNext US setup. Once,
	on the first install or migrate with the field: a supplier with the core flag gets the app flag,
	and the core custom field goes (its column and values stay; uninstall makes the field again). A
	later change of the app flag stays."""
	has_columns = frappe.db.has_column("Supplier", "irs_1099") and frappe.db.has_column(
		"Supplier", "us_report_1099"
	)
	if has_columns and not frappe.db.get_default(COPIED_1099_KEY):
		frappe.db.set_value("Supplier", {"irs_1099": 1, "us_report_1099": 0}, "us_report_1099", 1)
		frappe.db.set_default(COPIED_1099_KEY, "1")
	# A site that copied the flags in an earlier version kept the field: it goes now, once.
	field = frappe.db.get_value("Custom Field", {"dt": "Supplier", "fieldname": "irs_1099"})
	if field and frappe.db.get_default(COPIED_1099_KEY):
		definition = frappe.get_doc("Custom Field", field).as_dict(no_default_fields=True)
		definition.pop("hidden", None)
		frappe.db.set_default(CORE_1099_FIELD_KEY, frappe.as_json(definition))
		frappe.delete_doc("Custom Field", field, ignore_permissions=True, force=True)
	# The property setter of an earlier version that hid the field.
	for name in frappe.get_all(
		"Property Setter",
		{"doc_type": "Supplier", "field_name": "irs_1099", "property": "hidden"},
		pluck="name",
	):
		frappe.delete_doc("Property Setter", name, ignore_permissions=True, force=True)


def make_custom_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	from usa_compliance.compat import existing_only
	from usa_compliance.custom_fields import get_custom_fields

	# Release ERPNext has no Bank File or Cheque: their fields are skipped (compat.py).
	create_custom_fields(existing_only(get_custom_fields()), ignore_validate=True)
	make_property_setters()


def make_property_setters():
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	from usa_compliance.custom_fields import PROPERTY_SETTERS

	old = frappe.parse_json(frappe.db.get_default(OLD_PROPERTY_SETTERS_KEY) or "{}")
	written = set(frappe.parse_json(frappe.db.get_default(WRITTEN_PROPERTY_SETTERS_KEY) or "[]"))
	from usa_compliance.compat import doctype_exists

	for ps in PROPERTY_SETTERS:
		if not doctype_exists(ps["doctype"]):
			continue
		key = f"{ps['doctype']}.{ps['fieldname']}.{ps['property']}"
		value = frappe.db.get_value(
			"Property Setter",
			{"doc_type": ps["doctype"], "field_name": ps["fieldname"], "property": ps["property"]},
			"value",
		)
		if value == ps["value"]:
			written.add(key)
			continue
		if key in written:
			# The app wrote it once, and the admin changed or removed it later: keep that.
			continue
		if value is not None:
			old[key] = value
		written.add(key)
		make_property_setter(
			ps["doctype"],
			ps["fieldname"],
			ps["property"],
			ps["value"],
			ps.get("property_type", "Code"),
			validate_fields_for_doctype=False,
		)
	frappe.db.set_default(OLD_PROPERTY_SETTERS_KEY, frappe.as_json(old))
	frappe.db.set_default(WRITTEN_PROPERTY_SETTERS_KEY, frappe.as_json(sorted(written)))


CHANGED_DEFAULTS_KEY = "usa_compliance_changed_defaults"
COPIED_1099_KEY = "usa_compliance_copied_irs_1099"
# The core custom field irs_1099 that install removed, made again by uninstall.
CORE_1099_FIELD_KEY = "usa_compliance_core_irs_1099_field"
# The property setters of the admin that install replaced, put back by uninstall.
OLD_PROPERTY_SETTERS_KEY = "usa_compliance_old_property_setters"
# The property setters that install wrote once; a later change of the admin stays.
WRITTEN_PROPERTY_SETTERS_KEY = "usa_compliance_written_property_setters"
# The Frappe default size. A site with another size chose it, and keeps it.
OLD_PAGE_SIZE = "A4"


def set_us_print_defaults():
	"""LOC-01 and LOC-05, once, where the site has no choice of its own: the paper size follows the
	country of the company of each document (only where the size is still the default A4), and a check writes USD as "Dollars". It runs only the
	first time, so a later choice of the admin stays. Each change is recorded for uninstall."""
	if frappe.db.get_default(CHANGED_DEFAULTS_KEY) is not None:
		return
	changed = set()
	page_size = frappe.db.get_single_value("Print Settings", "pdf_page_size")
	# Release Frappe has neither field (compat.py): the step skips what the site does not have.
	has_country_size = frappe.get_meta("Print Settings").has_field("use_country_page_size")
	if (
		has_country_size
		and not frappe.db.get_single_value("Print Settings", "use_country_page_size")
		and page_size
		in (
			None,
			"",
			OLD_PAGE_SIZE,
		)
	):
		frappe.db.set_single_value("Print Settings", "use_country_page_size", 1)
		changed.add("use_country_page_size")
	if (
		frappe.get_meta("Currency").has_field("money_in_words_unit")
		and frappe.db.exists("Currency", "USD")
		and not frappe.db.get_value("Currency", "USD", "money_in_words_unit")
	):
		frappe.db.set_value("Currency", "USD", "money_in_words_unit", "Dollars")
		changed.add("usd_unit")
	frappe.db.set_default(CHANGED_DEFAULTS_KEY, frappe.as_json(sorted(changed)))


def save_default_settings():
	"""Store the defaults of USA Compliance Settings once, so that the form opens as saved. A field
	that a later version adds gets its default once, on the first migrate with it."""
	doctype = "USA Compliance Settings"
	if not frappe.db.get_singles_dict(doctype):
		frappe.get_single(doctype).save(ignore_permissions=True)
		return
	stored = set(frappe.db.get_singles_dict(doctype))
	for df in frappe.get_meta(doctype).fields:
		if df.default is not None and df.fieldname not in stored:
			frappe.db.set_single_value(doctype, df.fieldname, df.default)
	frappe.clear_document_cache(doctype, doctype)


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


def set_default_retention():
	"""OTH-03: the record retention periods of the sources, when the settings have none."""
	from usa_compliance.retention import set_default_rules

	set_default_rules()


def sync_unclaimed_rules():
	"""SL-01: the shipped Unclaimed Property Rule rows follow the stored data."""
	from usa_compliance.us_state_and_local.unclaimed import sync_shipped_rules

	sync_shipped_rules()


def notify_data_update():
	"""MNT-11: a notice to the Tax Managers for each new change record of the release."""
	from usa_compliance.maintenance.data_notice import notify

	notify()
