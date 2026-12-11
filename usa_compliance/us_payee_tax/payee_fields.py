"""The payee tax fields of Supplier and Shareholder: the W-9 or W-8 on file, the TIN, TIN Matching,
backup withholding and B-notices (PTP-01 to PTP-06). They are on a "US Tax" tab of the party.

Permission levels: Supplier already uses level 1 for core fields, so the app uses its own levels.
Level 4 holds the payee tax fields, level 5 the TIN Matching result and the IRS notice (only a Tax
Manager changes them), level 6 the foreign TIN (only a Tax Manager sees it).
"""

from itertools import pairwise

import frappe

from usa_compliance.custom_fields import US_PAYEE_AREA

PAYEE_DOCTYPES = ("Supplier", "Shareholder")
PREFIX = "us_"
FIELDS_LEVEL = 4
MANAGER_LEVEL = 5
SECRET_LEVEL = 6

# (role, permlevel, write). Tax Manager also gets read and write at level 0, so that it can save
# the party.
PERMISSIONS = [
	("Tax Manager", 0, 1),
	("System Manager", FIELDS_LEVEL, 1),
	("Tax Manager", FIELDS_LEVEL, 1),
	("Accounts Manager", FIELDS_LEVEL, 1),
	("Accounts User", FIELDS_LEVEL, 0),
	("System Manager", MANAGER_LEVEL, 1),
	("Tax Manager", MANAGER_LEVEL, 1),
	("Accounts Manager", MANAGER_LEVEL, 0),
	("Accounts User", MANAGER_LEVEL, 0),
	("System Manager", SECRET_LEVEL, 1),
	("Tax Manager", SECRET_LEVEL, 1),
]


def payee_tax_fields() -> dict:
	"""The custom fields of each payee doctype, in order on the tab."""
	return {doctype: chained(field_list()) for doctype in PAYEE_DOCTYPES}


def chained(fields: list[dict]) -> list[dict]:
	for previous, field in pairwise(fields):
		field["insert_after"] = previous["fieldname"]
	return fields


def setup_permissions():
	"""Add the roles of the payee tax fields to Supplier and Shareholder (idempotent)."""
	from frappe.permissions import add_permission, update_permission_property

	for doctype in PAYEE_DOCTYPES:
		for role, level, write in PERMISSIONS:
			if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": level}):
				add_permission(doctype, role, level)
			if write:
				update_permission_property(doctype, role, level, "write", 1, validate=False)


def remove_permissions():
	"""Remove the rows of levels 4 to 6; the level 0 row of Tax Manager goes with the role."""
	frappe.db.delete(
		"Custom DocPerm",
		{"parent": ("in", PAYEE_DOCTYPES), "permlevel": ("in", [FIELDS_LEVEL, MANAGER_LEVEL, SECRET_LEVEL])},
	)
	for doctype in PAYEE_DOCTYPES:
		frappe.clear_cache(doctype=doctype)


def field_list() -> list[dict]:
	return [
		{
			"fieldname": "us_tax_tab",
			"fieldtype": "Tab Break",
			"label": "US Tax",
			"depends_on": US_PAYEE_AREA,
			"permlevel": 4,
		},
		{
			"fieldname": "us_tax_form_section",
			"fieldtype": "Section Break",
			"label": "Tax Form",
			"permlevel": 4,
		},
		{
			"fieldname": "us_legal_name",
			"fieldtype": "Data",
			"label": "Name (as on the tax return)",
			"permlevel": 4,
			"no_copy": 1,
			"mandatory_depends_on": "eval:doc.us_form",
		},
		{
			"fieldname": "us_business_name",
			"fieldtype": "Data",
			"label": "Business Name",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_form",
			"fieldtype": "Select",
			"label": "Form",
			"options": "\nW-9\nW-8BEN\nW-8BEN-E",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_signed_on",
			"fieldtype": "Date",
			"label": "Signed On",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_form_file",
			"fieldtype": "Attach",
			"label": "Signed Form",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_payee_id",
			"fieldtype": "Data",
			"label": "Payee ID",
			"read_only": 1,
			"no_copy": 1,
			"permlevel": 4,
			"description": "The account ID of the payee in IRS TIN Matching files and the seed of its Form 1042-S identifier",
		},
		{
			"depends_on": "eval:doc.us_form=='W-9'",
			"fieldname": "us_w9_section",
			"fieldtype": "Section Break",
			"label": "W-9",
			"permlevel": 4,
		},
		{
			"fieldname": "us_federal_tax_classification",
			"fieldtype": "Select",
			"label": "Federal Tax Classification",
			"options": "\nIndividual/sole proprietor\nC corporation\nS corporation\nPartnership\nTrust/estate\nLLC (C corporation)\nLLC (S corporation)\nLLC (partnership)\nOther",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"depends_on": "eval:doc.us_federal_tax_classification=='Other'",
			"description": "The classification the payee wrote next to Other (line 3a)",
			"fieldname": "us_other_classification",
			"fieldtype": "Data",
			"label": "Other Classification",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"default": "0",
			"description": "Line 3b of Form W-9",
			"fieldname": "us_has_foreign_owners",
			"fieldtype": "Check",
			"label": "Foreign Partners Owners or Beneficiaries",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_exempt_payee_code",
			"fieldtype": "Data",
			"label": "Exempt Payee Code",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_fatca_code",
			"fieldtype": "Data",
			"label": "FATCA Exemption Code",
			"permlevel": 4,
			"no_copy": 1,
		},
		{"fieldname": "us_column_break_w9", "fieldtype": "Column Break", "permlevel": 4},
		{
			"fieldname": "us_tin_type",
			"fieldtype": "Select",
			"label": "TIN Type",
			"options": "\nEIN\nSSN\nITIN",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "Shown in full only to a Tax Manager",
			"fieldname": "us_tin",
			"fieldtype": "Password",
			"label": "TIN",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_tin_masked",
			"fieldtype": "Data",
			"label": "TIN (masked)",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"depends_on": "eval:doc.us_form!='W-9'",
			"fieldname": "us_w8_section",
			"fieldtype": "Section Break",
			"label": "W-8",
			"permlevel": 4,
		},
		{
			"fieldname": "us_w8_country",
			"fieldtype": "Link",
			"label": "Country of Residence",
			"options": "Country",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_chapter3_status",
			"fieldtype": "Data",
			"label": "Chapter 3 Status",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_chapter4_status",
			"fieldtype": "Data",
			"label": "Chapter 4 Status",
			"permlevel": 4,
			"no_copy": 1,
		},
		{"fieldname": "us_column_break_w8", "fieldtype": "Column Break", "permlevel": 4},
		{
			"fieldname": "us_treaty_article",
			"fieldtype": "Data",
			"label": "Treaty Article",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_treaty_rate",
			"fieldtype": "Percent",
			"label": "Treaty Rate",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_foreign_tin",
			"fieldtype": "Data",
			"label": "Foreign TIN",
			"permlevel": 6,
			"description": "Shown only to a Tax Manager",
			"no_copy": 1,
		},
		{
			"description": "The end of the third calendar year after the signature (W-8 instructions)",
			"fieldname": "us_expires_on",
			"fieldtype": "Date",
			"label": "Expires On",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "Box 1 of Form 1042-S for payments to this payee (Instructions for Form 1042-S, Appendix A)",
			"fieldname": "us_income_code_1042s",
			"fieldtype": "Select",
			"label": "Form 1042-S Income Code",
			"options": "\n10 Industrial royalties\n12 Other royalties (for example, copyright, software, broadcasting, endorsement payments)\n14 Real property income and natural resources royalties\n17 Compensation for independent personal services\n23 Other income",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "Box 3a when no tax is withheld (Appendix B)",
			"fieldname": "us_ch3_exemption_code",
			"fieldtype": "Select",
			"label": "Chapter 3 Exemption Code",
			"options": "\n01 Effectively connected income\n02 Exempt or reduced withholding under IRC\n03 Income is not from U.S. sources\n04 Exempt or reduced withholding under tax treaty",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "Box 4a (Appendix B)",
			"fieldname": "us_ch4_exemption_code",
			"fieldtype": "Select",
			"label": "Chapter 4 Exemption Code",
			"options": "\n16 Excluded nonfinancial payment\n21 Other payment not subject to chapter 4 withholding",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_match_section",
			"fieldtype": "Section Break",
			"label": "TIN Matching and Backup Withholding",
			"permlevel": 4,
		},
		{
			"fieldname": "us_tin_match_status",
			"fieldtype": "Select",
			"label": "TIN Match Status",
			"options": "\nNot checked\nMatched\nNot matched\nNot issued\nInvalid request",
			"permlevel": 5,
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "us_tin_match_date",
			"fieldtype": "Date",
			"label": "TIN Match Date",
			"permlevel": 5,
			"read_only": 1,
			"no_copy": 1,
		},
		{
			"fieldname": "us_tin_match_code",
			"fieldtype": "Data",
			"label": "TIN Match Code",
			"permlevel": 5,
			"read_only": 1,
			"no_copy": 1,
		},
		{"fieldname": "us_column_break_match", "fieldtype": "Column Break", "permlevel": 4},
		{
			"default": "0",
			"description": "Set by the app from the W-9 and the IRS notice. An open B-notice applies only to the company that got it.",
			"fieldname": "us_backup_withholding",
			"fieldtype": "Check",
			"label": "Backup Withholding",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_backup_withholding_reason",
			"fieldtype": "Select",
			"label": "Reason",
			"options": "\nNo TIN\nW-9 not signed\nIRS notice",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"default": "0",
			"description": "The IRS notified that this payee is subject to backup withholding (or the payee crossed out item 2 of the W-9). Only a Tax Manager can change it.",
			"fieldname": "us_irs_notice",
			"fieldtype": "Check",
			"label": "IRS Notice of Backup Withholding",
			"permlevel": 5,
			"no_copy": 1,
		},
		{
			"fieldname": "us_b_notices",
			"fieldtype": "Table",
			"label": "B-Notices",
			"options": "US B-Notice",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_delivery_section",
			"fieldtype": "Section Break",
			"label": "Delivery and State",
			"permlevel": 4,
		},
		{
			"default": "0",
			"fieldname": "us_e_delivery_consent",
			"fieldtype": "Check",
			"label": "Consent to Electronic 1099",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_e_delivery_consent_on",
			"fieldtype": "Date",
			"label": "Consent Date",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "Each company furnishes its own Copy B: the consent counts only for this company",
			"fieldname": "us_e_delivery_company",
			"fieldtype": "Link",
			"label": "Consent Given To",
			"options": "Company",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "The disclosure the payee saw before the consent (Pub 1099, Electronic recipient statements)",
			"fieldname": "us_e_delivery_disclosure",
			"fieldtype": "Data",
			"label": "Disclosure Shown",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
		{"fieldname": "us_column_break_delivery", "fieldtype": "Column Break", "permlevel": 4},
		{
			"fieldname": "us_state_withholding_rule",
			"fieldtype": "Link",
			"label": "State Withholding Rule",
			"options": "US State Withholding Rule",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"description": "The 2-letter state of residence of the payee",
			"fieldname": "us_nonresident_state",
			"fieldtype": "Data",
			"label": "Resident State",
			"permlevel": 4,
			"no_copy": 1,
		},
		{
			"fieldname": "us_w8_alerted_on",
			"fieldtype": "Date",
			"hidden": 1,
			"label": "Expiry Alert Sent On",
			"read_only": 1,
			"permlevel": 4,
			"no_copy": 1,
		},
	]
