# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""BNK-04: an ACH return and change file of the bank. See us_banking/returns.py."""

import frappe
from frappe import _
from frappe.model.document import Document

from usa_compliance.scope import applies


class ACHReturn(Document):
	def validate(self):
		bank = frappe.db.get_value(
			"Bank Account", self.bank_account, ["is_company_account", "company"], as_dict=True
		)
		if not bank or not bank.is_company_account or not applies(bank.company, "ach"):
			frappe.throw(
				_("ACH returns are for a company bank account of a US company with ACH turned on."),
				title=_("ACH Return"),
			)
		before = None if self.is_new() else self.get_doc_before_save()
		# Only processing changes the status; a processed file never becomes a draft again
		if before and before.status != self.status and not self.flags.from_process:
			frappe.throw(
				_("The status of an ACH Return changes only when it is processed."), title=_("ACH Return")
			)
		if (
			before
			and before.status != "Draft"
			and (before.file != self.file or before.bank_account != self.bank_account)
		):
			frappe.throw(
				_("A processed return file keeps its file and its bank account."), title=_("ACH Return")
			)
		if self.is_new():
			self.status = "Draft"

	def on_trash(self):
		# A processed file is the record of what was reversed; a new import of it would reverse again
		if self.status != "Draft":
			frappe.throw(_("A processed ACH Return cannot be deleted."), title=_("ACH Return"))

	@frappe.whitelist(methods=["GET"])
	def preview_file(self):
		"""How many returns and changes the file holds, for the confirm (UX-05)."""
		self.check_permission("read")
		from usa_compliance.us_banking import returns

		found = returns.parse_return_file(returns.read_file(self.file))
		return {
			"returns": sum(1 for f in found if f["kind"] == "Return"),
			"changes": sum(1 for f in found if f["kind"] == "Change"),
		}

	@frappe.whitelist(methods=["POST"])
	def process_file(self):
		self.check_permission("write")
		frappe.has_permission("Journal Entry", "create", throw=True)
		# The stored document, locked: the copy that the client sends is never processed
		stored = frappe.get_doc(self.doctype, self.name, for_update=True)
		if stored.status != "Draft":
			frappe.throw(_("This return file was processed already."), title=_("ACH Return"))
		from usa_compliance.us_banking import returns

		returns.process(stored)
		stored.flags.from_process = True
		try:
			stored.save()
		finally:
			stored.flags.from_process = False
		return {
			"done": sum(1 for row in stored.entries if row.status == "Done"),
			"review": sum(1 for row in stored.entries if row.status == "Review"),
		}
