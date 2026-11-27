"""Book-tax differences (TAX-06, TAX-07): the Schedule M-1 and Schedule M-2 worksheets.

An account carries a book-tax tag: a line of Schedule M-1 (Form 1120, page 6), or a distribution
line of Schedule M-2, with the part of its amount that the tag applies to. A difference that no
account carries is a US Book Tax Adjustment. The worksheets are on the accrual basis of the books;
the lines and their captions come from the form (SRC-ITR-01).
"""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.sources import load_data
from usa_compliance.us_income_tax.tax_lines import ACCRUAL, account_balances, check_access, period_of_year

M2_PREFIX = "M-2 "


def m1_lines() -> list[dict]:
	return load_data("us_tax_lines")["tables"]["schedule_m1"]


def m2_lines() -> list[dict]:
	return load_data("us_tax_lines")["tables"]["schedule_m2"]


def tag_options() -> list[str]:
	"""The book-tax tags of an account: the M-1 lines an account can carry, and the M-2
	distributions."""
	tags = [f"M-1 {r['line']} {r['caption']}" for r in m1_lines() if r["line"] in ACCOUNT_M1_LINES]
	tags += [f"{M2_PREFIX}{r['line']} {r['caption']}" for r in m2_lines() if r["line"] in ("5a", "5b", "5c")]
	return tags


INCOME_TAGS = ("M-1 7", "M-1 7a")
# Classifications whose return has these worksheets: Schedules M-1 and M-2 of Form 1120. The
# Form 1120-S and Form 1065 schedules have other lines (M-2 of Form 1120-S is the accumulated
# adjustments account; of Form 1065, the partners' capital)
WORKSHEET_CLASSIFICATIONS = ("C corporation",)

# The M-1 lines that the amount of an account gives (the others are adjustments: income not on the
# books, or tax depreciation and contributions that the books do not have)
ACCOUNT_M1_LINES = ("2", "3", "5", "5a", "5b", "5c", "7", "7a")


def tagged_amounts(company: str, balances: dict) -> dict:
	"""{tag line: amount} of the tagged accounts, each its tagged part, with its sign: an expense or
	a distribution tag takes the debit balance; the income tag (M-1 line 7) takes the credit balance.
	An account with the other balance (for example a refund of federal income tax) lowers the line."""
	found = {}
	for account in frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "us_book_tax_tag": ["is", "set"]},
		fields=["name", "us_book_tax_tag", "us_book_tax_percent"],
	):
		amount = flt(balances.get(account.name))
		if not amount:
			continue
		part = part_of(account)
		key = account.us_book_tax_tag.split(" ")[0] + " " + account.us_book_tax_tag.split(" ")[1]
		signed = -amount if key in INCOME_TAGS else amount
		found[key] = flt(found.get(key, 0) + signed * part, 2)
	return found


def add_depreciation_difference(
	company: str, tax_year: int, from_date, to_date, manual: dict, notes: list | None = None
):
	"""FA-10: with the tax depreciation area on, book depreciation above tax depreciation is line 5a
	(an expense the return does not deduct); tax depreciation above book is line 8a."""
	from usa_compliance.scope import applies

	if not applies(company, "tax_depreciation"):
		return
	# A depreciation difference that the user gives already (a tagged account or an adjustment of
	# line 5a or 8a) is not counted again
	tagged = frappe.db.exists(
		"Account", {"company": company, "us_book_tax_tag": ["like", "M-1 5a %"]}
	) or frappe.db.exists("Account", {"company": company, "us_book_tax_tag": ["like", "M-1 8a %"]})
	entered = frappe.db.exists(
		"US Book Tax Adjustment",
		{
			"company": company,
			"tax_year": int(tax_year),
			"m1_line": ["in", ["5a Depreciation", "8a Depreciation"]],
		},
	)
	if tagged or entered:
		if notes is not None:
			notes.append(
				_(
					"A tagged account or an adjustment of line 5a or 8a is the depreciation difference: the difference of the tax depreciation is not added for any asset."
				)
			)
		return
	from usa_compliance.us_tax_depreciation import macrs

	difference, skipped = macrs.depreciation_difference_and_notes(company, int(tax_year), from_date, to_date)
	if notes is not None:
		notes += [
			note + " " + _("Its book and tax depreciation are not in lines 5a and 8a.") for note in skipped
		]
	if difference > 0:
		manual["5a"] = flt(manual.get("5a", 0) + difference, 2)
	elif difference < 0:
		manual["8a"] = flt(manual.get("8a", 0) - difference, 2)


def add_method_difference(company: str, from_date, to_date, manual: dict):
	"""A company on the core Cash method: the return is on the cash basis and the books on accrual.
	The difference of the year (the core cash adjustments of the income and expense accounts) is an
	itemized line: income the cash method adds on line 4, income it takes away on line 8."""
	from erpnext.accounts.cash_basis import get_accounting_method

	from usa_compliance.us_income_tax.tax_lines import CASH, PROFIT_AND_LOSS, cash_adjustments

	if get_accounting_method({"company": company}) != CASH:
		return
	root = dict(
		frappe.get_all(
			"Account",
			filters={"company": company, "root_type": ["in", list(PROFIT_AND_LOSS)]},
			fields=["name", "root_type"],
			as_list=True,
		)
	)
	# debit - credit of the cash adjustments; more income on the cash basis is a credit
	adjustments = cash_adjustments(company, from_date, to_date)
	difference = -flt(sum(amount for name, amount in adjustments.items() if name in root), 2)
	if difference > 0:
		manual["4"] = flt(manual.get("4", 0) + difference, 2)
	elif difference < 0:
		manual["8"] = flt(manual.get("8", 0) - difference, 2)


def net_income(balances: dict, company: str) -> float:
	root = dict(
		frappe.get_all(
			"Account",
			filters={"company": company, "root_type": ["in", ["Income", "Expense"]]},
			fields=["name", "root_type"],
			as_list=True,
		)
	)
	return flt(-sum(amount for name, amount in balances.items() if name in root), 2)


def schedule_m1(company: str, tax_year: int) -> dict:
	from_date, to_date = period_of_year(company, tax_year)
	balances = account_balances(company, from_date, to_date, ACCRUAL)
	tagged = tagged_amounts(company, balances)
	manual = {}
	for row in frappe.get_all(
		"US Book Tax Adjustment",
		filters={"company": company, "tax_year": int(tax_year), "m1_line": ["not like", f"{M2_PREFIX}%"]},
		fields=["m1_line", "amount"],
	):
		line = row.m1_line.split(" ")[0]
		manual[line] = flt(manual.get(line, 0) + flt(row.amount), 2)
	add_method_difference(company, from_date, to_date, manual)
	notes = []
	add_depreciation_difference(company, tax_year, from_date, to_date, manual, notes)
	lines = {"1": net_income(balances, company)}
	for row in m1_lines():
		lines[row["line"]] = flt(tagged.get(f"M-1 {row['line']}", 0) + manual.get(row["line"], 0), 2)
	# Line 3 is an excess of capital losses: never less than zero
	lines["3"] = max(lines["3"], 0.0)
	add = flt(lines["1"] + sum(lines[r["line"]] for r in m1_lines() if r["effect"] == "add"), 2)
	subtract = flt(sum(lines[r["line"]] for r in m1_lines() if r["effect"] == "subtract"), 2)
	rows = [{"line": "1", "caption": _("Net income (loss) per books"), "amount": lines["1"]}]
	rows += [{"line": r["line"], "caption": r["caption"], "amount": lines[r["line"]]} for r in m1_lines()]
	rows += [
		{"line": "6", "caption": _("Add lines 1 through 5"), "amount": add},
		{"line": "9", "caption": _("Add lines 7 and 8"), "amount": subtract},
		{"line": "10", "caption": _("Income (line 6 less line 9)"), "amount": flt(add - subtract, 2)},
	]
	return {
		"from_date": from_date,
		"to_date": to_date,
		"rows": rows,
		"taxable_income": flt(add - subtract, 2),
		"notes": notes,
	}


def distributions_of_year(company: str, from_date, to_date, retained: list) -> dict:
	"""{M-2 line: amount} of the accounts with a distribution tag: their debits of the year less
	their credits, each its tagged part. An entry whose other side is only accounts on the retained
	earnings line (a closing of the distributions account into retained earnings) is not a
	distribution."""
	from frappe.query_builder.functions import Sum

	from usa_compliance.us_income_tax.tax_lines import PERIOD_CLOSING, finance_books

	tagged = {
		a.name: a
		for a in frappe.get_all(
			"Account",
			filters={"company": company, "is_group": 0, "us_book_tax_tag": ["like", f"{M2_PREFIX}%"]},
			fields=["name", "us_book_tax_tag", "us_book_tax_percent"],
		)
	}
	out = {"5a": 0.0, "5b": 0.0, "5c": 0.0}
	if not tagged:
		return out
	gl = frappe.qb.DocType("GL Entry")
	books = finance_books(company)
	base = (
		frappe.qb.from_(gl)
		.where(gl.company == company)
		.where(gl.is_cancelled == 0)
		.where(gl.posting_date.between(from_date, to_date))
		.where(gl.finance_book.isnull() | gl.finance_book.isin(books))
		.where(gl.voucher_type != PERIOD_CLOSING)
	)
	rows = (
		base.select(gl.voucher_type, gl.voucher_no, gl.account, Sum(gl.debit) - Sum(gl.credit))
		.where(gl.account.isin(list(tagged)))
		.groupby(gl.voucher_type, gl.voucher_no, gl.account)
		.run()
	)
	inside = set(retained) | set(tagged)
	for voucher_type, voucher_no, name, amount in rows:
		others = {
			r[0]
			for r in base.select(gl.account)
			.distinct()
			.where(gl.voucher_type == voucher_type)
			.where(gl.voucher_no == voucher_no)
			.run()
		}
		if others <= inside:
			continue
		account = tagged[name]
		line = account.us_book_tax_tag[len(M2_PREFIX) :].split(" ")[0]
		if line in out:
			out[line] = flt(out[line] + flt(amount) * part_of(account), 2)
	return out


def part_of(account) -> float:
	"""The tagged part of an amount: a Percent field stores an empty value as 0, so 0 means all."""
	percent = flt(account.us_book_tax_percent)
	return (percent if percent else 100) / 100


def schedule_m2(company: str, tax_year: int, retained_earnings_lines: tuple = ()) -> dict:
	"""Unappropriated retained earnings: the balance of the accounts on the retained earnings line
	of Schedule L at the start of the year, net income per books, the tagged distributions."""
	from usa_compliance.us_income_tax.tax_lines import day_before

	from_date, to_date = period_of_year(company, tax_year)
	retained = [
		a.name
		for a in frappe.get_all(
			"Account",
			filters={"company": company, "us_tax_line": ["in", list(retained_earnings_lines) or [""]]},
			fields=["name"],
		)
	]
	from usa_compliance.us_income_tax.tax_lines import UNCLOSED

	# The balance at the start: up to the day before the year, with the closing of the previous year
	# (it is dated that day), and the income of earlier years that no closing moved
	start = account_balances(company, from_date, day_before(from_date), ACCRUAL)
	balances = account_balances(company, from_date, to_date, ACCRUAL)
	opening = flt(-sum(start.get(name, 0) for name in retained) - start.get(UNCLOSED, 0), 2)
	income = net_income(balances, company)
	distributions = distributions_of_year(company, from_date, to_date, retained)
	other = {"3": 0.0, "6": 0.0}
	for row in frappe.get_all(
		"US Book Tax Adjustment",
		filters={"company": company, "tax_year": int(tax_year), "m1_line": ["like", f"{M2_PREFIX}%"]},
		fields=["m1_line", "amount"],
	):
		line = row.m1_line[len(M2_PREFIX) :].split(" ")[0]
		if line in other:
			other[line] = flt(other[line] + flt(row.amount), 2)
	total = flt(opening + income + other["3"], 2)
	out = flt(sum(distributions.values()) + other["6"], 2)
	captions = {r["line"]: r["caption"] for r in m2_lines()}
	rows = [
		{"line": "1", "caption": captions["1"], "amount": opening},
		{"line": "2", "caption": captions["2"], "amount": income},
		{"line": "3", "caption": captions["3"], "amount": other["3"]},
		{"line": "4", "caption": _("Add lines 1, 2, and 3"), "amount": total},
		{"line": "5a", "caption": captions["5a"], "amount": distributions["5a"]},
		{"line": "5b", "caption": captions["5b"], "amount": distributions["5b"]},
		{"line": "5c", "caption": captions["5c"], "amount": distributions["5c"]},
		{"line": "6", "caption": captions["6"], "amount": other["6"]},
		{"line": "7", "caption": _("Add lines 5 and 6"), "amount": out},
		{"line": "8", "caption": captions["8"], "amount": flt(total - out, 2)},
	]
	return {"rows": rows, "closing": flt(total - out, 2)}


RETAINED_EARNINGS = {"C corporation": ("1120 L25",)}


@frappe.whitelist(methods=["GET"])
def get_book_tax_worksheets(company: str, tax_year: int) -> dict:
	check_access(company)
	classification = frappe.get_cached_value("Company", company, "us_tax_classification")
	if classification not in WORKSHEET_CLASSIFICATIONS:
		return {"applies": False, "classification": classification}
	return {
		"applies": True,
		"m1": schedule_m1(company, int(tax_year)),
		"m2": schedule_m2(company, int(tax_year), RETAINED_EARNINGS.get(classification, ())),
	}
