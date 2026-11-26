"""Custom fields of the app on standard DocTypes (spec section 6.2, UX-01).

Each field has the prefix us_, an insert_after and a depends_on that shows it only for a US
company (or a US address). install.py creates them, uninstall.py removes exactly these.
"""

US_ADDRESS = "eval:doc.country=='United States'"
US_COMPANY = "eval:doc.country=='United States'"


def get_custom_fields() -> dict:
	from usa_compliance.sources import load_data

	state_codes = [row["code"] for row in load_data("usps_state_codes")["rows"] if row["in_app_list"]]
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
