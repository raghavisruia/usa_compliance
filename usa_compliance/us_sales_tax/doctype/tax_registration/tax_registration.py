# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

TITLE = "Tax Registration"


class TaxRegistration(Document):
	def validate(self):
		if self.end_date and getdate(self.end_date) < getdate(self.start_date):
			frappe.throw(_("The end date is before the start date."), title=_(TITLE))
		if self.due_day and not 1 <= int(self.due_day) <= 31:
			frappe.throw(_("The due day is a day of the month, 1 to 31."), title=_(TITLE))
		if self.reporting_basis == "Cash":
			from usa_compliance.us_sales_tax.liability import cash_basis_states

			if self.tax_type != "Sales and use" or self.state not in cash_basis_states():
				frappe.throw(
					_(
						"{0} does not allow cash basis sales tax reporting in the rules that the app has. Use the accrual basis."
					).format(self.state),
					title=_(TITLE),
				)
		if self.tax_type == "Sales and use" and not self.accounts:
			# The report, the return and the exemption find the sales tax by these accounts
			frappe.throw(_("Add the tax payable accounts of the registration."), title=_(TITLE))
		for row in self.accounts:
			if frappe.db.get_value("Account", row.account, "company") != self.company:
				frappe.throw(
					_("Row #{0}: the account is not of {1}.").format(row.idx, self.company), title=_(TITLE)
				)
		# One registration of a state and tax type at a time: two would file the same tax twice
		for other in frappe.get_all(
			TITLE,
			filters={
				"company": self.company,
				"state": self.state,
				"tax_type": self.tax_type,
				"name": ["!=", self.name or ""],
			},
			fields=["name", "start_date", "end_date"],
		):
			starts_before_other_ends = not other.end_date or getdate(self.start_date) <= getdate(
				other.end_date
			)
			ends_after_other_starts = not self.end_date or getdate(self.end_date) >= getdate(other.start_date)
			if starts_before_other_ends and ends_after_other_starts:
				frappe.throw(
					_("Tax Registration {0} of the same state and tax type has dates that overlap.").format(
						other.name
					),
					title=_(TITLE),
				)
