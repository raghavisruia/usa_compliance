# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""OTH-01: one Form 8300 case. The app makes it from the cash receipts; the user records the filing."""

import frappe
from frappe import _
from frappe.model.document import Document


class Form8300Case(Document):
	def validate(self):
		if self.bsa_id and not self.filed_on:
			frappe.throw(_("Enter the date of the filing with the BSA ID."), title=_("Form 8300"))
		self.status = "Filed" if self.filed_on else "Open"

	def on_trash(self):
		if self.status == "Filed" and not self.flags.ignore_permissions:
			frappe.throw(_("A filed Form 8300 case is a record: it cannot be deleted."), title=_("Form 8300"))
