"""Use tax (ST-03, US-ST-02).

A submitted Purchase Invoice with no tax of the vendor is "Not reviewed". The user self-assesses
use tax (a Journal Entry: debit the expense or asset of the items, credit Use Tax Payable; the
supplier payable does not change), or marks it "Not taxable". The rate comes from the sales tax
provider of the company or is entered by hand. The Use tax review page lists the untaxed
purchases of a period.
"""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.scope import applies
from usa_compliance.us_locale import state_code_of

NOT_REVIEWED, SELF_ASSESSED, NOT_TAXABLE = "Not reviewed", "Self-assessed", "Not taxable"
# The most purchases that the review page lists at one time
ROW_LIMIT = 200


def is_untaxed(invoice) -> bool:
	"""The vendor charged no tax: no added row on an account of type Tax (freight, other charges
	and backup withholding are not vendor tax)."""
	for row in invoice.get("taxes") or []:
		if row.get("is_tax_withholding_account") or row.get("add_deduct_tax") == "Deduct":
			continue
		if not flt(row.get("base_tax_amount_after_discount_amount") or row.get("base_tax_amount")):
			continue
		if frappe.get_cached_value("Account", row.get("account_head"), "account_type") == "Tax":
			return False
	return True


def use_tax_state(invoice) -> str | None:
	"""Where the goods are used: the shipping address of the purchase, else the company address."""
	return use_tax_states([invoice]).get(invoice.get("name"))


def company_address(company: str) -> str | None:
	"""The address of the company where goods arrive: its shipping address, else its primary
	address, else the first by name (a fixed order)."""
	address, link = frappe.qb.DocType("Address"), frappe.qb.DocType("Dynamic Link")
	rows = (
		frappe.qb.from_(address)
		.join(link)
		.on(link.parent == address.name)
		.select(address.name)
		.where(link.parenttype == "Address")
		.where(link.link_doctype == "Company")
		.where(link.link_name == company)
		.where(address.disabled == 0)
		.orderby(address.is_shipping_address, order=frappe.qb.desc)
		.orderby(address.is_primary_address, order=frappe.qb.desc)
		.orderby(address.name)
		.limit(1)
		.run()
	)
	return rows[0][0] if rows else None


def use_tax_states(invoices) -> dict:
	"""{Purchase Invoice: use tax state} of many invoices, with one query for the addresses."""
	companies = {}
	addresses = {}
	for pi in invoices:
		address = pi.get("shipping_address")
		if not address:
			if pi.company not in companies:
				companies[pi.company] = company_address(pi.company)
			address = companies[pi.company]
		addresses[pi.name] = address
	names = sorted({a for a in addresses.values() if a})
	states = {
		row.name: state_code_of(row.state)
		for row in frappe.get_all(
			"Address", filters={"name": ["in", names or [""]]}, fields=["name", "state"]
		)
	}
	return {name: states.get(address) for name, address in addresses.items()}


SERVER_FIELDS = ("us_use_tax_state", "us_use_tax_amount", "us_use_tax_entry", "us_use_tax_base")


def validate_purchase_invoice(doc, method=None):
	"""The use tax fields are set only by the server (db_set): a value that a client sends is
	replaced by the stored one (empty for a new invoice)."""
	stored = None
	if not doc.is_new():
		stored = frappe.db.get_value("Purchase Invoice", doc.name, list(SERVER_FIELDS), as_dict=True)
	for field in SERVER_FIELDS:
		doc.set(field, stored.get(field) if stored else None)


def on_submit_purchase_invoice(doc, method=None):
	if not applies(doc.company, "sales_tax"):
		return
	if doc.get("is_return"):
		reverse_for_debit_note(doc)
	elif is_untaxed(doc):
		doc.db_set("us_use_tax_state", NOT_REVIEWED, update_modified=False)


def reverse_for_debit_note(doc):
	"""A debit note of a self-assessed purchase takes back the same part of its use tax, with a
	Journal Entry on the date of the debit note."""
	# Locked, so two debit notes at the same time do not take back the same use tax
	original = doc.get("return_against") and frappe.db.get_value(
		"Purchase Invoice",
		doc.return_against,
		["us_use_tax_state", "us_use_tax_amount", "us_use_tax_entry", "us_use_tax_base", "base_net_total"],
		as_dict=True,
		for_update=True,
	)
	if not original or original.us_use_tax_state != SELF_ASSESSED or not original.us_use_tax_entry:
		return
	# The part of the goods that were assessed (debit notes before the assessment are out of it),
	# never more than the use tax that is left after earlier take-backs
	base = flt(original.us_use_tax_base) or flt(original.base_net_total)
	share = min(abs(flt(doc.base_net_total)) / base, 1.0) if base else 0
	# A locking read: under REPEATABLE READ a plain read would not see a debit note committed
	# after this transaction began
	pi = frappe.qb.DocType("Purchase Invoice")
	taken = -sum(
		flt(row[0])
		for row in frappe.qb.from_(pi)
		.select(pi.us_use_tax_amount)
		.where(pi.return_against == doc.return_against)
		.where(pi.docstatus == 1)
		.where(pi.name != doc.name)
		.where(pi.us_use_tax_state == SELF_ASSESSED)
		.for_update()
		.run()
	)
	amount = min(
		flt(flt(original.us_use_tax_amount) * share, 2), flt(flt(original.us_use_tax_amount) - taken, 2)
	)
	if amount <= 0:
		return
	filed = filed_return(doc)
	if filed:
		frappe.msgprint(
			_(
				"Sales Tax Return {0} for this date is filed and does not include this use tax. Amend the return."
			).format(filed),
			title=_("Use Tax"),
			indicator="orange",
		)
	source = frappe.get_doc("Journal Entry", original.us_use_tax_entry)
	debits = [row for row in source.accounts if flt(row.debit_in_account_currency)]
	total = sum(flt(row.debit_in_account_currency) for row in debits) or 1
	rows, left = [], amount
	for n, row in enumerate(debits):
		part = flt(amount * flt(row.debit_in_account_currency) / total, 2) if n < len(debits) - 1 else left
		left = flt(left - part, 2)
		rows.append(
			{"account": row.account, "cost_center": row.cost_center, "credit_in_account_currency": part}
		)
	payable = next(row.account for row in source.accounts if flt(row.credit_in_account_currency))
	rows.append({"account": payable, "debit_in_account_currency": amount})
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": doc.company,
			"posting_date": doc.posting_date,
			"user_remark": _("Use tax taken back by debit note {0} of Purchase Invoice {1}").format(
				doc.name, doc.return_against
			),
			"accounts": [
				r
				for r in rows
				if flt(r.get("debit_in_account_currency") or r.get("credit_in_account_currency"))
			],
		}
	)
	entry.flags.ignore_permissions = True
	entry.insert()
	entry.submit()
	doc.db_set(
		{"us_use_tax_state": SELF_ASSESSED, "us_use_tax_amount": -amount, "us_use_tax_entry": entry.name},
		update_modified=False,
	)


def filed_return(doc) -> str | None:
	"""The submitted Sales Tax Return that includes the use tax of the purchase, if any."""
	state = use_tax_states([doc]).get(doc.name)
	return frappe.db.get_value(
		"Sales Tax Return",
		{
			"company": doc.company,
			"state": state,
			"docstatus": 1,
			"period_start": ["<=", doc.posting_date],
			"period_end": [">=", doc.posting_date],
		},
	)


def refuse_when_filed(doc):
	"""Use tax of a period whose return is filed cannot change: the return would not show it."""
	filed = filed_return(doc)
	if filed:
		frappe.throw(
			_(
				"Sales Tax Return {0} for the date of this purchase is filed. Cancel or amend the return first."
			).format(filed),
			title=_("Use Tax"),
		)


def before_cancel_purchase_invoice(doc, method=None):
	if not doc.get("is_return"):
		if doc.get("us_use_tax_entry") and doc.get("us_use_tax_state") == SELF_ASSESSED:
			refuse_when_filed(doc)
		return
	# A debit note: its take-back in a filed period, or goods that come back into a purchase whose
	# use tax was assessed without them
	original_state = frappe.db.get_value("Purchase Invoice", doc.return_against, "us_use_tax_state")
	filed = doc.get("us_use_tax_entry") and filed_return(doc)
	if filed:
		message = _(
			"Sales Tax Return {0} for this date is filed and includes this use tax. Amend the return."
		).format(filed)
	elif not doc.get("us_use_tax_entry") and original_state == SELF_ASSESSED:
		message = _(
			"The use tax of Purchase Invoice {0} was assessed without these goods. Undo and assess it again."
		).format(doc.return_against)
	else:
		return
	frappe.msgprint(message, title=_("Use Tax"), indicator="orange")


def on_cancel_purchase_invoice(doc, method=None):
	if doc.get("us_use_tax_entry"):
		entry = frappe.get_doc("Journal Entry", doc.us_use_tax_entry)
		if entry.docstatus == 1:
			entry.flags.ignore_links = True
			entry.cancel()


def load(purchase_invoice: str):
	doc = frappe.get_doc("Purchase Invoice", purchase_invoice, for_update=True)
	doc.check_permission("write")
	if doc.docstatus != 1:
		frappe.throw(_("Submit the Purchase Invoice first."), title=_("Use Tax"))
	if doc.get("is_return"):
		frappe.throw(
			_("A debit note takes its use tax from the invoice that it returns."), title=_("Use Tax")
		)
	if not applies(doc.company, "sales_tax"):
		frappe.throw(_("Use tax is for a US company with Sales and use tax turned on."), title=_("Use Tax"))
	if not is_untaxed(doc):
		frappe.throw(_("The vendor charged tax on this invoice."), title=_("Use Tax"))
	return doc


def kept_share(doc) -> float:
	"""The part of the purchase that the submitted debit notes did not return."""
	returned = sum(
		abs(flt(v))
		for v in frappe.get_all(
			"Purchase Invoice",
			filters={"return_against": doc.name, "docstatus": 1, "is_return": 1},
			pluck="base_net_total",
		)
	)
	total = flt(doc.base_net_total)
	return max(1 - returned / total, 0.0) if total else 0.0


def use_tax_expense_accounts(doc) -> dict:
	"""{item row: account} for the rows whose own account is not an expense: a stock item (its
	account is Stock Received But Not Billed or the stock account) or a fixed asset (the asset or
	capital work in progress account). Their use tax goes to the Use Tax Expense Account of the
	company (DEC-157)."""
	rows = {}
	for item in doc.items:
		if not item.item_code:
			continue
		stock, asset = frappe.get_cached_value("Item", item.item_code, ["is_stock_item", "is_fixed_asset"])
		if stock or asset or item.get("is_fixed_asset"):
			rows[item.name] = None
	if not rows:
		return {}
	account = frappe.get_cached_value("Company", doc.company, "us_use_tax_expense_account")
	if not account:
		frappe.throw(
			_(
				"Set the Use Tax Expense Account of company {0}: the invoice has stock items or fixed assets."
			).format(doc.company),
			title=_("Use Tax"),
		)
	return dict.fromkeys(rows, account)


@frappe.whitelist(methods=["POST"])
def self_assess(purchase_invoice: str, rate: float | None = None) -> str:
	"""Book the use tax of an untaxed purchase; returns the Journal Entry."""
	from usa_compliance.us_sales_tax.provider import provider_of

	doc = load(purchase_invoice)
	if doc.get("us_use_tax_state") == SELF_ASSESSED:
		frappe.throw(_("The use tax of this invoice is assessed already."), title=_("Use Tax"))
	refuse_when_filed(doc)
	frappe.has_permission("Journal Entry", "create", throw=True)
	payable = frappe.get_cached_value("Company", doc.company, "us_use_tax_payable_account")
	if not payable:
		frappe.throw(
			_("Set the Use Tax Payable Account of company {0}.").format(doc.company), title=_("Use Tax")
		)
	# Goods that went back to the vendor before the assessment carry no use tax
	kept = kept_share(doc)
	if kept <= 0:
		frappe.throw(_("Debit notes returned all the goods of this invoice."), title=_("Use Tax"))
	lines = [{"amount": flt(item.base_net_amount) * kept, "item_code": item.item_code} for item in doc.items]
	quote = provider_of(doc.company).quote(
		doc.company, lines, {"state": use_tax_state(doc)}, rate=None if rate in (None, "") else flt(rate)
	)
	amount = flt(quote["amount"], 2)
	if amount <= 0:
		frappe.throw(_("The use tax is zero: mark the invoice Not taxable."), title=_("Use Tax"))
	accounts, left = [], amount
	expense = use_tax_expense_accounts(doc)
	total = sum(flt(item.base_net_amount) for item in doc.items) or 1
	for n, item in enumerate(doc.items):
		share = amount * flt(item.base_net_amount) / total if n < len(doc.items) - 1 else left
		share = flt(share, 2)
		left = flt(left - share, 2)
		accounts.append(
			{
				"account": expense.get(item.name) or item.expense_account,
				"cost_center": item.cost_center,
				"debit_in_account_currency": share,
			}
		)
	accounts.append({"account": payable, "credit_in_account_currency": amount})
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": doc.company,
			"posting_date": doc.posting_date,
			"user_remark": _("Use tax of Purchase Invoice {0} ({1}%, {2})").format(
				doc.name, quote["rate"], use_tax_state(doc) or ""
			),
			"accounts": [
				a
				for a in accounts
				if flt(a.get("debit_in_account_currency") or a.get("credit_in_account_currency"))
			],
		}
	)
	entry.insert()
	entry.submit()
	doc.db_set(
		{
			"us_use_tax_state": SELF_ASSESSED,
			"us_use_tax_amount": amount,
			"us_use_tax_entry": entry.name,
			"us_use_tax_base": flt(doc.base_net_total) * kept,
		},
		update_modified=False,
	)
	return entry.name


@frappe.whitelist(methods=["POST"])
def undo_self_assessment(purchase_invoice: str) -> None:
	"""Cancel the use tax Journal Entry (for example after a wrong rate); the invoice is Not
	reviewed again."""
	doc = load(purchase_invoice)
	if doc.get("us_use_tax_state") != SELF_ASSESSED or not doc.get("us_use_tax_entry"):
		frappe.throw(_("The use tax of this invoice is not assessed."), title=_("Use Tax"))
	refuse_when_filed(doc)
	note = frappe.db.get_value(
		"Purchase Invoice",
		{"return_against": doc.name, "docstatus": 1, "us_use_tax_entry": ["is", "set"]},
	)
	if note:
		frappe.throw(
			_("Debit note {0} took back part of this use tax. Cancel the debit note first.").format(note),
			title=_("Use Tax"),
		)
	entry = frappe.get_doc("Journal Entry", doc.us_use_tax_entry)
	entry.check_permission("cancel")
	if entry.docstatus == 1:
		entry.flags.ignore_links = True
		entry.cancel()
	doc.db_set(
		{"us_use_tax_state": NOT_REVIEWED, "us_use_tax_amount": 0, "us_use_tax_entry": None},
		update_modified=False,
	)


@frappe.whitelist(methods=["POST"])
def mark_not_reviewed(purchase_invoice: str) -> None:
	"""Undo "Not taxable" (a wrong click): the purchase waits for review again."""
	doc = load(purchase_invoice)
	if doc.get("us_use_tax_state") != NOT_TAXABLE:
		frappe.throw(_("The purchase is not marked Not taxable."), title=_("Use Tax"))
	doc.db_set("us_use_tax_state", NOT_REVIEWED, update_modified=False)


@frappe.whitelist(methods=["POST"])
def mark_not_taxable(purchase_invoice: str) -> None:
	doc = load(purchase_invoice)
	if doc.get("us_use_tax_state") == SELF_ASSESSED:
		frappe.throw(_("Cancel the use tax Journal Entry first."), title=_("Use Tax"))
	doc.db_set("us_use_tax_state", NOT_TAXABLE, update_modified=False)


@frappe.whitelist(methods=["GET"])
def get_use_tax_review(company: str, from_date: str, to_date: str, state: str | None = None) -> dict:
	"""The Use tax review page: the untaxed submitted purchases of the period, by state (UX-03)."""
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission("Purchase Invoice", "read", throw=True)
	if not applies(company, "sales_tax"):
		return {"applies": False}
	base = {
		"company": company,
		"docstatus": 1,
		"posting_date": ["between", [from_date, to_date]],
		"us_use_tax_state": ["is", "set"],
		"is_return": 0,
	}
	counts = dict.fromkeys((NOT_REVIEWED, SELF_ASSESSED, NOT_TAXABLE), 0)
	for row in frappe.get_list(
		"Purchase Invoice",
		filters=base,
		fields=["us_use_tax_state", {"COUNT": "*", "as": "n"}],
		group_by="us_use_tax_state",
	):
		if row.us_use_tax_state in counts:
			counts[row.us_use_tax_state] = row.n
	filters = {**base, **({"us_use_tax_state": state} if state and state != "All" else {})}
	rows = frappe.get_list(
		"Purchase Invoice",
		filters=filters,
		fields=[
			"name",
			"supplier",
			"supplier_name",
			"posting_date",
			"base_net_total",
			"us_use_tax_state",
			"us_use_tax_amount",
			"us_use_tax_entry",
		],
		order_by="posting_date desc, name desc",
		limit=ROW_LIMIT,
	)
	# The use tax net of the debit notes that took part of it back
	taken = {}
	names = [row.name for row in rows]
	if names:
		for row in frappe.get_all(
			"Purchase Invoice",
			filters={"return_against": ["in", names], "docstatus": 1, "us_use_tax_state": SELF_ASSESSED},
			fields=["return_against", {"SUM": "us_use_tax_amount", "as": "amount"}],
			group_by="return_against",
		):
			taken[row.return_against] = flt(row.amount)
	for row in rows:
		row["use_tax_net"] = flt(flt(row.us_use_tax_amount) + taken.get(row.name, 0), 2)
	return {
		"applies": True,
		"counts": counts,
		"total": sum(counts.values()),
		"rows": rows,
		"limited": len(rows) >= ROW_LIMIT,
		"can_assess": bool(frappe.has_permission("Journal Entry", "create")),
		"can_mark": bool(frappe.has_permission("Purchase Invoice", "write")),
	}
