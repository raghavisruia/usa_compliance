"""Tax lines (TAX-01 to TAX-05, TAX-09).

Each account of a US company maps to a line of the federal business return of the company's tax
classification (US Tax Line, from the IRS forms). The trial balance by tax line adds the account
balances of each line, on the accrual or the cash basis. The cash basis uses only the public core
functions of the cash basis feature (`get_accounting_method`, `get_cash_adjustments`,
`get_exceptions`): the cash balance of an account is its ledger balance plus its cash adjustments.

Income statement lines take the movement of the period; balance sheet lines (Schedule L) take the
balance at the end of the period.
"""

import csv
import io

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, flt, getdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data

ACCRUAL, CASH = "Accrual", "Cash"
PROFIT_AND_LOSS = ("Income", "Expense")


def shipped_lines() -> list[dict]:
	return load_data("us_tax_lines")["tables"]["lines"]


def sync_tax_lines():
	"""Make the US Tax Line records of the shipped data, or bring them up to date."""
	for row in shipped_lines():
		values = {
			"form": row["form"],
			"part": row["part"],
			"line": row["line"],
			"caption": row["caption"],
			"section": row["section"],
			"normal_balance": row["normal_balance"],
			"tax_year": row["tax_year"],
			"classifications": "\n".join(row["classifications"]),
			"source_document": row["source"],
		}
		if frappe.db.exists("US Tax Line", row["code"]):
			frappe.db.set_value("US Tax Line", row["code"], values, update_modified=False)
		else:
			frappe.get_doc({"doctype": "US Tax Line", "code": row["code"], **values}).insert(
				ignore_permissions=True
			)


def classification_of(company: str) -> str | None:
	return frappe.get_cached_value("Company", company, "us_tax_classification")


def lines_for(classification: str | None) -> dict:
	"""{code: line} of the return of the classification."""
	return {
		row["code"]: row
		for row in shipped_lines()
		if classification and classification in row["classifications"]
	}


def validate_account(doc, method=None):
	"""Hook: an account maps only to a line of its company's return (TAX-02); a book-tax tag fits
	the kind of account (TAX-06)."""
	validate_book_tax_tag(doc)
	if not doc.get("us_tax_line"):
		return
	classification = classification_of(doc.company)
	if not classification:
		frappe.throw(
			_("Set the Tax Classification of company {0} before you map accounts to tax lines.").format(
				doc.company
			),
			title=_("Tax Line"),
		)
	if doc.us_tax_line not in lines_for(classification):
		frappe.throw(
			_("Tax line {0} is not on the return of a {1}.").format(doc.us_tax_line, classification),
			title=_("Tax Line"),
		)


def validate_book_tax_tag(doc):
	percent = flt(doc.get("us_book_tax_percent"))
	if percent < 0 or percent > 100:
		frappe.throw(_("The Book-Tax Part is a percent from 0 to 100."), title=_("Book-Tax Difference"))
	tag = doc.get("us_book_tax_tag") or ""
	if tag.startswith("M-1 ") and doc.root_type not in PROFIT_AND_LOSS:
		frappe.throw(
			_("A Schedule M-1 tag is for an income or expense account: it takes the amount of the year."),
			title=_("Book-Tax Difference"),
		)
	if tag.startswith("M-2 ") and doc.root_type != "Equity":
		frappe.throw(_("A Schedule M-2 tag is for an equity account."), title=_("Book-Tax Difference"))


@frappe.whitelist(methods=["GET"])
def get_tax_line_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | str | None = None
):
	"""Link query of Account.us_tax_line: the lines of the company's return."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	company = filters.get("company")
	frappe.has_permission("Account", "read", throw=True)
	codes = list(lines_for(classification_of(company)) if company else [])
	line = frappe.qb.DocType("US Tax Line")
	query = (
		frappe.qb.from_(line)
		.select(line.name, line.caption, line.form)
		.where(line.name.isin(codes or [""]))
		.orderby(line.form)
		.orderby(line.name)
		.limit(page_len)
		.offset(start)
	)
	if txt:
		query = query.where((line.name.like(f"%{txt}%")) | (line.caption.like(f"%{txt}%")))
	return query.run()


PERIOD_CLOSING = "Period Closing Voucher"
# The income and expense of earlier periods that no Period Closing Voucher moved to equity: it is
# part of retained earnings (as the core Balance Sheet shows it), so it goes on that line
UNCLOSED = "__unclosed_income__"
RETAINED_EARNINGS_LINES = {
	"C corporation": "1120 L25",
	"S corporation": "1120-S L24",
	"Partnership": "1065 L21",
}


def finance_books(company: str) -> tuple:
	"""The books of the return: the entries of no book and of the company's default book, as the
	core Trial Balance takes them (a second book, for example for tax depreciation, is not added)."""
	book = frappe.get_cached_value("Company", company, "default_finance_book")
	return ("", book) if book else ("",)


def is_subtracted(line: dict) -> bool:
	caption = line["caption"]
	return caption.startswith("Less ") or caption in ("Returns and allowances",)


def ledger_balances(company: str, from_date, to_date) -> dict:
	"""{account: debit - credit}: the movement of the period for income and expense accounts, the
	balance at the end for the other accounts. A Period Closing Voucher of the period is left out
	(as in the core Trial Balance): it moves the income of the period to equity, which would empty
	the income lines. The closings of earlier periods stay in the equity balances."""
	gl, account = frappe.qb.DocType("GL Entry"), frappe.qb.DocType("Account")
	books = finance_books(company)
	balances = {}
	for root_types, start in ((PROFIT_AND_LOSS, from_date), (("Asset", "Liability", "Equity"), None)):
		query = (
			frappe.qb.from_(gl)
			.join(account)
			.on(account.name == gl.account)
			.select(gl.account, Sum(gl.debit) - Sum(gl.credit))
			.where(gl.company == company)
			.where(gl.is_cancelled == 0)
			.where(gl.posting_date <= to_date)
			.where(account.root_type.isin(root_types))
			.where(gl.finance_book.isnull() | gl.finance_book.isin(books))
			.where((gl.voucher_type != PERIOD_CLOSING) | (gl.posting_date < from_date))
			.groupby(gl.account)
		)
		if start:
			query = query.where(gl.posting_date >= start)
		for name, amount in query.run():
			balances[name] = flt(amount)
	balances[UNCLOSED] = unclosed_income(company, from_date, books)
	return balances


def unclosed_income(company: str, from_date, books) -> float:
	"""debit - credit of the income and expense accounts before the period, with the closings of
	earlier periods (a closed year gives 0)."""
	gl, account = frappe.qb.DocType("GL Entry"), frappe.qb.DocType("Account")
	rows = (
		frappe.qb.from_(gl)
		.join(account)
		.on(account.name == gl.account)
		.select(Sum(gl.debit) - Sum(gl.credit))
		.where(gl.company == company)
		.where(gl.is_cancelled == 0)
		.where(gl.posting_date < from_date)
		.where(account.root_type.isin(PROFIT_AND_LOSS))
		.where(gl.finance_book.isnull() | gl.finance_book.isin(books))
		.run()
	)
	return flt(rows[0][0]) if rows else 0.0


def cash_adjustments(company: str, from_date, to_date) -> dict:
	"""{account: debit - credit} of the core cash adjustments (one calculation): of the period for
	income and expense accounts, to the end of the period for the others; the same books and the same
	rule for Period Closing Vouchers as the ledger."""
	from erpnext.accounts.cash_basis import get_cash_adjustments

	root = dict(
		frappe.get_all("Account", filters={"company": company}, fields=["name", "root_type"], as_list=True)
	)
	books = finance_books(company)
	from_date = getdate(from_date)
	adjustments = {}
	for row in get_cash_adjustments(company, to_date, None, group_by="row"):
		posting_date = getdate(row["posting_date"])
		if (row.get("finance_book") or "") not in books:
			continue
		if row.get("voucher_type") == PERIOD_CLOSING and posting_date >= from_date:
			continue
		if root.get(row["account"]) in PROFIT_AND_LOSS and posting_date < from_date:
			# Income of an earlier period: closed by its closing rows, else part of retained earnings
			adjustments[UNCLOSED] = adjustments.get(UNCLOSED, 0.0) + flt(row["debit"]) - flt(row["credit"])
			continue
		adjustments[row["account"]] = (
			adjustments.get(row["account"], 0.0) + flt(row["debit"]) - flt(row["credit"])
		)
	return adjustments


def account_balances(company: str, from_date, to_date, basis: str = ACCRUAL) -> dict:
	from_date, to_date = getdate(from_date), getdate(to_date)
	balances = ledger_balances(company, from_date, to_date)
	if basis == CASH:
		for name, amount in cash_adjustments(company, from_date, to_date).items():
			balances[name] = balances.get(name, 0.0) + amount
	return {name: flt(amount, 2) for name, amount in balances.items() if flt(amount, 2)}


def trial_balance(company: str, from_date, to_date, basis: str = ACCRUAL) -> dict:
	"""The trial balance by tax line (TAX-03): the lines with their accounts, the accounts with no
	line of the company's return (TAX-05) and, on the cash basis, the core exceptions."""
	if basis not in (ACCRUAL, CASH):
		frappe.throw(_("The basis is Accrual or Cash."), title=_("Tax Lines"))
	lines = lines_for(classification_of(company))
	balances = account_balances(company, from_date, to_date, basis)
	accounts = {
		row.name: row
		for row in frappe.get_all(
			"Account",
			filters={"company": company, "is_group": 0},
			fields=["name", "account_name", "account_number", "root_type", "us_tax_line"],
		)
	}
	by_line, unmapped = {}, []
	# A sole proprietor's Schedule C has no balance sheet: those accounts are not unmapped
	income_only = not any(row["section"] in ("Assets", "Liabilities and equity") for row in lines.values())
	retained = RETAINED_EARNINGS_LINES.get(classification_of(company))
	if balances.get(UNCLOSED) and retained in lines:
		accounts[UNCLOSED] = frappe._dict(
			name=UNCLOSED,
			root_type="Equity",
			us_tax_line=retained,
			account_name=_("Income of earlier years not closed"),
		)
	for name, amount in sorted(balances.items()):
		account = accounts.get(name)
		if not account:
			continue
		line = lines.get(account.us_tax_line)
		if not line and income_only and account.root_type not in PROFIT_AND_LOSS:
			continue
		if not line:
			unmapped.append(
				{
					"account": name,
					"root_type": account.root_type,
					"amount": amount,
					"tax_line": account.us_tax_line,
				}
			)
			continue
		entry = by_line.setdefault(
			line["code"],
			{
				"tax_line": line["code"],
				"form": line["form"],
				"part": line["part"],
				"line": line["line"],
				"caption": line["caption"],
				"section": line["section"],
				"normal_balance": line["normal_balance"],
				"amount": 0.0,
				"accounts": [],
			},
		)
		# The amount of a line as the return shows it: its normal balance is positive; a line that the
		# form subtracts ("Less accumulated depreciation", "Returns and allowances") shows positive too
		shown = amount if line["normal_balance"] == "Debit" else -amount
		if is_subtracted(line):
			shown = -shown
		entry["amount"] = flt(entry["amount"] + shown, 2)
		entry["accounts"].append(
			{
				"account": account.account_name if name == UNCLOSED else name,
				"amount": flt(shown, 2),
				"is_account": name != UNCLOSED,
			}
		)
	order = {code: n for n, code in enumerate(lines)}
	exceptions = []
	if basis == CASH:
		from erpnext.accounts.cash_basis import get_exceptions

		exceptions = get_exceptions(company, getdate(to_date), getdate(from_date))
		# The label of each reason, as the core shows it in its own reports
		from erpnext.accounts.cash_basis.exceptions import get_reason_label

		for row in exceptions:
			try:
				row["reason_label"] = get_reason_label(row.get("reason") or "")
			except KeyError:
				row["reason_label"] = row.get("reason") or ""
	return {
		"basis": basis,
		"classification": classification_of(company),
		"lines": sorted(by_line.values(), key=lambda r: order.get(r["tax_line"], 0)),
		"unmapped": unmapped,
		"exceptions": exceptions,
		"total_debit": flt(sum(a for a in balances.values() if a > 0), 2),
		"total_credit": flt(-sum(a for a in balances.values() if a < 0), 2),
	}


def check_period(from_date, to_date):
	if getdate(from_date) > getdate(to_date):
		frappe.throw(_("The From date is after the To date."), title=_("Tax Lines"))


def check_access(company: str):
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("GL Entry", "read", throw=True)
	if not applies(company, "income_tax"):
		frappe.throw(_("Tax lines are for a US company with Income tax turned on."), title=_("Tax Lines"))


def method_of(company: str, basis: str | None) -> str:
	"""The basis that the user picked, else the core accounting method of the company."""
	if basis in (ACCRUAL, CASH):
		return basis
	from erpnext.accounts.cash_basis import get_accounting_method

	return CASH if get_accounting_method({"company": company}) == CASH else ACCRUAL


@frappe.whitelist(methods=["GET"])
def get_tax_line_trial_balance(company: str, from_date: str, to_date: str, basis: str | None = None) -> dict:
	check_access(company)
	check_period(from_date, to_date)
	data = trial_balance(company, from_date, to_date, method_of(company, basis))
	data["line_options"] = [
		{"value": code, "label": f"{code} {line['caption']}"}
		for code, line in lines_for(data["classification"]).items()
	]
	data["can_map"] = bool(frappe.permissions.has_permission("Account", "write"))
	return data


def csv_text(value) -> str:
	"""A cell that a spreadsheet would read as a formula starts with a quote."""
	value = str(value or "")
	return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@frappe.whitelist(methods=["GET"])
def export_tax_line_trial_balance(company: str, from_date: str, to_date: str, basis: str | None = None):
	"""CSV of the trial balance by tax line (TAX-04): one row for each account, with its line."""
	check_access(company)
	check_period(from_date, to_date)
	data = trial_balance(company, from_date, to_date, method_of(company, basis))
	out = io.StringIO()
	writer = csv.writer(out)
	writer.writerow(["Form", "Part", "Line", "Caption", "Section", "Account", "Amount", "Basis"])
	for line in data["lines"]:
		for account in line["accounts"]:
			writer.writerow(
				[
					line["form"],
					line["part"],
					line["line"],
					line["caption"],
					line["section"],
					csv_text(account["account"]),
					f"{account['amount']:.2f}",
					data["basis"],
				]
			)
	for account in data["unmapped"]:
		writer.writerow(
			[
				"",
				"",
				"",
				_("Not mapped"),
				"",
				csv_text(account["account"]),
				f"{account['amount']:.2f}",
				data["basis"],
			]
		)
	frappe.response["type"] = "download"
	frappe.response["filename"] = f"tax-lines-{company}-{from_date}-{to_date}.csv".replace(" ", "-")
	frappe.response["filecontent"] = out.getvalue()
	frappe.response["content_type"] = "text/csv"


@frappe.whitelist(methods=["POST"])
def set_account_tax_line(account: str, tax_line: str | None = None) -> None:
	"""Map an account in place from the Unmapped tab (TAX-05)."""
	doc = frappe.get_doc("Account", account)
	doc.check_permission("write")
	doc.us_tax_line = tax_line or None
	doc.save()


def period_of_year(company: str, tax_year: int) -> tuple:
	"""The first and the last day of a tax year of the company (its fiscal year that starts in that
	calendar year, else the calendar year)."""
	from erpnext.accounts.utils import get_fiscal_year

	year = get_fiscal_year(f"{int(tax_year)}-12-31", company=company, raise_on_missing=False)
	if year and getdate(year[1]).year == int(tax_year):
		return getdate(year[1]), getdate(year[2])
	return getdate(f"{int(tax_year)}-01-01"), getdate(f"{int(tax_year)}-12-31")


def day_before(date):
	return add_days(getdate(date), -1)


def validate_company(doc, method=None):
	"""Hook: when the tax classification changes, the accounts keep no line of the old return (they
	show as unmapped, and a later save of an account does not fail)."""
	if doc.is_new() or not doc.has_value_changed("us_tax_classification"):
		return
	valid = set(lines_for(doc.us_tax_classification))
	stale = [
		a.name
		for a in frappe.get_all(
			"Account",
			filters={"company": doc.name, "us_tax_line": ["is", "set"]},
			fields=["name", "us_tax_line"],
		)
		if a.us_tax_line not in valid
	]
	for name in stale:
		frappe.db.set_value("Account", name, "us_tax_line", None, update_modified=False)
	if stale:
		frappe.msgprint(
			_("{0} accounts had a tax line of the old return. Map them again on the Tax lines page.").format(
				len(stale)
			),
			title=_("Tax Lines"),
			indicator="orange",
		)
