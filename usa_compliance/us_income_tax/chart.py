"""LOC-07: tax lines for the accounts of the US chart of accounts of each entity type.

The ERPNext Standard chart is the US chart. Each of its accounts has a kind (gross receipts,
rents, salaries, cash, ...), and each kind is a line of the return of each tax classification
(US Tax Line codes, from the IRS forms). A company keeps its chart: the app sets a tax line only
on an account that has none and whose name or number matches an account of the chart. A Schedule C
filer has no balance sheet lines. Accounts whose amount is not on page 1 of the return (portfolio
interest of a pass-through, entertainment, which is not deductible) are not mapped: they show in the
Unmapped tab for review.
"""

import frappe
from frappe import _

from usa_compliance.us_income_tax.tax_lines import classification_of, lines_for

C, S, P, SOLE = "C corporation", "S corporation", "Partnership", "Sole proprietorship"

# kind -> {classification: tax line code}
KIND_LINES = {
	"gross_receipts": {C: "1120 1a", S: "1120-S 1a", P: "1065 1a", SOLE: "Sch C 1"},
	"cost_of_goods_sold": {C: "1125-A 2", S: "1125-A 2", P: "1125-A 2", SOLE: "Sch C 4"},
	# Interest of an S corporation, a partnership or a sole proprietor is portfolio income
	# (Schedule K, Schedule B), not a page 1 line: those accounts stay unmapped for review
	"interest_income": {C: "1120 5"},
	"other_income": {C: "1120 10", S: "1120-S 5", P: "1065 7", SOLE: "Sch C 6"},
	"salaries": {C: "1120 13", S: "1120-S 8", P: "1065 9", SOLE: "Sch C 26"},
	"rents": {C: "1120 16", S: "1120-S 11", P: "1065 13", SOLE: "Sch C 20b"},
	"repairs": {C: "1120 14", S: "1120-S 9", P: "1065 11", SOLE: "Sch C 21"},
	"taxes": {C: "1120 17", S: "1120-S 12", P: "1065 14", SOLE: "Sch C 23"},
	"interest_expense": {C: "1120 18", S: "1120-S 13", P: "1065 15", SOLE: "Sch C 16c"},
	"depreciation": {C: "1120 20", S: "1120-S 14", P: "1065 16a", SOLE: "Sch C 13"},
	"advertising": {C: "1120 22", S: "1120-S 16", P: "1065 21", SOLE: "Sch C 8"},
	"commissions": {C: "1120 26", S: "1120-S 20", P: "1065 21", SOLE: "Sch C 10"},
	"legal": {C: "1120 26", S: "1120-S 20", P: "1065 21", SOLE: "Sch C 17"},
	"office": {C: "1120 26", S: "1120-S 20", P: "1065 21", SOLE: "Sch C 18"},
	"travel": {C: "1120 26", S: "1120-S 20", P: "1065 21", SOLE: "Sch C 24a"},
	"utilities": {C: "1120 26", S: "1120-S 20", P: "1065 21", SOLE: "Sch C 25"},
	"other_deductions": {C: "1120 26", S: "1120-S 20", P: "1065 21", SOLE: "Sch C 27b"},
	"cash": {C: "1120 L1", S: "1120-S L1", P: "1065 L1"},
	"receivables": {C: "1120 L2a", S: "1120-S L2a", P: "1065 L2a"},
	"inventories": {C: "1120 L3", S: "1120-S L3", P: "1065 L3"},
	"other_current_assets": {C: "1120 L6", S: "1120-S L6", P: "1065 L6"},
	"depreciable_assets": {C: "1120 L10a", S: "1120-S L10a", P: "1065 L9a"},
	"accumulated_depreciation": {C: "1120 L10b", S: "1120-S L10b", P: "1065 L9b"},
	"intangible_assets": {C: "1120 L13a", S: "1120-S L13a", P: "1065 L12a"},
	"other_assets": {C: "1120 L14", S: "1120-S L14", P: "1065 L13"},
	"accounts_payable": {C: "1120 L16", S: "1120-S L16", P: "1065 L15"},
	"other_current_liabilities": {C: "1120 L18", S: "1120-S L18", P: "1065 L17"},
	"long_term_debt": {C: "1120 L20", S: "1120-S L20", P: "1065 L19b"},
	"capital_stock": {C: "1120 L22b", S: "1120-S L22", P: "1065 L21"},
	"retained_earnings": {C: "1120 L25", S: "1120-S L24", P: "1065 L21"},
}

# Account name of the Standard chart -> kind
STANDARD_ACCOUNTS = {
	"Sales": "gross_receipts",
	"Service": "gross_receipts",
	"Cost of Goods Sold": "cost_of_goods_sold",
	"Interest Income": "interest_income",
	"Interest on Fixed Deposits": "interest_income",
	"Exchange Gain": "other_income",
	"Salary": "salaries",
	"Office Rent": "rents",
	"Office Maintenance Expenses": "repairs",
	"Depreciation": "depreciation",
	"Interest Expense": "interest_expense",
	"Marketing Expenses": "advertising",
	"Sales Expenses": "advertising",
	"Commission on Sales": "commissions",
	"Legal Expenses": "legal",
	"Postal Expenses": "office",
	"Print and Stationery": "office",
	"Administrative Expenses": "other_deductions",
	"Travel Expenses": "travel",
	"Telephone Expenses": "utilities",
	"Utility Expenses": "utilities",
	"Bank Charges": "other_deductions",
	"Miscellaneous Expenses": "other_deductions",
	"Freight and Forwarding Charges": "other_deductions",
	"Cash": "cash",
	"Debtors": "receivables",
	"Stock In Hand": "inventories",
	"Prepaid Expenses": "other_current_assets",
	"Employee Advances": "other_current_assets",
	"Buildings": "depreciable_assets",
	"Capital Equipment": "depreciable_assets",
	"Electronic Equipment": "depreciable_assets",
	"Furniture and Fixtures": "depreciable_assets",
	"Office Equipment": "depreciable_assets",
	"Plants and Machineries": "depreciable_assets",
	"Accumulated Depreciation": "accumulated_depreciation",
	"Software": "intangible_assets",
	"Creditors": "accounts_payable",
	"Payroll Payable": "other_current_liabilities",
	"Secured Loans": "long_term_debt",
	"Unsecured Loans": "long_term_debt",
	"Capital Stock": "capital_stock",
	"Retained Earnings": "retained_earnings",
}


def chart_lines(classification: str) -> dict:
	"""{account name: tax line} of the US chart of a classification (the chart template)."""
	valid = lines_for(classification)
	out = {}
	for name, kind in STANDARD_ACCOUNTS.items():
		code = KIND_LINES[kind].get(classification)
		if code and code in valid:
			out[name] = code
	return out


def apply_chart_tax_lines(company: str) -> int:
	"""Set the tax line of each account of the company that has none and matches an account of the
	chart by name. Returns the number of accounts set."""
	classification = classification_of(company)
	if not classification:
		frappe.throw(
			_("Set the Tax Classification of company {0} first.").format(company), title=_("Tax Lines")
		)
	lines = chart_lines(classification)
	count = 0
	for account in frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "us_tax_line": ["is", "not set"]},
		fields=["name", "account_name"],
	):
		code = lines.get(account.account_name)
		if code:
			frappe.db.set_value("Account", account.name, "us_tax_line", code)
			count += 1
	return count


@frappe.whitelist(methods=["POST"])
def map_chart_tax_lines(company: str) -> int:
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("Account", "write", throw=True)
	return apply_chart_tax_lines(company)
