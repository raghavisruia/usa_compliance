"""Backup withholding (PTP-04) and state nonresident withholding (PTP-08) on a Payment Entry.

Both use a core Tax Withholding Category. The core taxes only the unallocated and advance part of a
payment, but US withholding applies to the whole reportable payment. So the app sets the category
and writes the withholding entry itself (`override_tax_withholding_entries`), and the core posts it
(DEC-030). A payment carries one category (a core limit): backup withholding comes first, because
it replaces the other withholding of the payee.
"""

import frappe
from frappe import _
from frappe.utils import flt, get_year_start, getdate

from usa_compliance.scope import US_COUNTRY, applies
from usa_compliance.sources import load_data
from usa_compliance.tax_year import get_value
from usa_compliance.us_payee_tax.payee import payee_of
from usa_compliance.us_payee_tax.payee_tax import needs_backup_withholding, resident_state_of

BACKUP_CATEGORY = "US Backup Withholding"
BACKUP_ACCOUNT = "Backup Withholding Payable"
STATE_ACCOUNT = "State Withholding Payable"
RULE = "US State Withholding Rule"
APP_CATEGORIES_KEY = "usa_compliance_withholding_categories"


def state_category(state: str) -> str:
	return f"US {state} Nonresident Withholding"


# Setup ----------------------------------------------------------------------------------------


def setup_withholding():
	"""On install and migrate: for each US company the accounts and the categories, then the rules
	of the data file. Idempotent. With no US company there is nothing to set up."""
	for company in frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name", order_by="lft asc"):
		setup_company(company)
	sync_state_rules()


def state_rows() -> list[dict]:
	# SRC: SRC-STL-06 1017.html questions 10 and 13 (data/state_withholding_rules.json)
	return load_data("state_withholding_rules")["rows"]


def setup_company(company: str):
	backup_account = ensure_account(company, BACKUP_ACCOUNT)
	if backup_account:
		ensure_category(BACKUP_CATEGORY, company, backup_account)
	state_account = ensure_account(company, STATE_ACCOUNT)
	if state_account:
		for row in state_rows():
			ensure_category(state_category(row["state"]), company, state_account)


def ensure_account(company: str, account_name: str) -> str | None:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{account_name} - {abbr}"
	if frappe.db.exists("Account", name):
		return name
	if frappe.get_cached_value("Company", company, "parent_company"):
		# ERPNext makes the accounts of a child company from its parent's; the app makes none there.
		return None
	parent = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 1, "root_type": "Liability", "account_type": "Tax"},
		"name",
	) or frappe.db.get_value(
		"Account", {"company": company, "is_group": 1, "root_type": "Liability"}, "name", order_by="lft desc"
	)
	if not parent:
		return None
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"parent_account": parent,
				"company": company,
				"account_type": "Tax",
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def ensure_category(category: str, company: str, account: str):
	"""The category exists with an account row for the company. Its stored rate is 0: the app
	writes each entry with the rate of the date of the payment."""
	if not frappe.db.exists("Tax Withholding Category", category):
		frappe.get_doc(
			{
				"doctype": "Tax Withholding Category",
				"__newname": category,
				"category_name": category,
				"rates": [{"from_date": "2000-01-01", "to_date": "2099-12-31", "tax_withholding_rate": 0}],
				"accounts": [{"company": company, "account": account}],
			}
		).insert(ignore_permissions=True)
		created = set(frappe.parse_json(frappe.db.get_default(APP_CATEGORIES_KEY) or "[]"))
		frappe.db.set_default(APP_CATEGORIES_KEY, frappe.as_json(sorted(created | {category})))
		return
	doc = frappe.get_doc("Tax Withholding Category", category)
	if not any(row.company == company for row in doc.accounts):
		doc.append("accounts", {"company": company, "account": account})
		doc.save(ignore_permissions=True)


def sync_state_rules():
	"""One US State Withholding Rule for each row of the data file whose category exists."""
	for row in state_rows():
		category = state_category(row["state"])
		if not frappe.db.exists("Tax Withholding Category", category):
			continue
		name = f"{row['state']} {row['income']}"
		values = {
			"state": row["state"],
			"rate_percent": row["rate_percent"],
			"threshold": row["threshold"],
			"tax_withholding_category": category,
			"source": row["source"],
		}
		if frappe.db.exists(RULE, name):
			frappe.db.set_value(RULE, name, values)
		else:
			frappe.get_doc({"doctype": RULE, "rule_name": name, **values}).insert(ignore_permissions=True)


# Payment Entry ----------------------------------------------------------------------------------


def recorded_elsewhere(doc) -> bool:
	"""A document that records a payment made in another system, for example one copied from
	QuickBooks. That system decided the withholding, so this app does not add or demand any.
	The integration sets doc.flags.recorded_elsewhere before it saves the document."""
	return bool(doc.flags.get("recorded_elsewhere"))


def before_validate_payment_entry(doc, method=None):
	"""Set the withholding of a payment to a US payee. A draft is never blocked: with no account
	for the company, the payment saves and a strip says what to set up."""
	if doc.payment_type != "Pay" or doc.party_type != "Supplier" or not doc.party:
		return
	if recorded_elsewhere(doc):
		return
	if not applies(doc.company, "payee_tax"):
		return
	plan = withholding_plan(doc)
	# The categories the app sets on a payment: those it made, backup withholding, and the category
	# of each state rule (a site may have made them before the app, so the key alone is not enough).
	app_categories = set(frappe.parse_json(frappe.db.get_default(APP_CATEGORIES_KEY) or "[]"))
	app_categories |= {BACKUP_CATEGORY, *frappe.get_all(RULE, pluck="tax_withholding_category")}
	if not plan:
		if doc.tax_withholding_category in app_categories:
			clear_withholding(doc)
		return
	category, rate, taxable = plan
	if not account_of(category, doc.company):
		return
	doc.apply_tds = 1
	doc.tax_withholding_category = category
	doc.override_tax_withholding_entries = 1
	doc.set(
		"tax_withholding_entries",
		[
			{
				"party_type": doc.party_type,
				"party": doc.party,
				"tax_withholding_category": category,
				"tax_rate": rate,
				"taxable_amount": taxable,
				"withholding_amount": flt(taxable * rate / 100, doc.precision("base_paid_amount")),
				"company": doc.company,
				"currency": frappe.get_cached_value("Company", doc.company, "default_currency"),
				"conversion_rate": flt(doc.target_exchange_rate) or 1,
				"taxable_doctype": doc.doctype,
				"taxable_name": doc.name,
				"withholding_doctype": doc.doctype,
				"withholding_name": doc.name,
				"taxable_date": doc.posting_date,
				"withholding_date": doc.posting_date,
			}
		],
	)


def clear_withholding(doc):
	doc.apply_tds = 0
	doc.tax_withholding_category = None
	doc.override_tax_withholding_entries = 0
	doc.set("tax_withholding_entries", [])


def account_of(category: str, company: str) -> str | None:
	return frappe.db.get_value("Tax Withholding Account", {"parent": category, "company": company}, "account")


def is_card_payment(doc) -> bool:
	"""A payment by a card or a payment processor: the card company reports it (Form 1099-K), and
	the payer does not withhold on it."""
	from usa_compliance.us_information_returns.engine import CARD

	return bool(doc.get("mode_of_payment")) and (
		frappe.get_cached_value("Mode of Payment", doc.mode_of_payment, "us_payment_kind") == CARD
	)


def withholding_plan(doc) -> tuple[str, float, float] | None:
	"""(category, rate, taxable amount) for the payment, or None."""
	if is_card_payment(doc):
		return None
	# The withholding is in the company currency (the base amount of the payment).
	amount = flt(flt(doc.paid_amount) * flt(doc.source_exchange_rate or 1), doc.precision("base_paid_amount"))
	if amount <= 0:
		return None
	if needs_backup_withholding(doc.company, doc.party_type, doc.party, doc.posting_date):
		# SRC: SRC-IRS-09 iw9.pdf page 1 (US Tax Year Value backup_withholding_rate)
		rate = flt(get_value("backup_withholding_rate", doc.posting_date).value)
		return BACKUP_CATEGORY, rate, amount
	return state_plan(doc, amount)


def state_plan(doc, amount) -> tuple[str, float, float] | None:
	"""A payee whose profile names a state rule and a resident state other than the rule's state,
	for services in that state. Withholding starts once the payments of the calendar year pass the
	threshold of the rule; the payment that passes it withholds on its whole amount."""
	profile = payee_of(doc.party_type, doc.party)
	if not profile or not profile.state_withholding_rule:
		return None
	rule = frappe.get_cached_doc(RULE, profile.state_withholding_rule)
	# The resident state is the one the profile names, else the state of the W-9 address.
	resident_state = resident_state_of(profile)
	if resident_state == rule.state or not rule.tax_withholding_category:
		return None
	year_start = get_year_start(getdate(doc.posting_date))
	paid_before = frappe.get_all(
		"Payment Entry",
		filters={
			"docstatus": 1,
			"payment_type": "Pay",
			"party_type": doc.party_type,
			"party": doc.party,
			"company": doc.company,
			"posting_date": ["between", [year_start, doc.posting_date]],
			"name": ["!=", doc.name],
		},
		fields=[{"SUM": "base_paid_amount", "as": "total"}],
	)
	if flt(paid_before[0].total if paid_before else 0) + amount <= flt(rule.threshold):
		return None
	return rule.tax_withholding_category, flt(rule.rate_percent), amount


def check_withholding_account(doc, method=None):
	"""On submit: a payment that needs withholding cannot go out while the company has no account
	for the category. The message names the fix."""
	if doc.payment_type != "Pay" or doc.party_type != "Supplier" or not applies(doc.company, "payee_tax"):
		return
	if recorded_elsewhere(doc):
		return
	plan = withholding_plan(doc)
	if plan and not account_of(plan[0], doc.company):
		frappe.throw(
			_(
				"This payment needs withholding of {0}%, but the Tax Withholding Category {1} has no account for {2}. Add the account to the category, then submit."
			).format(plan[1], plan[0], doc.company),
			title=_("US Withholding"),
		)


def paid_suppliers_without_withholding(doc) -> list[str]:
	"""The suppliers that a paid Purchase Invoice or a Bank or Cash Journal Entry pays. These
	documents cannot hold the withholding of the app (it is set on a Payment Entry)."""
	if doc.doctype == "Purchase Invoice":
		return [doc.supplier] if doc.get("is_paid") and not doc.get("is_return") else []
	if doc.doctype != "Journal Entry":
		return []
	cash = {"Bank", "Cash"}
	pays = doc.voucher_type in ("Bank Entry", "Cash Entry") or any(
		frappe.get_cached_value("Account", row.account, "account_type") in cash for row in doc.accounts
	)
	if not pays:
		return []
	return sorted(
		{
			row.party
			for row in doc.accounts
			if row.party_type == "Supplier" and row.party and flt(row.debit_in_account_currency) > 0
		}
	)


def refuse_payment_without_backup_withholding(doc, method=None):
	"""PTP-04: each payment to a payee under backup withholding withholds. A paid Purchase Invoice
	or a Bank or Cash Journal Entry cannot withhold, so it is refused for such a payee."""
	if not applies(doc.company, "payee_tax"):
		return
	if is_card_payment(doc) or recorded_elsewhere(doc):
		return
	for supplier in paid_suppliers_without_withholding(doc):
		if needs_backup_withholding(doc.company, "Supplier", supplier, doc.posting_date):
			frappe.throw(
				_(
					"{0} is under backup withholding (no W-9 or a B-notice). Pay {0} by a Payment Entry, which withholds the tax."
				).format(supplier),
				title=_("US Withholding"),
			)
