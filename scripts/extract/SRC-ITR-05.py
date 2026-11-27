"""US tax lines of the business returns -> data/us_tax_lines.json (TAX-01).

Sources (stored PDFs, read with pypdf in the bench Python):
- SRC-ITR-01 Form 1120: page 1 income and deductions, page 6 Schedule L.
- SRC-ITR-02 Form 1120-S: page 1 income and deductions, page 4 Schedule L.
- SRC-ITR-03 Form 1065: page 1 income and deductions, page 6 Schedule L.
- SRC-ITR-04 Schedule C (Form 1040): page 1 Parts I and II.
- SRC-ITR-05 Form 1125-A: lines 1 to 7 (cost of goods sold of Forms 1120, 1120-S and 1065).

Each row is a line that an account can map to (TAX-02): the totals and the tax computation lines
are left out. A row names its form, part, line, the caption as the form prints it, the section
(Income, Cost of goods sold, Deductions, Assets, Liabilities and equity), the sign of a normal
balance, and the classifications whose return uses it. The extractor stops when a caption is no
longer on its page: a person must check the new form.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, pdf_page, require, write

C_CORP, S_CORP, PARTNERSHIP, SOLE = "C corporation", "S corporation", "Partnership", "Sole proprietorship"
INCOME, COGS, DEDUCTIONS, ASSETS, LIABILITIES = (
	"Income",
	"Cost of goods sold",
	"Deductions",
	"Assets",
	"Liabilities and equity",
)
# Normal balance of a section: credit for income and liabilities, debit for the others
CREDIT_SECTIONS = {INCOME, LIABILITIES}

# (source, file, page, form, short name, part, year mark, classifications, [(line, caption, section)])
PAGES = [
	(
		"SRC-ITR-01",
		"f1120.pdf",
		1,
		"Form 1120",
		"1120",
		"",
		"For calendar year 2025",
		[C_CORP],
		[
			("1a", "Gross receipts or sales", INCOME),
			("1b", "Returns and allowances", INCOME),
			("2", "Cost of goods sold (attach Form 1125-A)", COGS),
			("4", "Dividends and inclusions", INCOME),
			("5", "Interest", INCOME),
			("6", "Gross rents", INCOME),
			("7", "Gross royalties", INCOME),
			("8", "Capital gain net income", INCOME),
			("9", "Net gain or (loss) from Form 4797", INCOME),
			("10", "Other income", INCOME),
			("12", "Compensation of officers", DEDUCTIONS),
			("13", "Salaries and wages (less employment credits)", DEDUCTIONS),
			("14", "Repairs and maintenance", DEDUCTIONS),
			("15", "Bad debts", DEDUCTIONS),
			("16", "Rents", DEDUCTIONS),
			("17", "Taxes and licenses", DEDUCTIONS),
			("18", "Interest (see instructions)", DEDUCTIONS),
			("19", "Charitable contributions", DEDUCTIONS),
			("20", "Depreciation from Form 4562", DEDUCTIONS),
			("21", "Depletion", DEDUCTIONS),
			("22", "Advertising", DEDUCTIONS),
			("23", "Pension, profit-sharing, etc., plans", DEDUCTIONS),
			("24", "Employee benefit programs", DEDUCTIONS),
			("25", "Energy efficient commercial buildings deduction", DEDUCTIONS),
			("26", "Other deductions (attach statement)", DEDUCTIONS),
		],
	),
	(
		"SRC-ITR-02",
		"f1120s.pdf",
		1,
		"Form 1120-S",
		"1120-S",
		"",
		"For calendar year 2025",
		[S_CORP],
		[
			("1a", "Gross receipts or sales", INCOME),
			("1b", "Less returns and allowances", INCOME),
			("2", "Cost of goods sold (attach Form 1125-A)", COGS),
			("4", "Net gain (loss) from Form 4797", INCOME),
			("5", "Other income (loss)", INCOME),
			("7", "Compensation of officers", DEDUCTIONS),
			("8", "Salaries and wages (less employment credits)", DEDUCTIONS),
			("9", "Repairs and maintenance", DEDUCTIONS),
			("10", "Bad debts", DEDUCTIONS),
			("11", "Rents", DEDUCTIONS),
			("12", "Taxes and licenses", DEDUCTIONS),
			("13", "Interest (see instructions)", DEDUCTIONS),
			("14", "Depreciation from Form 4562", DEDUCTIONS),
			("15", "Depletion (do not deduct oil and gas depletion)", DEDUCTIONS),
			("16", "Advertising", DEDUCTIONS),
			("17", "Pension, profit-sharing, etc., plans", DEDUCTIONS),
			("18", "Employee benefit programs", DEDUCTIONS),
			("19", "Energy efficient commercial buildings deduction", DEDUCTIONS),
			("20", "Other deductions (attach statement)", DEDUCTIONS),
		],
	),
	(
		"SRC-ITR-03",
		"f1065.pdf",
		1,
		"Form 1065",
		"1065",
		"",
		"Form 1065 2025",
		[PARTNERSHIP],
		[
			("1a", "Gross receipts or sales", INCOME),
			("1b", "Less returns and allowances", INCOME),
			("2", "Cost of goods sold (attach Form 1125-A)", COGS),
			("4", "Ordinary income (loss) from other partnerships, estates, and trusts", INCOME),
			("5", "Net farm profit (loss)", INCOME),
			("6", "Net gain (loss) from Form 4797", INCOME),
			("7", "Other income (loss)", INCOME),
			("9", "Salaries and wages (other than to partners)", DEDUCTIONS),
			("10", "Guaranteed payments to partners", DEDUCTIONS),
			("11", "Repairs and maintenance", DEDUCTIONS),
			("12", "Bad debts", DEDUCTIONS),
			("13", "Rent", DEDUCTIONS),
			("14", "Taxes and licenses", DEDUCTIONS),
			("15", "Interest (see instructions)", DEDUCTIONS),
			("16a", "Depreciation (if required, attach Form 4562)", DEDUCTIONS),
			("17", "Depletion (Do not deduct oil and gas depletion.)", DEDUCTIONS),
			("18", "Retirement plans, etc.", DEDUCTIONS),
			("19", "Employee benefit programs", DEDUCTIONS),
			("20", "Energy efficient commercial buildings deduction", DEDUCTIONS),
			("21", "Other deductions (attach statement)", DEDUCTIONS),
		],
	),
	(
		"SRC-ITR-04",
		"f1040sc.pdf",
		1,
		"Schedule C (Form 1040)",
		"Sch C",
		"",
		"SCHEDULE C (Form 1040) 2026",
		[SOLE],
		[
			("1", "Gross receipts or sales", INCOME),
			("2", "Returns and allowances", INCOME),
			("4", "Cost of goods sold (from line 42)", COGS),
			("6", "Other income, including federal and state gasoline or fuel tax credit or refund", INCOME),
			("8", "Advertising", DEDUCTIONS),
			("9", "Car and truck expenses", DEDUCTIONS),
			("10", "Commissions and fees", DEDUCTIONS),
			("11", "Contract labor", DEDUCTIONS),
			("12", "Depletion", DEDUCTIONS),
			("13", "Depreciation and section 179", DEDUCTIONS),
			("14", "Employee benefit programs", DEDUCTIONS),
			("15", "Insurance (other than health)", DEDUCTIONS),
			("16a", "Mortgage (paid to banks, etc.)", DEDUCTIONS),
			("16b", "Vehicle loan", DEDUCTIONS),
			("16c", "Other", DEDUCTIONS),
			("17", "Legal and professional services", DEDUCTIONS),
			("18", "Office expense", DEDUCTIONS),
			("19", "Pension and profit-sharing plans", DEDUCTIONS),
			("20a", "Vehicles, machinery, and equipment", DEDUCTIONS),
			("20b", "Other business property", DEDUCTIONS),
			("21", "Repairs and maintenance", DEDUCTIONS),
			("22", "Supplies (not included in Part III)", DEDUCTIONS),
			("23", "Taxes and licenses", DEDUCTIONS),
			("24a", "Travel", DEDUCTIONS),
			("24b", "Deductible meals", DEDUCTIONS),
			("25", "Utilities", DEDUCTIONS),
			("26", "Wages (less employment credits)", DEDUCTIONS),
			("27a", "Energy efficient commercial", DEDUCTIONS),
			("27b", "Other expenses (from line 48)", DEDUCTIONS),
		],
	),
	(
		"SRC-ITR-05",
		"f1125a.pdf",
		1,
		"Form 1125-A",
		"1125-A",
		"",
		"Form 1125-A (Rev. November 2024)",
		[C_CORP, S_CORP, PARTNERSHIP],
		[
			("1", "Inventory at beginning of year", COGS),
			("2", "Purchases", COGS),
			("3", "Cost of labor", COGS),
			("4", "Additional section 263A costs", COGS),
			("5", "Other costs", COGS),
			("7", "Inventory at end of year", COGS),
		],
	),
]

# Schedule L of the three entity returns: the same items under each return's own line numbers
SCHEDULE_L = [
	(
		"SRC-ITR-01",
		"f1120.pdf",
		6,
		"Form 1120",
		"1120",
		"Form 1120 (2025) Page 6",
		[C_CORP],
		[
			("1", "Cash", ASSETS),
			("2a", "Trade notes and accounts receivable", ASSETS),
			("2b", "Less allowance for bad debts", ASSETS),
			("3", "Inventories", ASSETS),
			("4", "U.S. government obligations", ASSETS),
			("5", "Tax-exempt securities", ASSETS),
			("6", "Other current assets", ASSETS),
			("7", "Loans to shareholders", ASSETS),
			("8", "Mortgage and real estate loans", ASSETS),
			("9", "Other investments", ASSETS),
			("10a", "Buildings and other depreciable assets", ASSETS),
			("10b", "Less accumulated depreciation", ASSETS),
			("11a", "Depletable assets", ASSETS),
			("11b", "Less accumulated depletion", ASSETS),
			("12", "Land (net of any amortization)", ASSETS),
			("13a", "Intangible assets (amortizable only)", ASSETS),
			("13b", "Less accumulated amortization", ASSETS),
			("14", "Other assets", ASSETS),
			("16", "Accounts payable", LIABILITIES),
			("17", "Mortgages, notes, bonds payable in less than 1 year", LIABILITIES),
			("18", "Other current liabilities", LIABILITIES),
			("19", "Loans from shareholders", LIABILITIES),
			("20", "Mortgages, notes, bonds payable in 1 year or more", LIABILITIES),
			("21", "Other liabilities", LIABILITIES),
			("22a", "Preferred stock", LIABILITIES),
			("22b", "Common stock", LIABILITIES),
			("23", "Additional paid-in capital", LIABILITIES),
			("24", "Retained earnings—Appropriated", LIABILITIES),
			("25", "Retained earnings—Unappropriated", LIABILITIES),
			("26", "Adjustments to shareholders' equity", LIABILITIES),
			("27", "Less cost of treasury stock", LIABILITIES),
		],
	),
	(
		"SRC-ITR-02",
		"f1120s.pdf",
		4,
		"Form 1120-S",
		"1120-S",
		"Form 1120-S (2025) Page 4",
		[S_CORP],
		[
			("1", "Cash", ASSETS),
			("2a", "Trade notes and accounts receivable", ASSETS),
			("2b", "Less allowance for bad debts", ASSETS),
			("3", "Inventories", ASSETS),
			("4", "U.S. government obligations", ASSETS),
			("5", "Tax-exempt securities", ASSETS),
			("6", "Other current assets", ASSETS),
			("7", "Loans to shareholders", ASSETS),
			("8", "Mortgage and real estate loans", ASSETS),
			("9", "Other investments", ASSETS),
			("10a", "Buildings and other depreciable assets", ASSETS),
			("10b", "Less accumulated depreciation", ASSETS),
			("11a", "Depletable assets", ASSETS),
			("11b", "Less accumulated depletion", ASSETS),
			("12", "Land (net of any amortization)", ASSETS),
			("13a", "Intangible assets (amortizable only)", ASSETS),
			("13b", "Less accumulated amortization", ASSETS),
			("14", "Other assets", ASSETS),
			("16", "Accounts payable", LIABILITIES),
			("17", "Mortgages, notes, bonds payable in less than 1 year", LIABILITIES),
			("18", "Other current liabilities", LIABILITIES),
			("19", "Loans from shareholders", LIABILITIES),
			("20", "Mortgages, notes, bonds payable in 1 year or more", LIABILITIES),
			("21", "Other liabilities", LIABILITIES),
			("22", "Capital stock", LIABILITIES),
			("23", "Additional paid-in capital", LIABILITIES),
			("24", "Retained earnings", LIABILITIES),
			("25", "Adjustments to shareholders' equity", LIABILITIES),
			("26", "Less cost of treasury stock", LIABILITIES),
		],
	),
	(
		"SRC-ITR-03",
		"f1065.pdf",
		6,
		"Form 1065",
		"1065",
		"Form 1065 (2025) Page 6",
		[PARTNERSHIP],
		[
			("1", "Cash", ASSETS),
			("2a", "Trade notes and accounts receivable", ASSETS),
			("2b", "Less allowance for bad debts", ASSETS),
			("3", "Inventories", ASSETS),
			("4", "U.S. Government obligations", ASSETS),
			("5", "Tax-exempt securities", ASSETS),
			("6", "Other current assets", ASSETS),
			("7a", "Loans to partners (or persons related to partners)", ASSETS),
			("7b", "Mortgage and real estate loans", ASSETS),
			("8", "Other investments", ASSETS),
			("9a", "Buildings and other depreciable assets", ASSETS),
			("9b", "Less accumulated depreciation", ASSETS),
			("10a", "Depletable assets", ASSETS),
			("10b", "Less accumulated depletion", ASSETS),
			("11", "Land (net of any amortization)", ASSETS),
			("12a", "Intangible assets (amortizable only)", ASSETS),
			("12b", "Less accumulated amortization", ASSETS),
			("13", "Other assets", ASSETS),
			("15", "Accounts payable", LIABILITIES),
			("16", "Mortgages, notes, bonds payable in less than 1 year", LIABILITIES),
			("17", "Other current liabilities", LIABILITIES),
			("18", "All nonrecourse loans", LIABILITIES),
			("19a", "Loans from partners (or persons related to partners)", LIABILITIES),
			("19b", "Mortgages, notes, bonds payable in 1 year or more", LIABILITIES),
			("20", "Other liabilities", LIABILITIES),
			("21", "Partners' capital accounts", LIABILITIES),
		],
	),
]


# Schedule M-1 of Form 1120 (page 6): the book-tax differences that an account can carry (TAX-06).
# (line, caption on the form, effect on taxable income: "add" to book income, or "subtract")
M1_LINES = [
	("2", "Federal income tax per books", "add"),
	("3", "Excess of capital losses over capital gains", "add"),
	("4", "Income subject to tax not recorded on books", "add"),
	("5", "Expenses recorded on books this year not deducted on this return (itemize)", "add"),
	("5a", "Depreciation", "add"),
	("5b", "Charitable contributions", "add"),
	("5c", "Travel and entertainment", "add"),
	("7", "Income recorded on books this year not included on this return (itemize)", "subtract"),
	("7a", "Tax-exempt interest", "subtract"),
	("8", "Deductions on this return not charged against book income this year (itemize)", "subtract"),
	("8a", "Depreciation", "subtract"),
	("8b", "Charitable contributions", "subtract"),
]
M1_TITLE = "Schedule M-1 Reconciliation of Income (Loss) per Books With Income per Return"
# Schedule M-2 of Form 1120 (page 6): the lines of the worksheet (TAX-07)
M2_LINES = [
	("1", "Balance at beginning of year"),
	("2", "Net income (loss) per books"),
	("3", "Other increases"),
	("5a", "Cash"),
	("5b", "Stock"),
	("5c", "Property"),
	("6", "Other decreases"),
	("8", "Balance at end of year"),
]
M2_TITLE = "Schedule M-2 Analysis of Unappropriated Retained Earnings per Books"


def book_tax_tables():
	text = pdf_page("SRC-ITR-01", "f1120.pdf", 6)
	require(text, M1_TITLE, "SRC-ITR-01")
	require(text, M2_TITLE, "SRC-ITR-01")
	m1 = [
		{
			"line": line,
			"caption": require(text, caption, "SRC-ITR-01"),
			"effect": effect,
			"source": f"SRC-ITR-01 f1120.pdf page 6 Schedule M-1 line {line}: {caption}",
		}
		for line, caption, effect in M1_LINES
	]
	m2 = [
		{
			"line": line,
			"caption": require(text, caption, "SRC-ITR-01"),
			"source": f"SRC-ITR-01 f1120.pdf page 6 Schedule M-2 line {line}: {caption}",
		}
		for line, caption in M2_LINES
	]
	return m1, m2


def row(source, name, page, form, short, part, classifications, line, caption, section, tax_year):
	code = f"{short} {part}{line}".replace("  ", " ")
	return {
		"code": code,
		"form": form,
		"part": "Schedule L" if part == "L" else ("Form 1125-A" if short == "1125-A" else "Page 1"),
		"line": line,
		"caption": caption,
		"section": section,
		"normal_balance": "Credit" if section in CREDIT_SECTIONS else "Debit",
		"classifications": classifications,
		"tax_year": tax_year,
		"source": f"{source} {name} page {page} line {line}: {caption}",
	}


def year_of(mark: str) -> int:
	"""The year of the form in its mark: a 4-digit year from 1900 to 2099 (not the form number)."""
	import re

	years = re.findall(r"\b(19\d\d|20\d\d)\b", mark)
	return int(years[0]) if years else 0


def main():
	rows = []
	for source, name, page, form, short, part, mark, classifications, lines in PAGES:
		text = pdf_page(source, name, page)
		require(text, mark, source)
		for line, caption, section in lines:
			require(text, caption, source)
			rows.append(
				row(
					source,
					name,
					page,
					form,
					short,
					part,
					classifications,
					line,
					caption,
					section,
					year_of(mark),
				)
			)
		if short == "Sch C":
			# "Other" alone is in any text: the line itself must be on the form
			require(text, "16 c Other", source)
	for source, name, page, form, short, mark, classifications, lines in SCHEDULE_L:
		text = pdf_page(source, name, page)
		require(text, mark, source)
		require(text, "Schedule L Balance Sheets per Books", source)
		for line, caption, section in lines:
			require(text, caption, source)
			rows.append(
				row(
					source,
					name,
					page,
					form,
					short,
					"L",
					classifications,
					line,
					caption,
					section,
					year_of(mark),
				)
			)
	codes = [r["code"] for r in rows]
	if len(codes) != len(set(codes)):
		raise SystemExit("SRC-ITR-05: two tax lines have the same code")
	m1, m2 = book_tax_tables()
	write(
		os.path.join("data", "us_tax_lines.json"),
		{**header("SRC-ITR-05"), "tables": {"lines": rows, "schedule_m1": m1, "schedule_m2": m2}},
	)


if __name__ == "__main__":
	main()
