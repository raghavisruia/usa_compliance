# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""ST-10: a sales tax return of a registration for a period."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

from usa_compliance.us_sales_tax import liability, registration

TITLE = "Sales Tax Return"


class SalesTaxReturn(Document):
	def validate(self):
		reg = frappe.get_doc("Tax Registration", self.registration)
		if reg.tax_type != "Sales and use":
			frappe.throw(_("A sales tax return is for a sales and use tax registration."), title=_(TITLE))
		if getdate(self.period_end) < getdate(self.period_start):
			frappe.throw(_("The period ends before it starts."), title=_(TITLE))
		if getdate(self.period_start) < getdate(reg.start_date) or (
			reg.end_date and getdate(self.period_end) > getdate(reg.end_date)
		):
			frappe.throw(
				_("The period is not in the dates of Tax Registration {0}.").format(reg.name), title=_(TITLE)
			)
		self.company, self.state = reg.company, reg.state
		self.basis = liability.basis_of(reg)
		self.due_date = registration.due_date(reg, self.period_end)
		self.validate_no_other_return()
		self.set_amounts()
		if self.is_new() or self.docstatus == 0:
			self.status = "Open"

	def validate_no_other_return(self):
		"""One return of a state for a period: a second one would file and pay the tax twice."""
		other = frappe.db.get_value(
			"Sales Tax Return",
			{
				"company": self.company,
				"state": self.state,
				"docstatus": ["<", 2],
				"name": ["not in", [self.name or "", self.amended_from or ""]],
				"period_start": ["<=", self.period_end],
				"period_end": [">=", self.period_start],
			},
		)
		if other:
			frappe.throw(
				_("Sales Tax Return {0} is for the same registration and an overlapping period.").format(
					other
				),
				title=_(TITLE),
			)

	def set_amounts(self):
		reg = frappe.get_doc("Tax Registration", self.registration)
		rows = liability.liability(
			self.company, self.period_start, self.period_end, self.state, registration=reg
		)
		self.gross_sales = sum(r["gross_sales"] for r in rows)
		self.exempt_sales = sum(r["exempt_sales"] for r in rows)
		self.marketplace_sales = sum(r["marketplace_sales"] for r in rows)
		self.non_taxable_sales = sum(r["non_taxable_sales"] for r in rows)
		self.taxable_sales = sum(r["taxable_sales"] for r in rows)
		self.tax_collected = flt(sum(r["tax"] for r in rows), 2)
		by_account = {}
		for r in rows:
			if flt(r["tax"]):
				by_account[r["account"]] = flt(by_account.get(r["account"], 0) + r["tax"], 2)
		self.set("tax_accounts", [{"account": a, "tax": t} for a, t in sorted(by_account.items()) if t])
		for field in ("vendor_discount", "credits"):
			if flt(self.get(field)) < 0:
				frappe.throw(
					_("{0} cannot be less than zero.").format(_(self.meta.get_label(field))), title=_(TITLE)
				)
		self.tax_due = flt(self.tax_collected - flt(self.vendor_discount) - flt(self.credits), 2)

	def before_submit(self):
		if not self.filed_on:
			frappe.throw(_("Enter the date the return was filed."), title=_(TITLE))
		self.status = "Filed"

	def on_cancel(self):
		# The payment of a cancelled return is cancelled with it
		if self.payment_journal_entry:
			cancel_payment(self.payment_journal_entry)
		self.db_set({"payment_journal_entry": None, "status": "Cancelled"})

	@frappe.whitelist(methods=["POST"])
	def undo_payment(self) -> None:
		"""Cancel a wrong payment: the return is Filed again and can record a new payment."""
		stored = frappe.get_doc(self.doctype, self.name, for_update=True)
		stored.check_permission("submit")
		if stored.docstatus != 1 or not stored.payment_journal_entry:
			frappe.throw(_("The return has no payment."), title=_(TITLE))
		cancel_payment(stored.payment_journal_entry)
		stored.db_set({"payment_journal_entry": None, "status": "Filed"})

	@frappe.whitelist(methods=["POST"])
	def record_payment(self, bank_account: str, posting_date: str | None = None) -> str:
		"""A Bank Entry that pays the tax due to the agency: debit each tax payable account by its tax,
		credit the bank ledger by the tax due."""
		stored = frappe.get_doc(self.doctype, self.name, for_update=True)
		stored.check_permission("submit")
		frappe.has_permission("Journal Entry", "create", throw=True)
		if stored.docstatus != 1 or stored.payment_journal_entry:
			frappe.throw(_("Record the payment of a filed return, once."), title=_(TITLE))
		if flt(stored.tax_due) <= 0:
			frappe.throw(_("The return has no tax due."), title=_(TITLE))
		reg = frappe.get_doc("Tax Registration", stored.registration)
		bank = frappe.db.get_value(
			"Bank Account", bank_account, ["account", "company", "is_company_account"], as_dict=True
		)
		if not bank or not bank.is_company_account or bank.company != stored.company:
			frappe.throw(
				_("Bank Account {0} is not a bank account of {1}.").format(bank_account, stored.company),
				title=_(TITLE),
			)
		# Each payable account is cleared by its own tax (sales tax by the account of its tax rows,
		# use tax on the Use Tax Payable account); the discount that the state lets the seller keep
		# is income; the credits are earlier payments, which are on the first payable account; the
		# bank pays the rest (DEC-154)
		discount, credits = flt(stored.vendor_discount), flt(stored.credits)
		if any(not row.account for row in stored.tax_accounts):
			frappe.throw(_("A tax line of the return has no payable account."), title=_(TITLE))
		rows = [
			{"account": row.account, "debit_in_account_currency": flt(row.tax, 2)}
			for row in stored.tax_accounts
			if flt(row.tax)
		]
		if not rows:
			frappe.throw(_("The return has no tax by account. Save it again."), title=_(TITLE))
		rows.append(
			{
				"account": bank.account,
				"bank_account": bank_account,
				"credit_in_account_currency": stored.tax_due,
			}
		)
		if credits:
			rows.append({"account": stored.tax_accounts[0].account, "credit_in_account_currency": credits})
		if discount:
			if not reg.vendor_discount_account:
				frappe.throw(
					_("Set the vendor discount account of Tax Registration {0}.").format(reg.name),
					title=_(TITLE),
				)
			rows.append({"account": reg.vendor_discount_account, "credit_in_account_currency": discount})
		entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Bank Entry",
				"company": stored.company,
				"posting_date": posting_date or stored.filed_on,
				"cheque_no": stored.confirmation_number or stored.name,
				"cheque_date": posting_date or stored.filed_on,
				"user_remark": _("Sales tax return {0}, {1}, {2} to {3}").format(
					stored.name, stored.state, stored.period_start, stored.period_end
				),
				"accounts": rows,
			}
		)
		entry.insert()
		entry.submit()
		stored.db_set({"payment_journal_entry": entry.name, "status": "Paid"})
		return entry.name


def cancel_payment(name: str) -> None:
	entry = frappe.get_doc("Journal Entry", name)
	entry.check_permission("cancel")
	if entry.docstatus == 1:
		# The return links the entry; the return clears the link itself
		entry.flags.ignore_links = True
		entry.cancel()
