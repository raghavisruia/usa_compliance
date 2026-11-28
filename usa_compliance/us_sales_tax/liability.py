"""Sales tax liability by state and jurisdiction (ST-04), on the reporting basis of each
registration (ST-06), with marketplace sales apart (ST-07) and self-assessed use tax (ST-03).

Accrual basis: the invoices of the period. Cash basis (a registration with basis Cash, in a state
whose rule allows it, SRC-SST-06): the part of each invoice that was paid in the period, pro rata
(tax on a part payment is the same part of the invoice tax). The payments are read from the
Payment Ledger (DEC-200: the core cash basis stack gives no settlement events to an app).
"""

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt, getdate

from usa_compliance.sources import load_data
from usa_compliance.us_sales_tax.exemption import sales_tax_accounts, ship_to_states
from usa_compliance.us_sales_tax.use_tax import SELF_ASSESSED, use_tax_states

USE_TAX = "Use tax"


def cash_basis_states() -> set[str]:
	return {row["state"] for row in load_data("sales_tax_cash_basis_states")["tables"]["states"]}


def registrations(company: str, from_date=None, to_date=None) -> dict:
	"""{state: registration} of the sales and use tax registrations of the company that are in
	force in the period (a later registration of a state replaces an earlier one)."""
	filters = {"company": company, "tax_type": "Sales and use"}
	if to_date:
		filters["start_date"] = ["<=", to_date]
	found = {}
	for row in frappe.get_all(
		"Tax Registration",
		filters=filters,
		fields=["name", "state", "reporting_basis", "start_date", "end_date"],
		order_by="start_date asc, creation asc",
	):
		if from_date and row.end_date and getdate(row.end_date) < getdate(from_date):
			continue
		found[row.state] = row
	return found


def basis_of(registration) -> str:
	if registration and registration.reporting_basis == "Cash" and registration.state in cash_basis_states():
		return "Cash"
	return "Accrual"


def price_reduction_accounts(company: str) -> set[str]:
	"""The accounts on which ERPNext books a discount or a write-off of a payment: the write-off,
	discount and round-off accounts of the company, and the sales tax accounts (the tax part of an
	early payment discount). An amount on them settles an invoice but lowers its price. A bank or
	card fee is not one of them: the customer paid the full price."""
	accounts = frappe.get_cached_value(
		"Company", company, ["write_off_account", "default_discount_account", "round_off_account"]
	)
	return {a for a in accounts if a} | set(sales_tax_accounts(company))


def cash_shares(company: str, vouchers: set[tuple[str, str]]) -> dict:
	"""{(voucher type, voucher no): the part of what the payment allocates to invoices that is a
	payment of the price}. A deduction row of a Payment Entry, or a line of a Journal Entry, on a
	price reduction account lowers it (an amount the other way, such as a small overpayment that
	is written off, raises it, at most to the whole); a fee or an exchange gain or loss does not."""
	reductions = price_reduction_accounts(company)
	shares = {key: 1.0 for key in vouchers}
	if not reductions:
		return shares
	payments = sorted(no for kind, no in vouchers if kind == "Payment Entry")
	journals = sorted(no for kind, no in vouchers if kind == "Journal Entry")
	for start in range(0, len(payments), 1000):
		batch = payments[start : start + 1000]
		entries = {
			row.name: row
			for row in frappe.get_all(
				"Payment Entry",
				filters={"name": ["in", batch]},
				fields=["name", "payment_type", "base_total_allocated_amount"],
			)
		}
		reduced = {}
		for row in frappe.get_all(
			"Payment Entry Deduction",
			filters={
				"parenttype": "Payment Entry",
				"parent": ["in", batch],
				"account": ["in", sorted(reductions)],
				"is_exchange_gain_loss": 0,
			},
			fields=["parent", "amount"],
		):
			# A receipt books a discount as a positive deduction; a refund (Pay) as a negative one
			sign = -1.0 if entries.get(row.parent) and entries[row.parent].payment_type == "Pay" else 1.0
			reduced[row.parent] = reduced.get(row.parent, 0.0) + sign * flt(row.amount)
		for name, amount in reduced.items():
			total = abs(flt(entries[name].base_total_allocated_amount)) if name in entries else 0.0
			shares[("Payment Entry", name)] = min(max(1.0 - amount / total, 0.0), 1.0) if total else 1.0
	for start in range(0, len(journals), 1000):
		batch = journals[start : start + 1000]
		settled, reduced = {}, {}
		for line in frappe.get_all(
			"Journal Entry Account",
			filters={"parenttype": "Journal Entry", "parent": ["in", batch]},
			fields=["parent", "account", "debit", "credit", "reference_type"],
		):
			if line.reference_type == "Sales Invoice":
				# A receipt credits the customer: a discount is a debit on a reduction account
				settled[line.parent] = settled.get(line.parent, 0.0) + flt(line.credit) - flt(line.debit)
			elif line.account in reductions:
				reduced[line.parent] = reduced.get(line.parent, 0.0) + flt(line.debit) - flt(line.credit)
		for name, amount in reduced.items():
			total = settled.get(name, 0.0)
			shares[("Journal Entry", name)] = min(max(1.0 - amount / total, 0.0), 1.0) if total else 1.0
	return shares


def paid_in_period(company: str, from_date, to_date) -> dict:
	"""{Sales Invoice: cash received in the period}. Only payments count: a Payment Entry, a
	Journal Entry with a line on a bank or cash account (a credit card payment is cash when it
	reaches a bank or cash account), and the payment of a POS invoice on its date. A credit note
	allocated to an invoice, a reconciliation against a credit note, or a write-off moves no cash,
	and a discount or a write-off in a payment is no payment of the price (`cash_shares`). A refund paid against a credit note is cash out: it counts on the
	credit note (a negative invoice), so the tax of the refund goes back in its period."""
	ple, jea, acc = (
		frappe.qb.DocType("Payment Ledger Entry"),
		frappe.qb.DocType("Journal Entry Account"),
		frappe.qb.DocType("Account"),
	)
	cash_journals = (
		frappe.qb.from_(jea)
		.join(acc)
		.on(acc.name == jea.account)
		.select(jea.parent)
		.where(acc.account_type.isin(("Bank", "Cash")))
	)
	rows = (
		frappe.qb.from_(ple)
		.select(ple.voucher_type, ple.voucher_no, ple.against_voucher_no, Sum(ple.amount))
		.where(ple.company == company)
		.where(ple.against_voucher_type == "Sales Invoice")
		.where(ple.voucher_no != ple.against_voucher_no)
		.where(
			(ple.voucher_type == "Payment Entry")
			| ((ple.voucher_type == "Journal Entry") & ple.voucher_no.isin(cash_journals))
		)
		.where(ple.delinked == 0)
		.where(ple.posting_date.between(from_date, to_date))
		.groupby(ple.voucher_type, ple.voucher_no, ple.against_voucher_no)
		.run()
	)
	shares = cash_shares(company, {(kind, no) for kind, no, _invoice, _amount in rows})
	paid = {}
	for voucher_type, voucher_no, invoice, amount in rows:
		paid[invoice] = flt(paid.get(invoice)) - flt(amount) * shares[(voucher_type, voucher_no)]
	# A POS invoice is paid when it is made: its own payments, less the change given back
	for pos in frappe.get_all(
		"Sales Invoice",
		filters={
			"company": company,
			"docstatus": 1,
			"is_pos": 1,
			"posting_date": ["between", [from_date, to_date]],
		},
		fields=["name", "base_paid_amount", "base_change_amount"],
	):
		paid[pos.name] = flt(paid.get(pos.name)) + flt(pos.base_paid_amount) - flt(pos.base_change_amount)
	return paid


def add(rows: dict, key: tuple, **amounts):
	row = rows.setdefault(
		key,
		{
			"state": key[0],
			"jurisdiction": key[1],
			"basis": key[2],
			"account": key[3],
			"gross_sales": 0.0,
			"exempt_sales": 0.0,
			"marketplace_sales": 0.0,
			"non_taxable_sales": 0.0,
			"taxable_sales": 0.0,
			"tax": 0.0,
		},
	)
	for field, value in amounts.items():
		row[field] = flt(row[field] + flt(value), 2)


def liability(company: str, from_date, to_date, state: str | None = None, registration=None) -> list[dict]:
	"""The lines of the period. `registration` (of a return) gives the basis of its state."""
	from_date, to_date = getdate(from_date), getdate(to_date)
	regs = registrations(company, from_date, to_date)
	if registration:
		regs[registration.state] = registration
	cash = {code for code, reg in regs.items() if basis_of(reg) == "Cash"}
	rows = {}
	invoice = frappe.qb.DocType("Sales Invoice")
	fields = (
		invoice.name,
		invoice.posting_date,
		invoice.base_net_total,
		invoice.base_grand_total,
		invoice.base_rounded_total,
		invoice.shipping_address_name,
		invoice.customer_address,
		invoice.us_exemption_certificate,
		invoice.us_marketplace_sale,
	)
	base = (
		frappe.qb.from_(invoice)
		.select(*fields)
		.where(invoice.company == company)
		.where(invoice.docstatus == 1)
	)
	# An accrual state takes the invoices of the period; a cash state the part paid in the period
	chosen = [
		("Accrual", inv, 1.0)
		for inv in base.where(invoice.posting_date.between(from_date, to_date)).run(as_dict=True)
	]
	paid = paid_in_period(company, from_date, to_date) if cash else {}
	if paid:
		for inv in base.where(invoice.name.isin(list(paid))).run(as_dict=True):
			# The share of the amount due (the rounded total when the invoice is rounded)
			due = flt(inv.base_rounded_total) or flt(inv.base_grand_total)
			# A reversal in a later period (a returned ACH debit, a bounced check) is negative cash:
			# its tax goes back in its own period
			share = min(max(paid[inv.name] / due, -1.0), 1.0) if due else 0.0
			chosen.append(("Cash", inv, share))
	codes = ship_to_states([inv for _basis, inv, _share in chosen])
	names = sorted({inv.name for _basis, inv, _share in chosen})
	taxes_of = invoice_taxes(company, names)
	taxable_of = taxable_item_amounts(taxes_of)
	for basis, inv, share in chosen:
		code = codes.get(inv.name) or ""
		if state and code != state:
			continue
		# An invoice of a cash state counts by its payments only; of an accrual state by its date
		if basis != ("Cash" if code in cash else "Accrual") or not share:
			continue
		net = flt(inv.base_net_total) * share
		if inv.us_marketplace_sale:
			add(rows, (code, "", basis, ""), gross_sales=net, marketplace_sales=net)
			continue
		if inv.us_exemption_certificate:
			add(rows, (code, "", basis, ""), gross_sales=net, exempt_sales=net)
			continue
		taxed = taxes_of.get(inv.name, [])
		# The items that carry the sales tax are the taxable sales; an item with no sales tax (an
		# item tax template of 0 percent) is a non-taxable sale
		taxable = 0.0
		if taxed:
			item_amount = taxable_of.get(inv.name)
			if item_amount is None:
				taxable = net
			else:
				# A credit note is negative: the taxed items are at most the net, by size
				items = flt(item_amount) * share
				taxable = min(items, net) if net >= 0 else max(items, net)
		add(
			rows,
			(code, "", basis, ""),
			gross_sales=net,
			taxable_sales=taxable,
			non_taxable_sales=net - taxable,
		)
		for tax in taxed:
			add(
				rows,
				(code, tax.description or tax.account_head, basis, tax.account_head),
				tax=flt(tax.base_tax_amount_after_discount_amount) * share,
			)
	add_use_tax(rows, company, from_date, to_date, state)
	return sorted(rows.values(), key=lambda r: (r["state"], r["jurisdiction"], r["account"]))


def invoice_taxes(company: str, names: list[str]) -> dict:
	"""{invoice: its sales tax rows}. Only the rows on the sales tax accounts count (freight and
	other charges are not sales tax)."""
	accounts = sorted(sales_tax_accounts(company))
	found = {}
	if not accounts:
		return found
	# One query for each 1000 invoices: the query is bounded by the invoices of the period
	for start in range(0, len(names), 1000):
		for row in frappe.get_all(
			"Sales Taxes and Charges",
			filters={
				"parenttype": "Sales Invoice",
				"parent": ["in", names[start : start + 1000]],
				"account_head": ["in", accounts],
				"base_tax_amount_after_discount_amount": ["!=", 0],
			},
			fields=["name", "parent", "description", "account_head", "base_tax_amount_after_discount_amount"],
			order_by="parent, idx",
		):
			found.setdefault(row.parent, []).append(row)
	return found


def taxable_item_amounts(taxes_of: dict) -> dict:
	"""{invoice: the net amount of its items that carry sales tax}, from the item-wise tax detail
	of the sales tax rows. An invoice with no item-wise detail (a tax of type Actual) is left out:
	all its sales count as taxable."""
	names = sorted({row.name for rows in taxes_of.values() for row in rows})
	details = []
	for start in range(0, len(names), 1000):
		details += frappe.get_all(
			"Item Wise Tax Detail",
			filters={
				"parenttype": "Sales Invoice",
				"tax_row": ["in", names[start : start + 1000]],
				"amount": ["!=", 0],
			},
			fields=["parent", "item_row"],
		)
	# The items of all the batches first: the tax rows of one invoice can be in two batches
	items = sorted({d.item_row for d in details})
	amounts = {}
	for start in range(0, len(items), 1000):
		for item in frappe.get_all(
			"Sales Invoice Item",
			filters={"name": ["in", items[start : start + 1000]]},
			fields=["name", "base_net_amount"],
		):
			amounts[item.name] = flt(item.base_net_amount)
	return {parent: sum(amounts.get(item, 0.0) for item in rows) for parent, rows in group(details).items()}


def group(details) -> dict:
	out = {}
	for d in details:
		out.setdefault(d.parent, set()).add(d.item_row)
	return out


def add_use_tax(rows, company, from_date, to_date, state):
	"""Self-assessed use tax of the period (US-ST-02): one line for each state, on the Use Tax
	Payable account of the company."""
	account = frappe.get_cached_value("Company", company, "us_use_tax_payable_account") or ""
	invoices = frappe.get_all(
		"Purchase Invoice",
		filters={
			"company": company,
			"docstatus": 1,
			"us_use_tax_state": SELF_ASSESSED,
			"posting_date": ["between", [from_date, to_date]],
		},
		fields=["name", "company", "shipping_address", "us_use_tax_amount"],
	)
	codes = use_tax_states(invoices)
	for pi in invoices:
		code = codes.get(pi.name) or ""
		if state and code != state:
			continue
		add(rows, (code, USE_TAX, "Accrual", account), tax=pi.us_use_tax_amount)


def payment_entries(company: str):
	"""The Journal Entries that pay sales tax returns of the company (Record payment)."""
	ret = frappe.qb.DocType("Sales Tax Return")
	return (
		frappe.qb.from_(ret)
		.select(ret.payment_journal_entry)
		.where(ret.company == company)
		.where(ret.payment_journal_entry.isnotnull())
	)


def tie_out(company: str, from_date, to_date, accounts: list[str]) -> float:
	"""The tax that the period put on the tax payable accounts: the credits of the period less the
	debits (credit notes, an undone use tax), leaving out the payments of returns to the agency.
	The report should equal it."""
	if not accounts:
		return 0.0
	gl = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl)
		.select(Sum(gl.credit), Sum(gl.debit))
		.where(gl.company == company)
		.where(gl.account.isin(accounts))
		.where(gl.is_cancelled == 0)
		.where(gl.posting_date.between(from_date, to_date))
	)
	# The few Journal Entries that pay returns, read first (a NOT IN subquery is slow on a large
	# ledger)
	paying = [r[0] for r in payment_entries(company).run()]
	if paying:
		rows = rows.where((gl.voucher_type != "Journal Entry") | gl.voucher_no.notin(paying))
	rows = rows.run()
	credit, debit = (flt(rows[0][0]), flt(rows[0][1])) if rows else (0.0, 0.0)
	return flt(credit - debit, 2)
