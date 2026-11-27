# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""PAY-01: the columns of a provider's journal export and the account of each category."""

import frappe
from frappe import _
from frappe.model.document import Document

from usa_compliance.scope import applies


class PayrollProviderMap(Document):
	def validate(self):
		if not applies(self.company, "payroll_import"):
			frappe.throw(
				_("Payroll import is for a US company with the Payroll journal import area turned on."),
				title=_("Payroll import"),
			)
		if int(self.header_row or 0) < 1:
			frappe.throw(_("The header row is 1 or more."), title=_("Payroll import"))
		if not self.amount_column and not (self.debit_column and self.credit_column):
			frappe.throw(
				_("Enter a debit and a credit column, or one signed amount column."),
				title=_("Payroll import"),
			)
		if self.amount_column and (self.debit_column or self.credit_column):
			frappe.throw(
				_("Use a signed amount column or debit and credit columns, not both."),
				title=_("Payroll import"),
			)
		seen = set()
		for row in self.rows:
			key = (row.provider_category.strip().lower(), (row.department or "").strip().lower())
			if key in seen:
				frappe.throw(
					_("Row {0}: the category {1} is in the map twice.").format(
						row.idx, row.provider_category
					),
					title=_("Payroll import"),
				)
			seen.add(key)
			if row.ignore:
				continue
			self.check_row(row)

	def check_row(self, row):
		if not row.account:
			frappe.throw(
				_("Row {0}: enter the account, or check Ignore.").format(row.idx), title=_("Payroll import")
			)
		for doctype, value in (
			("Account", row.account),
			("Cost Center", row.cost_center),
			("Project", row.project),
		):
			if value and frappe.get_cached_value(doctype, value, "company") != self.company:
				frappe.throw(
					_("Row {0}: {1} {2} is not of {3}.").format(row.idx, _(doctype), value, self.company),
					title=_("Payroll import"),
				)
		if frappe.get_cached_value("Account", row.account, "account_type") in ("Receivable", "Payable"):
			frappe.throw(
				_(
					"Row {0}: {1} needs a party; map the category to a clearing or a liability account that is not Payable."
				).format(row.idx, row.account),
				title=_("Payroll import"),
			)
		if frappe.get_cached_value("Account", row.account, "is_group"):
			frappe.throw(
				_("Row {0}: account {1} is a group.").format(row.idx, row.account), title=_("Payroll import")
			)
		if frappe.get_cached_value("Cost Center", row.cost_center, "is_group") if row.cost_center else False:
			frappe.throw(
				_("Row {0}: cost center {1} is a group.").format(row.idx, row.cost_center),
				title=_("Payroll import"),
			)
