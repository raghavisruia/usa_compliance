"""OTH-01: Form 8300, cash of more than the threshold from one payer.

The rules are those of the IRS Form 8300 reference guide (SRC-IRS-23, data/form_8300.json): cash of
more than the US Tax Year Value form_8300_threshold in one payment, or in payments within one year of
the first payment; the form is due within 15 days (the next business day when that day is a weekend
or a holiday); after a form, a new count starts; the payer gets a statement by January 31 of the next
year. Cash is U.S. or foreign currency, and a monetary instrument when the user marks the form of cash
on the receipt. A payment entry with a mode of payment of type Cash is U.S. currency.

A strip on the Payment Entry tells the user before the save; it never blocks a save (UX-02). The case
gives the data that the user files on the FinCEN BSA E-Filing site.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, getdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.tax_year import get_value

CASE = "Form 8300 Case"
AREA = "payee_tax"


def rules() -> dict:
	return load_data("form_8300")["rows"][0]


def threshold(on_date) -> float:
	return flt(get_value("form_8300_threshold", on_date).value)


def form_of_cash(doc) -> str | None:
	"""The form of cash of a receipt, or None when it is not cash."""
	if doc.get("payment_type") != "Receive":
		return None
	if doc.get("us_form_of_cash"):
		return doc.us_form_of_cash
	if (
		doc.get("mode_of_payment")
		and frappe.get_cached_value("Mode of Payment", doc.mode_of_payment, "type") == "Cash"
	):
		return "U.S. currency"
	return None


def open_receipts(
	company: str, party_type: str, party: str, from_date, to_date, exclude: str | None = None
) -> list:
	"""The submitted cash receipts of the payer that are in no case, in the period, oldest first."""
	pe = frappe.qb.DocType("Payment Entry")
	mop = frappe.qb.DocType("Mode of Payment")
	query = (
		frappe.qb.from_(pe)
		.left_join(mop)
		.on(mop.name == pe.mode_of_payment)
		.select(pe.name, pe.posting_date, pe.base_received_amount.as_("amount"), pe.us_form_of_cash, mop.type)
		.where(pe.company == company)
		.where(pe.party_type == party_type)
		.where(pe.party == party)
		.where(pe.payment_type == "Receive")
		.where(pe.docstatus == 1)
		.where(pe.posting_date[getdate(from_date) : getdate(to_date)])
		.where(pe.us_form_8300_case.isnull() | (pe.us_form_8300_case == ""))
		.where((pe.us_form_of_cash.isnotnull() & (pe.us_form_of_cash != "")) | (mop.type == "Cash"))
		.orderby(pe.posting_date)
		.orderby(pe.creation)
	)
	if exclude:
		query = query.where(pe.name != exclude)
	return [
		frappe._dict(
			name=r.name,
			posting_date=getdate(r.posting_date),
			amount=flt(r.amount),
			form_of_cash=r.us_form_of_cash or "U.S. currency",
		)
		for r in query.run(as_dict=True)
	]


def find_case(receipts: list) -> tuple:
	"""(receipts of the case, date) of the first count over the threshold, else ([], None). A count
	keeps the receipts within one year of its first receipt."""
	window_months = int(rules()["window_months"])
	limits = {}
	count = []
	for receipt in receipts:
		count.append(receipt)
		while count and add_months(count[0].posting_date, window_months) <= receipt.posting_date:
			count.pop(0)
		day = receipt.posting_date
		if day not in limits:
			limits[day] = threshold(day)
		if flt(sum(r.amount for r in count), 2) > limits[day]:
			return list(count), day
	return [], None


def window(posting_date) -> tuple:
	"""The receipts that can be in one count with a receipt of the date: 12 months before and after."""
	months = int(rules()["window_months"])
	return add_months(getdate(posting_date), -months), add_months(getdate(posting_date), months)


def due_date(company: str, threshold_date) -> object:
	"""The 15th day after the cash, moved to the next business day (weekend or a holiday of the
	company's default holiday list)."""
	day = add_days(getdate(threshold_date), int(rules()["due_days"]))
	holiday_list = frappe.get_cached_value("Company", company, "default_holiday_list")
	holidays = (
		set(frappe.get_all("Holiday", filters={"parent": holiday_list}, pluck="holiday_date"))
		if holiday_list
		else set()
	)
	holidays = {getdate(d) for d in holidays}
	while day.weekday() >= 5 or day in holidays:
		day = add_days(day, 1)
	return day


def statement_date(threshold_date):
	due = rules()["statement_due"]
	year = getdate(threshold_date).year + int(due["year_offset"])
	return getdate(f"{year}-{int(due['month']):02d}-{int(due['day']):02d}")


def on_submit_payment(doc, method=None):
	if not form_of_cash(doc) or not applies(doc.company, AREA):
		return
	make_cases(doc.company, doc.party_type, doc.party, doc.posting_date)


def make_cases(company: str, party_type: str, party: str, posting_date):
	"""Each count over the threshold among the open receipts near the date (a receipt dated before
	the others counts too); after a case, a new count starts."""
	from_date, to_date = window(posting_date)
	made = []
	while True:
		receipts, crossed = find_case(open_receipts(company, party_type, party, from_date, to_date))
		if not receipts:
			return made
		made.append(make_case(company, party_type, party, receipts, crossed))


def make_case(company: str, party_type: str, party: str, receipts: list, crossed):
	case = frappe.get_doc(
		{
			"doctype": CASE,
			"company": company,
			"party_type": party_type,
			"payer": party,
			"threshold_date": crossed,
			"due_on": due_date(company, crossed),
			"statement_due_on": statement_date(crossed),
			"total": flt(sum(r.amount for r in receipts), 2),
			"receipts": [
				{
					"payment_entry": r.name,
					"posting_date": r.posting_date,
					"form_of_cash": r.form_of_cash,
					"amount": r.amount,
				}
				for r in receipts
			],
		}
	).insert(ignore_permissions=True)
	for r in receipts:
		frappe.db.set_value("Payment Entry", r.name, "us_form_8300_case", case.name, update_modified=False)
	frappe.msgprint(
		_("Cash from {0} is more than the Form 8300 threshold: file Form 8300 by {1}. See {2}.").format(
			frappe.bold(party),
			frappe.format(case.due_on, {"fieldtype": "Date"}),
			frappe.get_desk_link(CASE, case.name),
		),
		title=_("Form 8300"),
		indicator="orange",
	)
	return case.name


def on_cancel_payment(doc, method=None):
	"""A cancelled receipt leaves an open case, which is then figured again; a filed case stays (the
	user amends the filing)."""
	name = doc.get("us_form_8300_case")
	if not name or not frappe.db.exists(CASE, name):
		return
	case = frappe.get_doc(CASE, name)
	if case.status == "Filed":
		frappe.msgprint(
			_("{0} is filed with this receipt: file an amended Form 8300 if needed.").format(
				frappe.get_desk_link(CASE, name)
			),
			title=_("Form 8300"),
			indicator="orange",
		)
		return
	for row in case.receipts:
		frappe.db.set_value(
			"Payment Entry", row.payment_entry, "us_form_8300_case", None, update_modified=False
		)
	frappe.delete_doc(CASE, name, ignore_permissions=True, force=True)
	# The other receipts of the case, and the later ones, are counted again; a new case keeps the
	# payer statement date that the user entered on the old one
	made = make_cases(doc.company, doc.party_type, doc.party, case.threshold_date)
	if made and case.payer_statement_sent_on:
		frappe.db.set_value(CASE, made[0], "payer_statement_sent_on", case.payer_statement_sent_on)


@frappe.whitelist(methods=["GET"])
def get_alert(
	company: str,
	party_type: str,
	party: str,
	posting_date: str,
	amount: float,
	mode_of_payment: str | None = None,
	form_of_cash_value: str | None = None,
	name: str | None = None,
) -> dict:
	"""The strip of a draft receipt: the cash of the payer with this receipt is more than the
	threshold (UX-02)."""
	frappe.has_permission("Payment Entry", "read", throw=True)
	if not (company and party_type and party and posting_date) or not applies(company, AREA):
		return {}
	frappe.has_permission("Company", "read", company, throw=True)
	frappe.has_permission(party_type, "read", party, throw=True)
	draft = frappe._dict(
		payment_type="Receive", us_form_of_cash=form_of_cash_value, mode_of_payment=mode_of_payment
	)
	kind = form_of_cash(draft)
	if not kind:
		return {}
	receipts = open_receipts(company, party_type, party, *window(posting_date), exclude=name)
	receipts.append(
		frappe._dict(
			name=name or "new", posting_date=getdate(posting_date), amount=flt(amount), form_of_cash=kind
		)
	)
	receipts.sort(key=lambda r: r.posting_date)
	found, crossed = find_case(receipts)
	if not found:
		return {}
	total = flt(sum(r.amount for r in found), 2)
	return {
		"message": _(
			"Cash from {0} within 12 months is {1}, more than the Form 8300 threshold of {2}. On submit, a Form 8300 case is made with the date to file by: {3}."
		).format(
			party,
			frappe.format(total, {"fieldtype": "Currency"}),
			frappe.format(threshold(crossed), {"fieldtype": "Currency"}),
			frappe.format(due_date(company, crossed), {"fieldtype": "Date"}),
		)
	}


def home_due_dates(company, on_date) -> list[dict]:
	"""Hook usa_compliance_home_due_dates (WS-08): the open Form 8300 cases and their dates to file by."""
	if not applies(company, AREA) or not frappe.has_permission(CASE, "read"):
		return []
	return [
		{
			"date": row.due_on,
			"label": _("Form 8300 for {0}").format(row.payer),
			"route": f"/app/form-8300-case/{row.name}",
		}
		for row in frappe.get_list(
			CASE,
			filters={"company": company, "status": "Open", "due_on": [">=", getdate(on_date)]},
			fields=["name", "payer", "due_on"],
			order_by="due_on",
		)
	]


def home_attention(company, on_date) -> list[dict]:
	"""Hook usa_compliance_home_attention: the open Form 8300 cases past their date to file by."""
	if not applies(company, AREA) or not frappe.has_permission(CASE, "read"):
		return []
	overdue = frappe.get_list(
		CASE, filters={"company": company, "status": "Open", "due_on": ["<", getdate(on_date)]}, pluck="name"
	)
	return [
		{
			"label": _("Form 8300 Cases Past Their Due Date"),
			"count": len(overdue),
			"route": f"/app/form-8300-case?status=Open&due_on=%5B%22%3C%22%2C%22{getdate(on_date)}%22%5D",
		}
	]
