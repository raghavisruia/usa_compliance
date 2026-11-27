"""SL-01: unclaimed property.

The property that the app finds: outstanding checks (a vendor check, a payroll check, a refund check
to a customer) and customer credit balances (an unallocated receipt, a credit note with a credit
left). The state is that of the owner's last known address (the default address of the party), else
the state of the holder (the company address). The dormancy period of each state and property type
comes from the Unclaimed Property Rule rows: the shipped rows follow
data/unclaimed_property_rules.json (SRC-STL-02), and a row that the user adds for a state and type
takes precedence. A state or type with no rule shows the property with a note; it is not reportable.

The property is presumed abandoned when its dormancy period after the last activity ends. Escheat
moves it to the unclaimed property liability of the company with a Bank Entry or a Journal Entry; the
Unclaimed Property Report then gives the NAUPA II file (naupa.py).
"""

import frappe
from frappe import _
from frappe.utils import add_months, flt, getdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data

AREA = "state_local"
REPORT = "Unclaimed Property Report"
ITEM = "Unclaimed Property Item"
# NAUPA II property type (SRC-STL-01) and the type of the state rule (SRC-STL-02) of each kind
KINDS = {
	"vendor_check": ("CK13", "vendor"),
	"payroll_check": ("MS01", "wages"),
	"refund_check": ("CK12", "credit"),
	"customer_credit": ("MS05", "credit"),
	"credit_note": ("MS09", "credit"),
}


RULE = "Unclaimed Property Rule"
RULE_KINDS = {"vendor": "Vendor payments", "wages": "Wages", "credit": "Credit balances"}


def sync_shipped_rules():
	"""Migrate: the shipped rule rows follow the stored data; the rows of the user stay."""
	wanted = {}
	for row in load_data("unclaimed_property_rules")["rows"]:
		for key, years in row["dormancy_years"].items():
			wanted[(row["state"], RULE_KINDS[key])] = {
				"dormancy_years": years,
				"report_due_month": row["report_due"]["month"],
				"report_due_day": row["report_due"]["day"],
				"source": row["source"],
			}
	existing = {
		(r.state, r.property_kind): r.name
		for r in frappe.get_all(RULE, filters={"shipped": 1}, fields=["name", "state", "property_kind"])
	}
	for key, values in wanted.items():
		if key in existing:
			doc = frappe.get_doc(RULE, existing[key])
			doc.update(values)
		else:
			doc = frappe.get_doc(
				{"doctype": RULE, "state": key[0], "property_kind": key[1], "shipped": 1, **values}
			)
		doc.flags.from_sync = True
		doc.save(ignore_permissions=True)
	for key, name in existing.items():
		if key not in wanted:
			frappe.delete_doc(RULE, name, ignore_permissions=True, force=True)


def state_rules() -> dict:
	"""{state: {dormancy_years: {kind: years}, report_due: {month, day}, due_diligence_days}}; a row
	of the user takes precedence over the shipped row of the same state and type."""
	out = {}
	rows = frappe.get_all(
		RULE,
		fields=[
			"state",
			"property_kind",
			"dormancy_years",
			"report_due_month",
			"report_due_day",
			"due_diligence_days",
			"shipped",
		],
		order_by="shipped desc, modified asc",
	)
	keys = {label: key for key, label in RULE_KINDS.items()}
	for r in rows:
		rule = out.setdefault(r.state, {"dormancy_years": {}, "report_due": None, "due_diligence_days": None})
		rule["dormancy_years"][keys[r.property_kind]] = flt(r.dormancy_years)
		if rule["report_due"] is None or not r.shipped:
			rule["report_due"] = {"month": r.report_due_month, "day": r.report_due_day}
		if r.due_diligence_days:
			rule["due_diligence_days"] = r.due_diligence_days
	return out


def dormancy_years(state: str | None, kind: str) -> float | None:
	rule = state_rules().get(state or "")
	return (rule or {}).get("dormancy_years", {}).get(KINDS[kind][1])


def report_due(state: str, report_year: int):
	rule = state_rules().get(state)
	if not rule:
		return None
	due = rule["report_due"]
	return getdate(f"{int(report_year)}-{int(due['month']):02d}-{int(due['day']):02d}")


def address_state(address: str | None) -> str | None:
	if not address:
		return None
	values = frappe.db.get_value("Address", address, ["us_state_code", "state", "country"], as_dict=True)
	# A state code is a US state only in a US address (WA is also Western Australia)
	if not values or values.country not in (None, "", "United States"):
		return None
	return values.us_state_code or (values.state if values.state and len(values.state) == 2 else None)


def party_address(party_type: str, party: str) -> str | None:
	from frappe.contacts.doctype.address.address import get_default_address

	return get_default_address(party_type, party)


def default_addresses(parties: set) -> dict:
	"""{(party type, party): (address, US state code)} in one read: the primary address first, as
	the default address of Frappe."""
	if not parties:
		return {}
	link, address = frappe.qb.DocType("Dynamic Link"), frappe.qb.DocType("Address")
	rows = (
		frappe.qb.from_(link)
		.join(address)
		.on(address.name == link.parent)
		.select(
			link.link_doctype,
			link.link_name,
			address.name,
			address.us_state_code,
			address.state,
			address.country,
		)
		.where(link.parenttype == "Address")
		.where(address.disabled == 0)
		.where(link.link_name.isin(list({p[1] for p in parties})))
		.orderby(address.is_primary_address, order=frappe.qb.desc)
		.orderby(address.creation)
		.run(as_dict=True)
	)
	out = {}
	for r in rows:
		key = (r.link_doctype, r.link_name)
		if key not in parties or key in out:
			continue
		us = r.country in (None, "", "United States")
		code = (r.us_state_code or (r.state if r.state and len(r.state) == 2 else None)) if us else None
		out[key] = (r.name, code)
	return out


def company_state(company: str) -> str | None:
	from frappe.contacts.doctype.address.address import get_company_address

	return address_state(get_company_address(company).get("company_address"))


def owner_state(party_type: str, party: str, company: str) -> tuple:
	"""(state, address): the owner's last known address, else the holder's state."""
	address = party_address(party_type, party)
	return address_state(address) or company_state(company), address


def escheated_references(company: str, exclude: str | None = None) -> set:
	"""The documents already moved to unclaimed property by a submitted report (not the report
	`exclude`, the one that is submitted now)."""
	item, report = frappe.qb.DocType(ITEM), frappe.qb.DocType(REPORT)
	query = (
		frappe.qb.from_(item)
		.join(report)
		.on(report.name == item.parent)
		.select(item.reference_doctype, item.reference_name)
		.where(report.company == company)
		.where(report.docstatus == 1)
		.where(report.report_type == "Remittance")
	)
	if exclude:
		query = query.where(report.name != exclude)
	return {(r[0], r[1]) for r in query.run()}


def outstanding_checks(company: str, on_date) -> list:
	"""Issued checks of the company that have not cleared, are not moved to unclaimed property, and
	are dated on or before the date."""
	cheque, pe = frappe.qb.DocType("Cheque"), frappe.qb.DocType("Payment Entry")
	rows = (
		frappe.qb.from_(cheque)
		.join(pe)
		.on(pe.name == cheque.payment_entry)
		.select(
			cheque.name,
			cheque.cheque_no,
			cheque.cheque_date,
			cheque.amount,
			pe.party_type,
			pe.party,
			pe.party_name,
		)
		.where(cheque.company == company)
		.where(cheque.docstatus == 1)
		.where(cheque.status == "Issued")
		.where(pe.docstatus == 1)
		.where(pe.clearance_date.isnull())
		.where(cheque.us_escheat_entry.isnull() | (cheque.us_escheat_entry == ""))
		.where(cheque.cheque_date <= getdate(on_date))
		.run(as_dict=True)
	)
	kinds = {"Supplier": "vendor_check", "Employee": "payroll_check", "Customer": "refund_check"}
	return [
		frappe._dict(
			kind=kinds.get(r.party_type, "vendor_check"),
			reference_doctype="Cheque",
			reference_name=r.name,
			party_type=r.party_type,
			party=r.party,
			owner_name=r.party_name or r.party,
			last_activity_date=getdate(r.cheque_date),
			amount=flt(r.amount),
			cheque_no=r.cheque_no,
		)
		for r in rows
	]


def receipt_credits(company: str, on_date, receipt: str | None = None) -> list:
	"""The open credit of each submitted customer receipt, from the Payment Ledger (a refund or an
	allocation of the receipt lowers it; the field unallocated_amount of the receipt does not)."""
	from frappe.query_builder.functions import Sum

	ple, pe = frappe.qb.DocType("Payment Ledger Entry"), frappe.qb.DocType("Payment Entry")
	query = (
		frappe.qb.from_(ple)
		.join(pe)
		.on(pe.name == ple.against_voucher_no)
		.select(pe.name, pe.party, pe.party_name, pe.posting_date, Sum(ple.amount).as_("balance"))
		.where(ple.company == company)
		.where(ple.against_voucher_type == "Payment Entry")
		.where(ple.party_type == "Customer")
		.where(ple.delinked == 0)
		.where(pe.docstatus == 1)
		.where(pe.payment_type == "Receive")
		.where(pe.posting_date <= getdate(on_date))
		.groupby(pe.name, pe.party, pe.party_name, pe.posting_date)
	)
	if receipt:
		# A locking read of the ledger rows (no aggregate: PostgreSQL does not lock a SUM); it sees
		# an escheat or a refund that another request committed
		pe_row = frappe.db.get_value(
			"Payment Entry", receipt, ["name", "party", "party_name", "posting_date"], as_dict=True
		)
		amounts = (
			frappe.qb.from_(ple)
			.select(ple.amount)
			.where(ple.company == company)
			.where(ple.against_voucher_type == "Payment Entry")
			.where(ple.against_voucher_no == receipt)
			.where(ple.delinked == 0)
			.for_update()
			.run(pluck=True)
		)
		balance = flt(sum(flt(a) for a in amounts), 2)
		return [frappe._dict(pe_row, balance=balance)] if pe_row and balance < 0 else []
	return [r for r in query.run(as_dict=True) if flt(r.balance, 2) < 0]


def customer_balances(company: str, customers: set, on_date, lock: bool = False) -> dict:
	"""{customer: balance} in the Payment Ledger on the date (below zero: the company owes the
	customer; an open invoice of the customer offsets a credit)."""
	from frappe.query_builder.functions import Sum

	if not customers:
		return {}
	ple = frappe.qb.DocType("Payment Ledger Entry")
	rows = (
		frappe.qb.from_(ple)
		.select(ple.party, Sum(ple.amount))
		.where(ple.company == company)
		.where(ple.party_type == "Customer")
		.where(ple.party.isin(list(customers)))
		.where(ple.delinked == 0)
		.where(ple.posting_date <= getdate(on_date))
		.groupby(ple.party)
	)
	if lock:
		# A locking read of the rows, summed here (PostgreSQL does not lock a SUM)
		locked = (
			frappe.qb.from_(ple)
			.select(ple.party, ple.amount)
			.where(ple.company == company)
			.where(ple.party_type == "Customer")
			.where(ple.party.isin(list(customers)))
			.where(ple.delinked == 0)
			.where(ple.posting_date <= getdate(on_date))
			.for_update()
			.run()
		)
		out = {}
		for party, amount in locked:
			out[party] = flt(out.get(party, 0) + flt(amount), 2)
		return out
	return {r[0]: flt(r[1]) for r in rows.run()}


def customer_credits(company: str, on_date) -> list:
	"""Customer receipts with an open credit and credit notes with a credit left, dated on or before
	the date."""
	out = [
		frappe._dict(
			kind="customer_credit",
			reference_doctype="Payment Entry",
			reference_name=r.name,
			party_type="Customer",
			party=r.party,
			owner_name=r.party_name or r.party,
			last_activity_date=getdate(r.posting_date),
			amount=flt(-flt(r.balance), 2),
		)
		for r in receipt_credits(company, on_date)
	]
	for r in frappe.get_all(
		"Sales Invoice",
		filters={
			"company": company,
			"docstatus": 1,
			"is_return": 1,
			"outstanding_amount": ["<", 0],
			"posting_date": ["<=", getdate(on_date)],
		},
		fields=["name", "customer", "customer_name", "posting_date", "outstanding_amount", "conversion_rate"],
	):
		out.append(
			frappe._dict(
				kind="credit_note",
				reference_doctype="Sales Invoice",
				reference_name=r.name,
				party_type="Customer",
				party=r.customer,
				owner_name=r.customer_name or r.customer,
				last_activity_date=getdate(r.posting_date),
				amount=flt(-flt(r.outstanding_amount) * flt(r.conversion_rate or 1), 2),
			)
		)
	# A credit is never more than what the company owes the customer in all (a refund that is not
	# reconciled with the receipt leaves the receipt open but the customer at zero)
	balances = customer_balances(company, {p.party for p in out}, on_date)
	left = {party: max(-balance, 0.0) for party, balance in balances.items()}
	limited = []
	for p in sorted(out, key=lambda p: p.last_activity_date):
		p.amount = flt(min(p.amount, left.get(p.party, 0.0)), 2)
		left[p.party] = flt(left.get(p.party, 0.0) - p.amount, 2)
		if p.amount > 0:
			limited.append(p)
	return limited


def properties(company: str, on_date, state: str | None = None) -> list:
	"""Each property of the company on the date with its state, period and the date it is presumed
	abandoned (None when no stored rule gives a period)."""
	done = escheated_references(company)
	rules = state_rules()
	holder_state = company_state(company)
	found = outstanding_checks(company, on_date) + customer_credits(company, on_date)
	addresses = default_addresses({(p.party_type, p.party) for p in found})
	out = []
	for p in found:
		if (p.reference_doctype, p.reference_name) in done:
			continue
		p.owner_address, state_code = addresses.get((p.party_type, p.party), (None, None))
		p.state = state_code or holder_state
		if state and p.state != state:
			continue
		p.property_type = KINDS[p.kind][0]
		p.dormancy_years = (rules.get(p.state or "") or {}).get("dormancy_years", {}).get(KINDS[p.kind][1])
		p.dormant_on = (
			add_months(p.last_activity_date, round(p.dormancy_years * 12)) if p.dormancy_years else None
		)
		p.reportable = bool(p.dormant_on and p.dormant_on <= getdate(on_date))
		if not p.dormancy_years:
			p.note = _("No stored dormancy period for {0} in {1}: check the state rule.").format(
				KINDS[p.kind][1], p.state or _("no state")
			)
		elif not p.owner_address:
			p.note = _(
				"The owner has no address: the state of the holder is used. Add the last known address of the owner."
			)
		out.append(p)
	return sorted(out, key=lambda p: (p.state or "", p.dormant_on or getdate("9999-12-31")))


def check_open(company: str, item, report: str | None = None):
	"""The property is still open: not escheated by another report, not cleared, not allocated or
	refunded (the user may have changed it after the report was saved). The source row is locked."""
	if item.reference_doctype == "Cheque":
		row = frappe.db.get_value(
			"Cheque",
			item.reference_name,
			["us_escheat_entry", "status", "payment_entry"],
			as_dict=True,
			for_update=True,
		)
		cleared = row and frappe.db.get_value("Payment Entry", row.payment_entry, "clearance_date")
		if not row or row.us_escheat_entry or row.status != "Issued" or cleared:
			frappe.throw(
				_(
					"Check {0} is no longer outstanding (moved to unclaimed property, cleared or cancelled)."
				).format(item.reference_name),
				title=_("Unclaimed Property"),
			)
		return
	frappe.db.get_value(item.reference_doctype, item.reference_name, "name", for_update=True)
	if (item.reference_doctype, item.reference_name) in escheated_references(company, exclude=report):
		frappe.throw(
			_("{0} is already in a submitted report.").format(item.reference_name),
			title=_("Unclaimed Property"),
		)
	if item.reference_doctype == "Payment Entry":
		rows = receipt_credits(company, "9999-12-31", receipt=item.reference_name)
		open_amount = -flt(rows[0].balance) if rows else 0.0
	else:
		values = frappe.db.get_value(
			item.reference_doctype,
			item.reference_name,
			["outstanding_amount", "conversion_rate"],
			as_dict=True,
			for_update=True,
		)
		open_amount = -flt(values.outstanding_amount) * flt(values.conversion_rate or 1) if values else 0.0
	# A refund paid after the date of the report, and not reconciled with the credit, also lowers
	# what the company owes the customer now
	now_owed = -customer_balances(company, {item.party}, "9999-12-31", lock=True).get(item.party, 0.0)
	if flt(max(now_owed, 0.0), 2) < flt(min(open_amount, item.amount), 2):
		frappe.throw(
			_(
				"Since the date of the report, an invoice or a refund of {0} lowered what the company owes the customer to {1}. Allocate or reconcile the credit {2}, or remove it from the report."
			).format(
				item.party, frappe.format(max(now_owed, 0.0), {"fieldtype": "Currency"}), item.reference_name
			),
			title=_("Unclaimed Property"),
		)
	if flt(open_amount, 2) < flt(item.amount, 2):
		frappe.throw(
			_("The credit of {0} is now {1}: get the property of the report again.").format(
				item.reference_name, frappe.format(open_amount, {"fieldtype": "Currency"})
			),
			title=_("Unclaimed Property"),
		)


def escheat(company: str, item, posting_date, report: str | None = None) -> str:
	"""Move one property to the unclaimed property liability. Returns the entry."""
	check_open(company, item, report)
	liability = frappe.get_cached_value("Company", company, "us_unclaimed_property_account")
	if not liability:
		frappe.throw(
			_("Set the Unclaimed Property Liability Account of {0}.").format(frappe.bold(company)),
			title=_("Unclaimed Property"),
		)
	amount = flt(item.amount, 2)
	remark = _("Unclaimed property: {0} {1} moved to the liability for the state report").format(
		_(item.reference_doctype), item.reference_name
	)
	if item.reference_doctype == "Cheque":
		cheque = frappe.get_doc("Cheque", item.reference_name)
		bank = frappe.db.get_value("Bank Account", cheque.bank_account, "account")
		check_currency(company, bank, item)
		rows = [
			{"account": bank, "debit_in_account_currency": amount},
			{"account": liability, "credit_in_account_currency": amount},
		]
		voucher_type = "Bank Entry"
	else:
		if item.reference_doctype == "Payment Entry":
			receivable = frappe.db.get_value("Payment Entry", item.reference_name, "paid_from")
			# Against the receipt: its unallocated credit is used, so it cannot be applied again
			party_row = {
				"account": receivable,
				"party_type": "Customer",
				"party": item.party,
				"reference_type": "Payment Entry",
				"reference_name": item.reference_name,
			}
		else:
			receivable = frappe.db.get_value("Sales Invoice", item.reference_name, "debit_to")
			party_row = {
				"account": receivable,
				"party_type": "Customer",
				"party": item.party,
				"reference_type": "Sales Invoice",
				"reference_name": item.reference_name,
			}
		check_currency(company, receivable, item)
		rows = [
			{**party_row, "debit_in_account_currency": amount},
			{"account": liability, "credit_in_account_currency": amount},
		]
		voucher_type = "Journal Entry"
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": voucher_type,
			"company": company,
			"posting_date": getdate(posting_date),
			"cheque_no": item.get("cheque_no") or item.reference_name,
			"cheque_date": getdate(posting_date),
			"user_remark": remark,
			"accounts": rows,
		}
	)
	entry.flags.ignore_permissions = True
	entry.insert()
	entry.submit()
	if item.reference_doctype == "Cheque":
		# The check will never clear: the payment and the entry that puts the cash back in the bank
		# clear together on the date of the move, so the bank reconciliation has nothing left open
		frappe.db.set_value(
			"Cheque", item.reference_name, "us_escheat_entry", entry.name, update_modified=False
		)
		payment = frappe.db.get_value("Cheque", item.reference_name, "payment_entry")
		frappe.db.set_value(
			"Payment Entry", payment, "clearance_date", getdate(posting_date), update_modified=False
		)
		frappe.db.set_value(
			"Journal Entry", entry.name, "clearance_date", getdate(posting_date), update_modified=False
		)
	return entry.name


def check_currency(company: str, account: str, item):
	currency = frappe.get_cached_value("Account", account, "account_currency")
	if currency != frappe.get_cached_value("Company", company, "default_currency"):
		frappe.throw(
			_("{0} is in {1}: move property in a foreign currency to unclaimed property by hand.").format(
				item.reference_name, currency
			),
			title=_("Unclaimed Property"),
		)


def undo_escheat(company: str, item):
	"""Cancel the escheat entry of the item: only the entry that the escheat made (the link on the
	check, or an entry of the company that references the credit)."""
	if not item.escheat_entry or not frappe.db.exists("Journal Entry", item.escheat_entry):
		return
	entry = frappe.get_doc("Journal Entry", item.escheat_entry)
	if item.reference_doctype == "Cheque":
		ours = frappe.db.get_value("Cheque", item.reference_name, "us_escheat_entry") == entry.name
	else:
		ours = any(row.reference_name == item.reference_name for row in entry.accounts)
	if entry.company != company or not ours:
		frappe.throw(
			_("{0} is not the unclaimed property entry of {1}.").format(entry.name, item.reference_name),
			title=_("Unclaimed Property"),
		)
	if item.reference_doctype == "Cheque":
		frappe.db.set_value("Cheque", item.reference_name, "us_escheat_entry", None, update_modified=False)
		payment = frappe.db.get_value("Cheque", item.reference_name, "payment_entry")
		frappe.db.set_value("Payment Entry", payment, "clearance_date", None, update_modified=False)
	if entry.docstatus == 1:
		entry.flags.ignore_permissions = True
		entry.cancel()


@frappe.whitelist(methods=["GET"])
def get_properties(company: str, on_date: str, state: str | None = None) -> list:
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission(REPORT, "read", throw=True)
	if not applies(company, AREA):
		return []
	return properties(company, on_date, state)
