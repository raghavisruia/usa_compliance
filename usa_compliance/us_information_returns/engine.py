"""The 1099 engine (INF-01 to INF-05): the reportable payments of one company in one calendar year.

- A payment counts in the calendar year of its payment date (INF-01), on the cash basis (INF-03):
  Payment Entries, paid Purchase Invoices and bank or cash Journal Entries to a supplier.
- The box of a payment comes from the bills it pays: the 1099 box of each bill line, else the
  default box of its expense account (INF-02). A payment that pays no bill goes in 1099-NEC box 1a.
- A payment through a Mode of Payment of the kind "Card or payment processor" is left out (INF-04).
- A form is due when a box reaches its threshold of the tax year (US Tax Year Value), or at any
  amount when tax was withheld or the payee is subject to backup withholding (INF-05).
"""

from collections import defaultdict
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.us_information_returns import boxes
from usa_compliance.us_payee_tax.payee import payee_of
from usa_compliance.us_payee_tax.payee_tax import (
	has_valid_w9,
	is_w8,
	open_b_notices,
	w8_in_effect,
)
from usa_compliance.us_payee_tax.withholding import BACKUP_CATEGORY

CARD = "Card or payment processor"
DEFAULT_BOX = ("1099-NEC", "1a")
STATUS_READY, STATUS_EXCEPTION, STATUS_BELOW, STATUS_EXCLUDED = (
	"Ready",
	"Exception",
	"Below threshold",
	"Excluded",
)


@dataclass
class Payee:
	party: str
	amounts: dict = field(default_factory=lambda: defaultdict(float))  # (form, box) -> amount
	withheld: float = 0.0
	card_amount: float = 0.0
	no_box: float = 0.0  # paid for bill lines with no 1099 box on the line or its account
	payments: list = field(default_factory=list)


def year_range(tax_year: int) -> list[str]:
	return [f"{tax_year}-01-01", f"{tax_year}-12-31"]


def card_modes() -> set[str]:
	return set(frappe.get_all("Mode of Payment", {"us_payment_kind": CARD}, pluck="name"))


def bill_boxes(bill: str, cache: dict) -> list[tuple[tuple | None, float, bool]]:
	"""[(box, share, chosen)] of a Purchase Invoice: each line's box by its share of the net amount;
	`chosen` is False when neither the line nor its account names a box (not even "Not reportable")."""
	if bill in cache:
		return cache[bill]
	items = frappe.get_all(
		"Purchase Invoice Item",
		{"parent": bill, "parenttype": "Purchase Invoice"},
		["us_1099_box", "expense_account", "base_net_amount"],
	)
	total = sum(flt(i.base_net_amount) for i in items) or 1.0
	shares = []
	for item in items:
		option = item.us_1099_box or frappe.get_cached_value("Account", item.expense_account, "us_1099_box")
		shares.append((boxes.parse_box(option), flt(item.base_net_amount) / total, bool(option)))
	cache[bill] = shares
	return shares


def add_amount(payee: Payee, amount: float, bill: str | None, cache: dict):
	if not bill:
		payee.amounts[DEFAULT_BOX] += amount
		return
	for box, share, chosen in bill_boxes(bill, cache):
		if box:
			payee.amounts[box] += amount * share
		elif not chosen:
			payee.no_box += amount * share


def collect(company: str, tax_year: int) -> dict[str, Payee]:
	"""The payments of the calendar year, by supplier."""
	payees: dict[str, Payee] = {}
	cards = card_modes()
	cache: dict = {}

	def payee_of(party):
		return payees.setdefault(party, Payee(party))

	# ACH-03: a payment that the bank returned withholds nothing
	from usa_compliance.us_banking.returns import payment_reversal_journals, reversed_payment_entries

	returned = reversed_payment_entries(company)
	reversals = payment_reversal_journals(company)
	# Payment Entries to a supplier.
	for pe in frappe.get_all(
		"Payment Entry",
		{
			"company": company,
			"docstatus": 1,
			"payment_type": "Pay",
			"party_type": "Supplier",
			"posting_date": ["between", year_range(tax_year)],
		},
		[
			"name",
			"party",
			"base_paid_amount",
			"mode_of_payment",
			"target_exchange_rate",
			"unallocated_amount",
		],
	):
		if pe.name in returned:
			# The bank returned the payment (in its year or later): nothing reached the payee
			continue
		payee = payee_of(pe.party)
		if pe.mode_of_payment in cards:
			payee.card_amount += flt(pe.base_paid_amount)
			continue
		payee.payments.append(pe.name)
		# The allocated amounts are in the currency of the party account (paid to).
		rate = flt(pe.target_exchange_rate) or 1.0
		all_refs = frappe.get_all(
			"Payment Entry Reference",
			{"parent": pe.name, "parenttype": "Payment Entry"},
			["reference_doctype", "reference_name", "allocated_amount"],
		)
		refs = [r for r in all_refs if r.reference_doctype == "Purchase Invoice"]
		# The payee gets what the bills take plus the rest of the payment (an advance, or a Purchase
		# Order or a Journal Entry that it pays, in the default box), and never more than the payment:
		# a discount (a deduction row) pays less than the bills take, and a fee row is not the payee's
		allocated = sum(flt(ref.allocated_amount) * rate for ref in refs)
		other = sum(
			flt(r.allocated_amount) * rate for r in all_refs if r.reference_doctype != "Purchase Invoice"
		)
		advance = max(flt(pe.unallocated_amount) * rate, 0.0) + max(other, 0.0)
		paid = min(flt(pe.base_paid_amount), allocated + advance)
		scale = min(paid / allocated, 1.0) if allocated > 0.005 else 0.0
		for ref in refs:
			add_amount(payee, flt(ref.allocated_amount) * rate * scale, ref.reference_name, cache)
		rest = paid - allocated * scale
		if rest > 0.005:
			add_amount(payee, rest, None, cache)
		withheld = frappe.get_all(
			"Tax Withholding Entry",
			{
				"parent": pe.name,
				"parenttype": "Payment Entry",
				"tax_withholding_category": BACKUP_CATEGORY,
				"status": ("!=", "Duplicate"),
			},
			[{"SUM": "withholding_amount", "as": "total"}],
		)
		payee.withheld += flt(withheld[0].total) if withheld else 0.0

	# Purchase Invoices paid on the spot.
	for pi in frappe.get_all(
		"Purchase Invoice",
		{
			"company": company,
			"docstatus": 1,
			"is_paid": 1,
			"posting_date": ["between", year_range(tax_year)],
		},
		["name", "supplier", "base_paid_amount", "mode_of_payment"],
	):
		payee = payee_of(pi.supplier)
		if pi.mode_of_payment in cards:
			payee.card_amount += flt(pi.base_paid_amount)
			continue
		payee.payments.append(pi.name)
		add_amount(payee, flt(pi.base_paid_amount), pi.name, cache)

	# Bank and cash Journal Entries that pay a supplier.
	je, jea = frappe.qb.DocType("Journal Entry"), frappe.qb.DocType("Journal Entry Account")
	rows = (
		frappe.qb.from_(jea)
		.join(je)
		.on(je.name == jea.parent)
		.select(
			jea.parent,
			jea.party,
			jea.debit,
			jea.credit,
			jea.reference_type,
			jea.reference_name,
			je.voucher_type,
			je.mode_of_payment,
		)
		.where(
			(je.company == company)
			& (je.docstatus == 1)
			& (je.posting_date[year_range(tax_year)[0] : year_range(tax_year)[1]])
			& (jea.party_type == "Supplier")
			& ((jea.debit > 0) | (jea.credit > 0))
		)
		.run(as_dict=True)
	)
	for row in rows:
		if row.parent in reversals:
			# The reversal of a returned Payment Entry (see `returned` above)
			continue
		if row.voucher_type not in ("Bank Entry", "Cash Entry") and not has_bank_row(row.parent):
			continue
		payee = payee_of(row.party)
		if row.mode_of_payment in cards:
			payee.card_amount += flt(row.debit)
			continue
		payee.payments.append(row.parent)
		bill = row.reference_name if row.reference_type == "Purchase Invoice" else None
		add_amount(payee, flt(row.debit) - flt(row.credit), return_of(bill), cache)

	# Refunds from a supplier lower its amounts (review P03-1): a Receive entry from the supplier.
	for pe in frappe.get_all(
		"Payment Entry",
		{
			"company": company,
			"docstatus": 1,
			"payment_type": "Receive",
			"party_type": "Supplier",
			"posting_date": ["between", year_range(tax_year)],
		},
		["name", "party", "base_received_amount", "mode_of_payment"],
	):
		if pe.party not in payees or pe.mode_of_payment in cards:
			continue
		payee = payees[pe.party]
		bill = frappe.db.get_value(
			"Payment Entry Reference",
			{"parent": pe.name, "parenttype": "Payment Entry", "reference_doctype": "Purchase Invoice"},
			"reference_name",
		)
		add_amount(payee, -flt(pe.base_received_amount), return_of(bill), cache)
	return payees


def return_of(bill: str | None) -> str | None:
	"""The bill whose boxes a refund lowers: the original of a debit note, else the bill itself."""
	if not bill:
		return None
	return frappe.db.get_value("Purchase Invoice", bill, "return_against") or bill


def has_bank_row(journal_entry: str) -> bool:
	accounts = frappe.get_all("Journal Entry Account", {"parent": journal_entry}, pluck="account")
	return any(frappe.get_cached_value("Account", a, "account_type") in ("Bank", "Cash") for a in accounts)


def results(company: str, tax_year: int) -> list[dict]:
	"""One row for each payee and form, with its status (Ready, Exception, Below threshold,
	Excluded) and the reason of a status that is not Ready."""
	out = []
	for party, payee in sorted(collect(company, tax_year).items()):
		reports = frappe.db.get_value("Supplier", party, "us_report_1099")
		profile = payee_of("Supplier", party)
		# Backup withholding for no TIN or an unsigned W-9 is for 1099 payees only; an IRS notice
		# and a B-notice of this company apply to any payee (payee_tax.needs_backup_withholding).
		subject = (
			bool(payee.withheld)
			or bool(
				profile
				and profile.backup_withholding
				and (reports or profile.backup_withholding_reason == "IRS notice")
			)
			or bool(open_b_notices(profile, company))
		)
		if is_w8(profile) and w8_in_effect(profile, f"{tax_year}-12-31"):
			out.append(
				row(
					party,
					None,
					payee,
					STATUS_EXCLUDED,
					_("Foreign payee with a W-8: Form 1042-S, not 1099"),
					profile,
				)
			)
			out[-1]["w8"] = True
			continue
		if not reports and not subject:
			continue
		forms = defaultdict(dict)
		for (form, box), amount in payee.amounts.items():
			forms[form][box] = flt(amount, 2)
		if not forms and payee.card_amount:
			out.append(
				row(
					party,
					None,
					payee,
					STATUS_EXCLUDED,
					_("Paid only by card or payment processor (Form 1099-K)"),
					profile,
				)
			)
			continue
		withheld_form = next((f for f in boxes.FORMS if forms.get(f)), "1099-NEC")

		if payee.withheld:
			forms.setdefault(withheld_form, {})
		# Review P03-2: a payment for bill lines with no 1099 box keeps every form of the payee out
		# of the lock, so no form is locked with a part of the amount.
		no_box = ""
		if payee.no_box >= 0.005 and (reports or subject):
			no_box = _(
				"{0} was paid for bill lines with no 1099 box. Set the box on the bill line or the default box of its account, or choose Not reportable."
			).format(frappe.format(flt(payee.no_box, 2), "Currency"))
			if not forms:
				out.append(row(party, None, payee, STATUS_EXCEPTION, no_box, profile))
		for form, amounts in forms.items():
			withheld = payee.withheld if form == withheld_form else 0.0
			status, reason = form_status(form, amounts, withheld, subject, tax_year, profile)
			if no_box:
				status, reason = STATUS_EXCEPTION, no_box
			out.append(row(party, form, payee, status, reason, profile, amounts, withheld))
	return out


def form_status(form, amounts, withheld, subject, tax_year, profile) -> tuple[str, str]:
	due = subject or withheld > 0
	for box, amount in amounts.items():
		limit = boxes.threshold(form, box, tax_year)
		if limit is None:
			return STATUS_EXCEPTION, _(
				"No 1099 threshold is set for {0} box {1} in {2}. Add the US Tax Year Value 1099_threshold:{0}:{1}, or change the box of the bill."
			).format(form, box, tax_year)
		if amount >= limit and (amount > 0 or limit == 0):
			due = True
	if not due:
		return STATUS_BELOW, _("Below the threshold of the tax year")
	missing = missing_data(profile)
	if missing:
		return STATUS_EXCEPTION, missing
	return STATUS_READY, ""


def missing_data(profile) -> str:
	if not profile or not has_valid_w9(profile):
		return _("No signed W-9 with a TIN")
	if not (profile.address_line1 and profile.city and profile.state and profile.pincode):
		# The IRIS file needs the street, city, state and ZIP code of the recipient.
		return _("No full address on the W-9: street, city, state and ZIP code")
	return ""


def row(party, form, payee, status, reason, profile, amounts=None, withheld=0.0) -> dict:
	return {
		"party": party,
		"form": form,
		"status": status,
		"reason": reason,
		"payee_id": profile.payee_id if profile else None,
		"legal_name": (profile.legal_name if profile else None) or party,
		"tin_masked": profile.tin_masked if profile else None,
		"amounts": amounts or {},
		"total": flt(sum((amounts or {}).values()), 2),
		"withheld": flt(withheld, 2),
		"card_amount": flt(payee.card_amount, 2),
	}
