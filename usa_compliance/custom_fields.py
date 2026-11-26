"""Custom fields of the app on standard DocTypes (spec section 6.2, UX-01).

Each field has the prefix us_, an insert_after and a depends_on that shows it only for a US
company (or a US address). install.py creates them, uninstall.py removes exactly these.
"""

US_ADDRESS = "eval:doc.country=='United States'"
US_COMPANY = "eval:doc.country=='United States'"
# A party has no company: its fields show when the site has a US company with the payee area on
# (frappe.boot.usa_compliance, set by usa_compliance.boot).
US_PAYEE_AREA = "eval:(frappe.boot.usa_compliance || {}).payee_tax"
US_CHECKS_AREA = "eval:(frappe.boot.usa_compliance || {}).checks && doc.is_company_account"


def get_custom_fields() -> dict:
	from usa_compliance.sources import load_data

	state_codes = [row["code"] for row in load_data("usps_state_codes")["rows"] if row["in_app_list"]]
	from usa_compliance.us_information_returns.boxes import box_options

	boxes = "\n" + "\n".join(box_options())
	classifications = [row["classification"] for row in load_data("tax_classifications")["rows"]]
	return {
		"Address": [
			{
				"fieldname": "us_state_code",
				"fieldtype": "Select",
				"label": "State (USPS code)",
				"options": "\n" + "\n".join(state_codes),
				"insert_after": "state",
				"depends_on": US_ADDRESS,
				"description": "The 2-letter code of USPS Publication 28. It also sets the State field.",
			},
		],
		"Company": [
			{
				"fieldname": "us_tax_tab",
				"fieldtype": "Tab Break",
				"label": "US Tax",
				"insert_after": "default_scrap_warehouse",
				"depends_on": US_COMPANY,
			},
			{
				"fieldname": "us_tax_classification",
				"fieldtype": "Select",
				"label": "Tax Classification",
				"options": "\n" + "\n".join(classifications),
				"insert_after": "us_tax_tab",
				"depends_on": US_COMPANY,
			},
			{
				"fieldname": "us_tax_return",
				"fieldtype": "Data",
				"label": "Income Tax Return",
				"read_only": 1,
				"insert_after": "us_tax_classification",
				"depends_on": US_COMPANY,
				"description": "The federal income tax return that the tax classification implies.",
			},
			{
				"fieldname": "us_tax_ids_column",
				"fieldtype": "Column Break",
				"insert_after": "us_tax_return",
			},
			{
				"fieldname": "us_ein",
				"fieldtype": "Password",
				"no_copy": 1,
				"label": "EIN",
				"insert_after": "us_tax_ids_column",
				"depends_on": US_COMPANY,
				"description": "Employer Identification Number, XX-XXXXXXX. Shown in full only to a Tax Manager.",
			},
			{
				"fieldname": "us_ein_masked",
				"fieldtype": "Data",
				"no_copy": 1,
				"label": "EIN (masked)",
				"read_only": 1,
				"insert_after": "us_ein",
				"depends_on": US_COMPANY,
			},
		],
		"Account": [
			{
				"fieldname": "us_1099_box",
				"fieldtype": "Select",
				"label": "Default 1099 Box",
				"options": boxes,
				"insert_after": "account_type",
				"depends_on": US_PAYEE_AREA,
				"description": "Payments of bills booked to this account go in this box of the 1099 form of the supplier. A bill line can override it.",
			},
		],
		"Purchase Invoice Item": [
			{
				"fieldname": "us_1099_box",
				"fieldtype": "Select",
				"label": "1099 Box",
				"options": boxes,
				"insert_after": "expense_account",
				"depends_on": US_PAYEE_AREA,
				"description": "Empty: the default 1099 box of the expense account.",
				"print_hide": 1,
			},
		],
		"Bank Account": [
			{
				"fieldname": "us_routing_number",
				"fieldtype": "Data",
				"label": "ABA Routing Number",
				"insert_after": "branch_code",
				"depends_on": US_CHECKS_AREA,
				"length": 9,
				"description": "The 9-digit routing number of the bank. It prints in the MICR line of a check on blank stock.",
			},
			{
				"fieldname": "us_check_stock",
				"fieldtype": "Select",
				"label": "Check Stock",
				"options": "\nPre-printed\nBlank",
				"insert_after": "us_routing_number",
				"depends_on": US_CHECKS_AREA,
				"description": "Pre-printed stock has the bank line already; on blank stock the check prints the MICR line too.",
			},
			{
				"fieldname": "us_micr_on_us",
				"fieldtype": "Data",
				"label": "MICR On-Us Field",
				"insert_after": "us_check_stock",
				"depends_on": "eval:doc.us_check_stock=='Blank'",
				"description": "The account number as the bank prints it in the MICR line (the on-us field). Ask the bank for it.",
			},
		],
		"Mode of Payment": [
			{
				"fieldname": "us_payment_kind",
				"fieldtype": "Select",
				"label": "US Payment Kind",
				"options": "\nCard or payment processor",
				"insert_after": "type",
				"depends_on": US_PAYEE_AREA,
				"description": "A payment by card or through a payment processor is reported by the processor on Form 1099-K, so it is left out of Forms 1099-NEC and 1099-MISC.",
			},
		],
		"Supplier": [
			{
				"fieldname": "us_report_1099",
				"fieldtype": "Check",
				"label": "Report on Form 1099",
				"insert_after": "tax_id",
				"depends_on": US_PAYEE_AREA,
				"description": "The payments to this supplier go on Form 1099. Without a signed W-9, backup withholding applies.",
			},
			{
				"fieldname": "us_payee_tax_profile",
				"fieldtype": "Link",
				"options": "Payee Tax Profile",
				"label": "Payee Tax Profile",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "us_report_1099",
				"depends_on": US_PAYEE_AREA,
			},
		],
	}


# A US address shows the USPS code field in place of the free-text State field. The State field
# still shows while no code is set, so a name that maps to no code stays visible.
PROPERTY_SETTERS = [
	{
		"doctype": "Address",
		"fieldname": "state",
		"property": "depends_on",
		"value": "eval:doc.country!='United States' || !doc.us_state_code",
	},
]
