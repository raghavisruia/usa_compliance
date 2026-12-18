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
US_ACH_AREA = "eval:(frappe.boot.usa_compliance || {}).ach"
US_SALES_TAX_AREA = "eval:(frappe.boot.usa_compliance || {}).sales_tax"
US_INCOME_TAX_AREA = "eval:(frappe.boot.usa_compliance || {}).income_tax"
# An account of a US company, with the income tax area on
US_INCOME_TAX_ACCOUNT = (
	"eval:(frappe.boot.usa_compliance || {}).income_tax && "
	"((frappe.boot.usa_compliance || {}).us_companies || []).includes(doc.company)"
)
US_INCOME_TAX_COMPANY = "eval:doc.country=='United States' && (frappe.boot.usa_compliance || {}).income_tax"
# An asset of a US company, with the tax depreciation area on
US_DEPRECIATION_ASSET = (
	"eval:(frappe.boot.usa_compliance || {}).tax_depreciation && "
	"((frappe.boot.usa_compliance || {}).us_companies || []).includes(doc.company)"
)
US_DEPRECIATION_AREA = "eval:(frappe.boot.usa_compliance || {}).tax_depreciation"
US_ACH_COMPANY = "eval:(frappe.boot.usa_compliance || {}).ach && doc.is_company_account"
US_ACH_PARTY = "eval:(frappe.boot.usa_compliance || {}).ach && !doc.is_company_account"
# The routing number: of a company account for checks or ACH, of a party account for ACH
US_ROUTING = (
	"eval:((frappe.boot.usa_compliance || {}).checks && doc.is_company_account)"
	" || (frappe.boot.usa_compliance || {}).ach"
)


def get_custom_fields() -> dict:
	from usa_compliance.sources import load_data

	state_codes = [row["code"] for row in load_data("usps_state_codes")["rows"] if row["in_app_list"]]
	from usa_compliance.us_information_returns.boxes import box_options

	boxes = "\n" + "\n".join(box_options())
	classifications = [row["classification"] for row in load_data("tax_classifications")["rows"]]
	from usa_compliance.us_income_tax.book_tax import tag_options

	book_tax_tags = tag_options()
	from usa_compliance.us_tax_depreciation.macrs import class_options

	macrs_classes = class_options()
	fields = {
		"Address": [
			{
				"fieldname": "us_usps_verified_on",
				"fieldtype": "Datetime",
				"label": "USPS Verified On",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "pincode",
				"depends_on": "eval:doc.us_usps_verified_on",
				"description": "The date the user took the USPS form of the address for mailing.",
			},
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
		"Sales Invoice": [
			{
				"fieldname": "us_sales_tax_section",
				"fieldtype": "Section Break",
				"label": "US Sales Tax",
				"insert_after": "taxes",
				"depends_on": US_SALES_TAX_AREA,
				"collapsible": 1,
			},
			{
				"fieldname": "us_marketplace_sale",
				"fieldtype": "Check",
				"label": "Marketplace Facilitator Sale",
				"insert_after": "us_sales_tax_section",
				"depends_on": US_SALES_TAX_AREA,
				"description": "A marketplace facilitator collects the tax of this sale: no tax is charged, and the sale shows as a marketplace sale.",
			},
			{
				"fieldname": "us_exemption_certificate",
				"fieldtype": "Link",
				"options": "Exemption Certificate",
				"label": "Exemption Certificate Used",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "us_marketplace_sale",
				"depends_on": "eval:doc.us_exemption_certificate",
			},
			{
				"fieldname": "us_removed_taxes",
				"fieldtype": "Long Text",
				"label": "Sales Tax Rows Removed",
				"hidden": 1,
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "us_exemption_certificate",
				"description": "The sales tax rows that an exemption or a marketplace sale removed, so they come back when the invoice is taxable again.",
			},
		],
		"Purchase Invoice": [
			{
				"fieldname": "us_use_tax_section",
				"fieldtype": "Section Break",
				"label": "US Use Tax",
				"insert_after": "taxes",
				"depends_on": "eval:(frappe.boot.usa_compliance || {}).sales_tax && doc.us_use_tax_state",
				"collapsible": 1,
			},
			{
				"fieldname": "us_use_tax_state",
				"fieldtype": "Select",
				"label": "Use Tax",
				"options": "\nNot reviewed\nSelf-assessed\nNot taxable",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "us_use_tax_section",
				"depends_on": US_SALES_TAX_AREA,
				"in_standard_filter": 1,
			},
			{
				"fieldname": "us_use_tax_amount",
				"fieldtype": "Currency",
				"label": "Use Tax Amount",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "us_use_tax_state",
				"depends_on": US_SALES_TAX_AREA,
			},
			{
				"fieldname": "us_use_tax_base",
				"fieldtype": "Currency",
				"label": "Use Tax Base",
				"read_only": 1,
				"no_copy": 1,
				"hidden": 1,
				"insert_after": "us_use_tax_amount",
				"description": "The net amount that the use tax was assessed on (the goods kept at the assessment).",
			},
			{
				"fieldname": "us_use_tax_entry",
				"fieldtype": "Link",
				"options": "Journal Entry",
				"label": "Use Tax Journal Entry",
				"read_only": 1,
				"no_copy": 1,
				"depends_on": US_SALES_TAX_AREA,
				"insert_after": "us_use_tax_amount",
			},
		],
		"Company": [
			{
				"fieldname": "us_use_tax_payable_account",
				"fieldtype": "Link",
				"options": "Account",
				"label": "Use Tax Payable Account",
				"insert_after": "us_deposits_saved",
				"depends_on": US_COMPANY,
				"description": "The liability account that self-assessed use tax is credited to.",
			},
			{
				"fieldname": "us_use_tax_expense_account",
				"fieldtype": "Link",
				"options": "Account",
				"label": "Use Tax Expense Account",
				"insert_after": "us_use_tax_payable_account",
				"depends_on": US_COMPANY,
				"description": "The expense account of the use tax on stock items and fixed assets (their own accounts are the stock-received or asset accounts).",
			},
			{
				"fieldname": "us_sales_tax_provider",
				"fieldtype": "Select",
				"label": "US Sales Tax Provider",
				"options": "\nManual\nTaxJar",
				"insert_after": "us_use_tax_expense_account",
				"depends_on": US_COMPANY,
				"description": "Empty: TaxJar when the TaxJar app is installed, else Manual (a rate you enter).",
			},
			{
				"fieldname": "us_deposits_saved",
				"fieldtype": "Check",
				"label": "Bank Deposits Step Saved",
				"hidden": 1,
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "default_bank_account",
			},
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
			{
				"fieldname": "us_method_section",
				"fieldtype": "Section Break",
				"label": "Accounting Method",
				"insert_after": "us_ein_masked",
				"depends_on": US_INCOME_TAX_COMPANY,
				"collapsible": 1,
			},
			{
				"fieldname": "us_method_change_year",
				"fieldtype": "Int",
				"label": "Year of Method Change",
				"insert_after": "us_method_section",
				"depends_on": US_INCOME_TAX_COMPANY,
				"description": "The first tax year of a change of the accounting method (Form 3115).",
			},
			{
				"fieldname": "us_form_3115_state",
				"fieldtype": "Select",
				"label": "Form 3115",
				"options": "\nNot needed\nPrepared\nFiled",
				"insert_after": "us_method_change_year",
				"depends_on": US_INCOME_TAX_COMPANY,
			},
			{
				"fieldname": "us_de_minimis_limit",
				"fieldtype": "Currency",
				"label": "De Minimis Capitalization Limit",
				"insert_after": "us_form_3115_state",
				"depends_on": "eval:doc.country=='United States' && (frappe.boot.usa_compliance || {}).tax_depreciation",
				"options": "default_currency",
				"description": "A purchase at or below this amount for each item is an expense, not an asset (de minimis safe harbor). Empty: no limit.",
			},
			{
				"fieldname": "us_inventory_cash_method",
				"fieldtype": "Check",
				"label": "Inventory as Materials and Supplies (Section 471(c))",
				"insert_after": "us_de_minimis_limit",
				"depends_on": "eval:doc.country=='United States' && (frappe.boot.usa_compliance || {}).inventory_cash_method",
				"description": "Shown when the core has the cash basis inventory (C13).",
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
			{
				"fieldname": "us_tax_line",
				"fieldtype": "Link",
				"label": "US Tax Line",
				"options": "US Tax Line",
				"insert_after": "us_1099_box",
				"depends_on": US_INCOME_TAX_ACCOUNT,
				"description": "The line of the company's federal income tax return that the balance of this account goes on.",
			},
			{
				"fieldname": "us_book_tax_tag",
				"fieldtype": "Select",
				"label": "Book-Tax Difference",
				"options": "\n" + "\n".join(book_tax_tags),
				"insert_after": "us_tax_line",
				"depends_on": US_INCOME_TAX_ACCOUNT,
				"description": "The line of Schedule M-1 or M-2 that the amount of this account goes on.",
			},
			{
				"fieldname": "us_book_tax_percent",
				"fieldtype": "Percent",
				"label": "Book-Tax Part",
				"default": "100",
				"insert_after": "us_book_tax_tag",
				"depends_on": "eval:doc.us_book_tax_tag",
				"description": "The part of the amount that is a difference, for example 50 for meals. Empty or 0 is all of it.",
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
				"depends_on": US_ROUTING,
				"length": 9,
				"description": "The 9-digit routing number of the bank, with a valid check digit. It prints in the MICR line of a check on blank stock and goes in the ACH file.",
			},
			{
				"fieldname": "us_account_type",
				"fieldtype": "Select",
				"label": "Account Type (ACH)",
				"options": "\nChecking\nSavings",
				"insert_after": "us_routing_number",
				"depends_on": US_ACH_AREA,
				"description": "Checking or savings: it sets the transaction code of each ACH entry.",
			},
			{
				"fieldname": "us_check_stock",
				"fieldtype": "Select",
				"label": "Check Stock",
				"options": "\nPre-printed\nBlank",
				"insert_after": "us_account_type",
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
			{
				"fieldname": "us_positive_pay_template",
				"fieldtype": "Link",
				"options": "Positive Pay Template",
				"label": "Positive Pay Template",
				"insert_after": "us_micr_on_us",
				"depends_on": US_CHECKS_AREA,
				"description": "The layout of the check issue file that the bank reads (Positive Pay).",
			},
			{
				"fieldname": "us_positive_pay_send_rule",
				"fieldtype": "Select",
				"label": "Positive Pay Send Rule",
				"options": "Manual\nEach business day",
				"default": "Manual",
				"insert_after": "us_positive_pay_template",
				"depends_on": "eval:doc.us_positive_pay_template",
				"description": "Manual: make each file on the Positive Pay page. Each business day: the file of the checks issued or voided since the last file is made each morning, Monday to Friday; a Bank File Manager downloads it and sends it to the bank.",
			},
			*ach_bank_fields(),
		],
		# What a NACHA file does to the ACH state of party accounts, applied when it is downloaded
		"Bank File": [
			{
				"fieldname": "us_ach_marks",
				"fieldtype": "Long Text",
				"label": "ACH Account States",
				"insert_after": "reference_name",
				"read_only": 1,
				"hidden": 1,
				"no_copy": 1,
			},
		],
		"Payment Entry": [
			{
				"fieldname": "us_ach_entry_class",
				"fieldtype": "Select",
				"label": "ACH Entry Class",
				"options": "\nCCD\nCCD+\nCTX\nPPD\nWEB",
				"insert_after": "mode_of_payment",
				"depends_on": US_ACH_AREA,
				"print_hide": 1,
				"description": "Empty: CCD+ with the paid bills for a supplier, CCD without bills, PPD for an employee.",
			},
			{
				"fieldname": "us_same_day_ach",
				"fieldtype": "Check",
				"label": "Same Day ACH",
				"insert_after": "us_ach_entry_class",
				"depends_on": US_ACH_AREA,
				"print_hide": 1,
				"description": "Settle on the day the bank file is made, before the cut-off time of the bank.",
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
		],
	}
	fields.update(tax_depreciation_fields(macrs_classes))
	add_payee_tax_fields(fields)
	for doctype, rows in other_report_fields(state_codes).items():
		fields.setdefault(doctype, []).extend(rows)
	return fields


US_STATE_LOCAL = "eval:(frappe.boot.usa_compliance || {}).state_local"
US_STATE_LOCAL_COMPANY = "eval:doc.country=='United States' && (frappe.boot.usa_compliance || {}).state_local"
US_OTHER_FEDERAL = "eval:(frappe.boot.usa_compliance || {}).payee_tax"
US_OTHER_FEDERAL_COMPANY = "eval:doc.country=='United States' && (frappe.boot.usa_compliance || {}).payee_tax"
# The forms of cash of Form 8300 (SRC-IRS-23: cash includes U.S. and foreign currency, and a
# cashier's check, bank draft, traveler's check or money order of $10,000 or less in some cases)
FORMS_OF_CASH = (
	"\nU.S. currency\nForeign currency\nCashier's check\nBank draft\nTraveler's check\nMoney order"
)


def add_payee_tax_fields(fields: dict):
	"""The payee tax tab of Supplier and Shareholder (us_payee_tax/payee_fields.py)."""
	from usa_compliance.us_payee_tax.payee_fields import payee_tax_fields

	for doctype, rows in payee_tax_fields().items():
		fields.setdefault(doctype, []).extend(rows)


def other_report_fields(state_codes: list) -> dict:
	"""P10: unclaimed property (SL-01), property tax list (SL-02), gross receipts (SL-03), Form 8300
	(OTH-01) and related parties (OTH-02)."""
	party = [
		{
			"fieldname": "us_related_section",
			"fieldtype": "Section Break",
			"label": "US Form 5472",
			"collapsible": 1,
			"insert_after": "is_frozen",
			"depends_on": US_OTHER_FEDERAL,
		},
		{
			"fieldname": "us_related_party",
			"fieldtype": "Check",
			"label": "Related Party (Form 5472)",
			"insert_after": "us_related_section",
			"depends_on": US_OTHER_FEDERAL,
			"description": "A foreign person related to the company (25% or more ownership, or common control).",
		},
		{
			"fieldname": "us_party_country",
			"fieldtype": "Link",
			"options": "Country",
			"label": "Country of the Related Party",
			"insert_after": "us_related_party",
			"depends_on": "eval:doc.us_related_party",
		},
	]
	return {
		"Company": [
			{
				"fieldname": "us_foreign_owned",
				"fieldtype": "Check",
				"label": "25% or More Foreign-Owned",
				"insert_after": "us_de_minimis_limit",
				"depends_on": US_OTHER_FEDERAL_COMPANY,
				"description": "A foreign person owns 25% or more of the company: the company files Form 5472.",
			},
			{
				"fieldname": "us_unclaimed_property_account",
				"fieldtype": "Link",
				"options": "Account",
				"label": "Unclaimed Property Liability Account",
				"insert_after": "us_foreign_owned",
				"depends_on": US_STATE_LOCAL_COMPANY,
				"description": "The liability that holds property moved to unclaimed property until it is paid to the state.",
			},
			{
				"fieldname": "us_unclaimed_contact",
				"fieldtype": "Link",
				"options": "User",
				"label": "Unclaimed Property Contact",
				"insert_after": "us_unclaimed_property_account",
				"depends_on": US_STATE_LOCAL_COMPANY,
				"description": "The contact of the holder report (NAUPA contact 1).",
			},
		],
		"Customer": [
			*[dict(f) for f in party],
			{
				# The resale number of a reseller, from QuickBooks or typed in. A full exemption
				# needs an Exemption Certificate with its states; this keeps the number until then.
				"fieldname": "us_resale_number",
				"fieldtype": "Data",
				"label": "Resale Number",
				"insert_after": "tax_id",
				"depends_on": US_SALES_TAX_AREA,
				"description": "The resale number of the customer. Add an Exemption Certificate for the states where it applies.",
			},
		],
		"Supplier": [dict(f) for f in party],
		"Location": [
			{
				"fieldname": "us_property_tax_section",
				"fieldtype": "Section Break",
				"label": "US Property Tax",
				"insert_after": "is_group",
				"depends_on": US_STATE_LOCAL,
			},
			{
				"fieldname": "us_state",
				"fieldtype": "Select",
				"label": "US State",
				"options": "\n" + "\n".join(state_codes),
				"insert_after": "us_property_tax_section",
				"depends_on": US_STATE_LOCAL,
			},
			{
				"fieldname": "us_county",
				"fieldtype": "Data",
				"label": "US County",
				"insert_after": "us_state",
				"depends_on": US_STATE_LOCAL,
				"description": "The county of the business personal property list.",
			},
		],
		"Item": [
			{
				"fieldname": "us_gross_receipts_section",
				"fieldtype": "Section Break",
				"label": "US Gross Receipts",
				"collapsible": 1,
				"insert_after": "sales_tax_withholding_category",
				"depends_on": US_STATE_LOCAL,
			},
			{
				"fieldname": "us_revenue_class",
				"fieldtype": "Select",
				"label": "Gross Receipts Class",
				"options": "\nRetailing\nWholesaling\nService and other",
				"insert_after": "us_gross_receipts_section",
				"depends_on": US_STATE_LOCAL,
				"description": "The class of the gross receipts taxes. Empty: Retailing for a stock item, Service and other for an item that is not a stock item.",
			},
		],
		"Payment Entry": [
			{
				"fieldname": "us_form_of_cash",
				"fieldtype": "Select",
				"label": "Form of Cash (Form 8300)",
				"options": FORMS_OF_CASH,
				"insert_after": "us_same_day_ach",
				"depends_on": "eval:doc.payment_type=='Receive' && (frappe.boot.usa_compliance || {}).payee_tax",
				"print_hide": 1,
				"description": "Empty: U.S. currency for a mode of payment of type Cash, else not cash.",
			},
			{
				"fieldname": "us_form_8300_case",
				"fieldtype": "Link",
				"options": "Form 8300 Case",
				"label": "Form 8300 Case",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "us_form_of_cash",
				"depends_on": "eval:doc.us_form_8300_case",
				"print_hide": 1,
			},
		],
		"Cheque": [
			{
				"fieldname": "us_escheat_entry",
				"fieldtype": "Link",
				"options": "Journal Entry",
				"label": "Unclaimed Property Entry",
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "stop_payment_reason",
				"depends_on": "eval:doc.us_escheat_entry",
			},
		],
	}


def tax_depreciation_fields(macrs_classes: str) -> dict:
	"""FA-01, FA-04, FA-09, FA-11, FA-12."""
	asset = [
		{
			"fieldname": "us_tax_section",
			"fieldtype": "Section Break",
			"label": "US Tax Depreciation",
			"insert_after": "total_asset_cost",
			"depends_on": US_DEPRECIATION_ASSET,
			"collapsible": 1,
		},
		{
			"fieldname": "us_macrs_class",
			"fieldtype": "Select",
			"label": "MACRS Class",
			"options": macrs_classes,
			"insert_after": "us_tax_section",
			"depends_on": US_DEPRECIATION_ASSET,
			"fetch_from": "asset_category.us_macrs_class",
			"fetch_if_empty": 1,
			"description": "The GDS property class of Publication 946. Empty: no tax depreciation.",
		},
		{
			"fieldname": "us_depreciation_system",
			"fieldtype": "Select",
			"label": "Depreciation System",
			"options": "GDS\nADS",
			"default": "GDS",
			"insert_after": "us_macrs_class",
			"depends_on": US_DEPRECIATION_ASSET,
			"description": "ADS: straight line over the ADS recovery period (required for some property, or elected).",
		},
		{
			"fieldname": "us_ads_recovery_period",
			"fieldtype": "Float",
			"label": "ADS Recovery Period (Years)",
			"insert_after": "us_depreciation_system",
			"depends_on": "eval:doc.us_depreciation_system=='ADS'",
			# Real property on ADS takes its ADS period by default (30 or 40 years)
			"mandatory_depends_on": "eval:doc.us_depreciation_system=='ADS' && !['27.5-year residential rental', '39-year nonresidential real'].includes(doc.us_macrs_class)",
			"description": "Required for personal property on ADS. Empty for real property: 30 years (residential rental placed in service after 2017, else 40) or 40 years (nonresidential real).",
		},
		{
			"fieldname": "us_acquisition_date",
			"fieldtype": "Date",
			"label": "Acquisition (Contract) Date",
			"insert_after": "us_ads_recovery_period",
			"depends_on": US_DEPRECIATION_ASSET,
			"description": "The date of the written binding contract. It sets the bonus percentage. Empty: the purchase date.",
		},
		{"fieldname": "us_tax_column", "fieldtype": "Column Break", "insert_after": "us_acquisition_date"},
		{
			"fieldname": "us_section_179",
			"fieldtype": "Currency",
			"label": "Section 179 Amount",
			"insert_after": "us_tax_column",
			"depends_on": US_DEPRECIATION_ASSET,
			"options": "Company:company:default_currency",
		},
		{
			"fieldname": "us_bonus_option",
			"fieldtype": "Select",
			"label": "Bonus Depreciation",
			"options": "Default\nElect out\nElect 40%",
			"description": "Elect 40%: 40 percent in place of 100 percent, for property acquired after January 19, 2025 and placed in service in the first tax year that ends after that date.",
			"default": "Default",
			"insert_after": "us_section_179",
			"depends_on": US_DEPRECIATION_ASSET,
		},
		{
			"fieldname": "us_business_use",
			"fieldtype": "Percent",
			"label": "Business Use",
			"default": "100",
			"insert_after": "us_bonus_option",
			"depends_on": US_DEPRECIATION_ASSET,
		},
		{
			"fieldname": "us_passenger_vehicle",
			"fieldtype": "Check",
			"label": "Passenger Vehicle (Section 280F)",
			"insert_after": "us_business_use",
			"depends_on": US_DEPRECIATION_ASSET,
		},
		{
			"fieldname": "us_capitalize_below_de_minimis",
			"fieldtype": "Check",
			"label": "Capitalize Below the De Minimis Limit",
			"insert_after": "us_passenger_vehicle",
			"depends_on": US_DEPRECIATION_ASSET,
			"description": "The company's de minimis limit expenses a purchase at or below it; check this to keep the asset.",
		},
	]
	return {
		"Asset": asset,
		"Asset Category": [
			{
				"fieldname": "us_macrs_class",
				"fieldtype": "Select",
				"label": "MACRS Class",
				"options": macrs_classes,
				"insert_after": "asset_category_name",
				"depends_on": US_DEPRECIATION_AREA,
				"description": "The GDS property class that new assets of the category take.",
			}
		],
		"Finance Book": [
			{
				"fieldname": "us_state",
				"fieldtype": "Data",
				"label": "US State",
				"insert_after": "is_tax_book",
				"depends_on": "eval:doc.is_tax_book && (frappe.boot.usa_compliance || {}).tax_depreciation",
				"description": "For a state tax book: the 2-letter code of the state.",
			},
			{
				"fieldname": "us_no_bonus",
				"fieldtype": "Check",
				"label": "No Bonus Depreciation",
				"insert_after": "us_state",
				"depends_on": "eval:doc.is_tax_book && (frappe.boot.usa_compliance || {}).tax_depreciation",
				"description": "A state that does not follow federal bonus depreciation.",
			},
		],
	}


def ach_bank_fields() -> list[dict]:
	"""ACH-04 settings of a company bank account and ACH-05 state of a party bank account."""
	company = [
		("us_ach_section", "Section Break", "ACH", {"collapsible": 1}),
		(
			"us_ach_immediate_destination",
			"Data",
			"Immediate Destination",
			{"length": 10, "description": "Empty: the routing number of this bank account."},
		),
		("us_ach_destination_name", "Data", "Immediate Destination Name", {"length": 23}),
		(
			"us_ach_immediate_origin",
			"Data",
			"Immediate Origin",
			{"length": 10, "description": "The origin the bank gives you, often your company ID."},
		),
		("us_ach_origin_name", "Data", "Immediate Origin Name", {"length": 23}),
		("us_ach_column", "Column Break", None, {}),
		("us_ach_company_id", "Data", "ACH Company ID", {"length": 10}),
		("us_ach_company_name", "Data", "ACH Company Name", {"length": 16}),
		(
			"us_ach_balanced",
			"Check",
			"Balanced File",
			{"description": "The file carries the offset entry that debits this account."},
		),
		(
			"us_ach_cutoff_time",
			"Time",
			"Same Day Cut-Off Time",
			{"description": "The last time of the day that the bank takes a Same Day ACH file."},
		),
		(
			"us_ach_file_id_date",
			"Date",
			"Last NACHA File Day",
			{"read_only": 1, "no_copy": 1, "hidden": 1},
		),
		(
			"us_ach_file_id_count",
			"Int",
			"NACHA Files That Day",
			{"read_only": 1, "no_copy": 1, "hidden": 1},
		),
	]
	fields, after = [], "us_positive_pay_send_rule"
	for fieldname, fieldtype, label, extra in company:
		field = {"fieldname": fieldname, "fieldtype": fieldtype, "insert_after": after, **extra}
		if label:
			field["label"] = label
		if fieldtype != "Column Break":
			field["depends_on"] = US_ACH_COMPANY
		fields.append(field)
		after = fieldname
	fields += [
		{
			"fieldname": "us_ach_state",
			"fieldtype": "Select",
			"label": "ACH State",
			"options": "None\nPrenote sent\nActive\nReturned",
			"default": "None",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "us_account_type",
			"depends_on": US_ACH_PARTY,
			"description": "A prenote tests the account with a zero entry before the first live payment. Returned: the bank returned an entry; no file pays the account until its details change.",
		},
		{
			"fieldname": "us_ach_return_code",
			"fieldtype": "Data",
			"label": "ACH Return Code",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "us_ach_state",
			"depends_on": "eval:doc.us_ach_state=='Returned'",
		},
		{
			"fieldname": "us_ach_state_before_return",
			"fieldtype": "Data",
			"label": "ACH State Before the Return",
			"read_only": 1,
			"hidden": 1,
			"no_copy": 1,
			"insert_after": "us_ach_return_code",
		},
		{
			"fieldname": "us_prenote_date",
			"fieldtype": "Date",
			"label": "Prenote Date",
			"read_only": 1,
			"no_copy": 1,
			"insert_after": "us_ach_state",
			"depends_on": US_ACH_PARTY,
		},
	]
	return fields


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
