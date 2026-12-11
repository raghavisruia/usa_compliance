"""The payee tax data moves from the Payee Tax Profile doctype to the US Tax tab of its Supplier or
Shareholder (us_payee_tax/payee_fields.py), and the doctype goes.

For each profile: its fields go to the party with the prefix us_; its encrypted TIN, its B-notices
and its signed form file move to the party; its name becomes the payee ID of the party, so the TIN
Matching files and the Form 1042-S identifiers made before still name the same payee. Its address
becomes the primary Address of the party when the party has no address. A profile of an Employee
has no place on the party: the Error Log lists it.
"""

import frappe

from usa_compliance.us_payee_tax.payee_fields import PAYEE_DOCTYPES, PREFIX

OLD = "Payee Tax Profile"
# The profile fields that are not copied as they are.
NOT_COPIED = {
	"party_type",
	"party",
	"tin",
	"b_notices",
	"address_line1",
	"city",
	"state",
	"pincode",
	"country",
}


def execute():
	if not frappe.db.table_exists(OLD):
		return
	from usa_compliance.install import make_custom_fields

	make_custom_fields()
	skipped = []
	for profile in frappe.get_all(OLD, fields=["*"]):
		if profile.party_type in PAYEE_DOCTYPES and frappe.db.exists(profile.party_type, profile.party):
			move_profile(profile)
		else:
			skipped.append(f"{profile.name} ({profile.party_type} {profile.party})")
	if skipped:
		frappe.log_error(
			"USA Compliance: payee tax profiles not moved",
			"These profiles are not of a Supplier or a Shareholder, so they have no US Tax tab to move "
			"to. Enter their W-9 or W-8 again: " + ", ".join(skipped),
		)
	remove_old_doctype()


def move_profile(profile):
	party_type, party = profile.party_type, profile.party
	copied = [f.fieldname for f in frappe.get_meta(OLD).fields if f.fieldname not in NOT_COPIED]
	values = {PREFIX + field: profile.get(field) for field in copied if profile.get(field) is not None}
	values[PREFIX + "payee_id"] = profile.name
	values[PREFIX + "tin"] = profile.tin
	frappe.db.set_value(party_type, party, values, update_modified=False)
	frappe.db.sql(
		"update `__Auth` set doctype=%s, name=%s, fieldname=%s where doctype=%s and name=%s and fieldname='tin'",
		(party_type, party, PREFIX + "tin", OLD, profile.name),
	)
	frappe.db.sql(
		"update `tabUS B-Notice` set parent=%s, parenttype=%s, parentfield=%s where parent=%s and parenttype=%s",
		(party, party_type, PREFIX + "b_notices", profile.name, OLD),
	)
	move_links(profile.name, party_type, party)
	move_address(profile, party_type, party)
	set_backup_withholding(party_type, party)


def set_backup_withholding(party_type: str, party: str):
	"""The box again from the payee facts (patch b_notice_company cleared the old reason B-notice)."""
	from usa_compliance.us_payee_tax.payee_validation import PayeeRules

	doc = frappe.get_doc(party_type, party)
	PayeeRules(doc).set_backup_withholding()
	frappe.db.set_value(
		party_type,
		party,
		{
			field: doc.get(field)
			for field in (PREFIX + "backup_withholding", PREFIX + "backup_withholding_reason")
		},
		update_modified=False,
	)


def move_links(name: str, party_type: str, party: str):
	"""The signed form file and the W-8 expiry alerts of the profile now belong to the party."""
	frappe.db.set_value(
		"File",
		{"attached_to_doctype": OLD, "attached_to_name": name},
		{"attached_to_doctype": party_type, "attached_to_name": party},
		update_modified=False,
	)
	frappe.db.set_value(
		"Notification Log",
		{"document_type": OLD, "document_name": name},
		{"document_type": party_type, "document_name": party},
		update_modified=False,
	)


def move_address(profile, party_type: str, party: str):
	from usa_compliance.us_payee_tax.payee import primary_address_name

	if not (profile.address_line1 and profile.city) or primary_address_name(party_type, party):
		return
	doc = frappe.new_doc("Address")
	doc.update(
		{
			"address_title": party,
			"address_type": "Billing",
			"is_primary_address": 1,
			"address_line1": profile.address_line1,
			"city": profile.city,
			"state": profile.state,
			"pincode": profile.pincode,
			"country": profile.country or "United States",
		}
	)
	doc.append("links", {"link_doctype": party_type, "link_name": party})
	try:
		doc.insert(ignore_permissions=True)
	except frappe.ValidationError:
		frappe.log_error(
			"USA Compliance: payee address not moved",
			f"The address of the payee tax profile {profile.name} of {party_type} {party} did not pass "
			f"the Address checks. Add it to the {party_type}: {profile.address_line1}, {profile.city}, "
			f"{profile.state} {profile.pincode}",
		)


def remove_old_doctype():
	field = frappe.db.get_value("Custom Field", {"dt": "Supplier", "fieldname": "us_payee_tax_profile"})
	if field:
		frappe.delete_doc("Custom Field", field, ignore_permissions=True, force=True)
	frappe.delete_doc("DocType", OLD, ignore_permissions=True, force=True, ignore_missing=True)
