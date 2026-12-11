"""Cash method eligibility and the change of method (TAX-08, TAX-10, LOC-10).

Section 448(c) gross receipts test (information only on the Company form): the average annual
gross receipts of the 3 tax years before the year does not exceed the amount of the year
(US Tax Year Value gross_receipts_test_448c, from the IRS inflation revenue procedure).

Form 3115 worksheet: the section 481(a) adjustment of a change from accrual to cash is the income
that the accrual method counted before the year of change and the cash method did not (or the
other way): the sum of the core cash adjustments of the income and expense accounts up to the day
before the year of change, with the sign of income. Its spread follows the Form 3115 instructions
(data/method_change_rules.json): a negative adjustment in the year of change, a positive one over 4
years, or 1 year by election when it is less than the amount of the rules.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from usa_compliance.sources import load_data
from usa_compliance.tax_year import TaxYearValueMissing, get_value
from usa_compliance.us_income_tax.tax_lines import (
	ACCRUAL,
	CASH,
	PROFIT_AND_LOSS,
	account_balances,
	check_access,
	day_before,
	period_of_year,
)

GROSS_RECEIPTS_KEY = "gross_receipts_test_448c"


def rules() -> dict:
	return {row["rule"]: row["value"] for row in load_data("method_change_rules")["tables"]["rules"]}


def gross_receipts(company: str, tax_year: int) -> float:
	"""The gross receipts of a tax year: the credits of the income accounts less their debits (the
	returns), with the books and the closing rule of the tax-line trial balance."""
	from frappe.query_builder.functions import Sum

	from usa_compliance.us_income_tax.tax_lines import PERIOD_CLOSING, finance_books

	from_date, to_date = period_of_year(company, tax_year)
	gl, account = frappe.qb.DocType("GL Entry"), frappe.qb.DocType("Account")
	rows = (
		frappe.qb.from_(gl)
		.join(account)
		.on(account.name == gl.account)
		.select(Sum(gl.credit) - Sum(gl.debit))
		.where(gl.company == company)
		.where(gl.is_cancelled == 0)
		.where(gl.posting_date.between(from_date, to_date))
		.where(account.root_type == "Income")
		.where(gl.voucher_type != PERIOD_CLOSING)
		.where(gl.finance_book.isnull() | gl.finance_book.isin(finance_books(company)))
		.run()
	)
	return flt(rows[0][0], 2) if rows else 0.0


def first_year(company: str) -> int | None:
	"""The first tax year with an entry of the company: the year that its fiscal year starts in."""
	from erpnext.accounts.utils import get_fiscal_year
	from frappe.query_builder.functions import Min

	gl = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl)
		.select(Min(gl.posting_date))
		.where(gl.company == company)
		.where(gl.is_cancelled == 0)
		.run()
	)
	first = rows[0][0] if rows else None
	if not first:
		return None
	year = get_fiscal_year(first, company=company, raise_on_missing=False)
	return getdate(year[1]).year if year else getdate(first).year


def gross_receipts_test(company: str, tax_year: int) -> dict:
	"""Section 448(c): the average of the 3 prior tax years against the amount of the year. A company
	that existed for fewer years takes the average of the years it existed (short years are not
	annualized here: the note says so)."""
	start = first_year(company)
	years = [int(tax_year) - n for n in (3, 2, 1)]
	existed = [year for year in years if start and year >= start]
	receipts = {year: gross_receipts(company, year) for year in existed}
	average = flt(sum(receipts.values()) / len(existed), 2) if existed else 0.0
	warnings = []
	try:
		found = get_value(GROSS_RECEIPTS_KEY, f"{int(tax_year)}-12-31")
		threshold, warnings = flt(found.value), found.warnings
	except TaxYearValueMissing:
		frappe.clear_last_message()
		threshold = None
	return {
		"tax_year": int(tax_year),
		"receipts": receipts,
		"years": len(existed),
		"average": average,
		"threshold": threshold,
		"meets": None if threshold is None else average <= threshold,
		"note": " ".join(
			[
				*warnings,
				_("A short tax year counts as it is; annualize it by hand.") if 0 < len(existed) < 3 else "",
			]
		).strip(),
	}


@frappe.whitelist(methods=["GET"])
def get_gross_receipts_test(company: str, tax_year: int) -> dict:
	check_access(company)
	return gross_receipts_test(company, int(tax_year))


def adjustment_481a(company: str, year_of_change: int, to_method: str = CASH) -> dict:
	"""The section 481(a) adjustment of a change to `to_method` in the year of change, by account."""
	from erpnext.accounts.cash_basis import get_cash_adjustments

	start, _end = period_of_year(company, year_of_change)
	root = dict(
		frappe.get_all(
			"Account",
			filters={"company": company, "root_type": ["in", list(PROFIT_AND_LOSS)]},
			fields=["name", "root_type"],
			as_list=True,
		)
	)
	from usa_compliance.us_income_tax.tax_lines import PERIOD_CLOSING, finance_books

	books = finance_books(company)
	by_account = {}
	# Row by row, to leave out the closing rows of the core (a Period Closing Voucher moves each
	# year's income to equity, which would cancel the adjustment of the closed years)
	for row in get_cash_adjustments(company, day_before(start), None, group_by="row"):
		if row.get("voucher_type") == PERIOD_CLOSING or (row.get("finance_book") or "") not in books:
			continue
		if row["account"] in root:
			# The income that the cash method adds is a credit; the adjustment has the sign of income
			by_account[row["account"]] = flt(
				by_account.get(row["account"], 0) + flt(row["credit"]) - flt(row["debit"]), 2
			)
	total = flt(sum(by_account.values()), 2)
	if to_method == ACCRUAL:
		total = -total
		by_account = {name: -amount for name, amount in by_account.items()}
	return {"total": total, "accounts": by_account, "year_of_change": int(year_of_change)}


def spread(total: float, year_of_change: int, elect_one_year: bool = False) -> list[dict]:
	"""The years of the adjustment (Form 3115 instructions, lines 25 and 28)."""
	rule = rules()
	total = flt(total, 2)
	if total <= 0:
		years = rule["negative_years"]
	elif elect_one_year:
		if total >= rule["one_year_election_below"]:
			frappe.throw(
				_("A 1-year period can be elected only for a positive adjustment of less than {0}.").format(
					frappe.format(rule["one_year_election_below"], {"fieldtype": "Currency"})
				),
				title=_("Section 481(a)"),
			)
		years = 1
	else:
		years = rule["positive_years"]
	part = flt(total / years, 2)
	rows = [{"tax_year": int(year_of_change) + n, "amount": part} for n in range(years)]
	rows[-1]["amount"] = flt(total - part * (years - 1), 2)
	return rows


@frappe.whitelist(methods=["GET"])
def get_method_change_worksheet(company: str, year_of_change: int, elect_one_year: int = 0) -> dict:
	check_access(company)
	from erpnext.accounts.cash_basis import get_exceptions

	adjustment = adjustment_481a(company, int(year_of_change))
	start, _end = period_of_year(company, int(year_of_change))
	return {
		"adjustment": adjustment,
		# Vouchers that the core keeps on the accrual basis: the adjustment leaves them out
		"exceptions": get_exceptions(company, day_before(start)),
		"spread": spread(adjustment["total"], int(year_of_change), bool(int(elect_one_year))),
		"gross_receipts": gross_receipts_test(company, int(year_of_change)),
	}


def inventory_cash_method_available() -> bool:
	"""TAX-10: "expense when paid" inventory (section 471(c)) needs the core cash basis inventory
	(C13), which is not in this spec (O9). The field stays hidden until the core has it."""
	import importlib.util

	# find_spec imports the parent packages, and raises when erpnext.accounts.cash_basis is missing.
	try:
		return importlib.util.find_spec("erpnext.accounts.cash_basis.inventory") is not None
	except ModuleNotFoundError:
		return False


def validate_company(doc, method=None):
	if doc.get("us_inventory_cash_method") and not inventory_cash_method_available():
		frappe.throw(
			_(
				"Inventory as materials and supplies (section 471(c)) needs the cash basis inventory of the core."
			),
			title=_("Accounting Method"),
		)


@frappe.whitelist(methods=["POST"])
def set_method_from_migration(company: str, report_basis: str) -> str:
	"""LOC-10: a migration app (QuickBooks) reads the source reports on accrual and gives the
	reporting basis of the source company; the core accounting method of the company follows it."""
	doc = frappe.get_doc("Company", company)
	doc.check_permission("write")
	method = {"accrual": ACCRUAL, "cash": CASH}.get(str(report_basis or "").strip().lower())
	if not method:
		frappe.throw(_("The reporting basis is Accrual or Cash."), title=_("Accounting Method"))
	doc.accounting_method = method
	doc.save()
	return doc.accounting_method
