# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""SL-01: the dormancy period and due date of one state and property type."""

import calendar

import frappe
from frappe import _
from frappe.model.document import Document


class UnclaimedPropertyRule(Document):
	def validate(self):
		self.state = (self.state or "").upper()
		month, day = int(self.report_due_month or 0), int(self.report_due_day or 0)
		# A due date that is a real day of each year (February 29 is not)
		if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(2023, month)[1]:
			frappe.throw(
				_("Enter the report due date as a real month and day."), title=_("Unclaimed Property")
			)
		if self.dormancy_years is None or self.dormancy_years <= 0:
			frappe.throw(_("Enter a dormancy period of more than zero years."), title=_("Unclaimed Property"))
		before = self.get_doc_before_save()
		was_shipped = bool(before and before.shipped)
		if (self.shipped or was_shipped) and not self.flags.from_sync:
			frappe.throw(
				_("A shipped rule follows its stored source. Add your own rule for {0} to change it.").format(
					self.state
				),
				title=_("Unclaimed Property"),
			)

	def on_trash(self):
		if self.shipped and not self.flags.ignore_permissions:
			frappe.throw(
				_("A shipped rule cannot be deleted. Add your own rule to change it."),
				title=_("Unclaimed Property"),
			)
