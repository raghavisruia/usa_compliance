# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class USBookTaxAdjustment(Document):
	def validate(self):
		if not 1900 < int(self.tax_year or 0) < 3000:
			frappe.throw(_("Enter the tax year, for example 2026."), title=_("Book Tax Adjustment"))
