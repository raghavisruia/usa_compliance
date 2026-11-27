# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""PAY-01, PAY-02: one payroll run of a provider imported as one Journal Entry."""

import frappe
from frappe import _
from frappe.model.document import Document

from usa_compliance.scope import applies
from usa_compliance.us_payroll_import import journal_import


class PayrollJournalImport(Document):
	def validate(self):
		if not applies(self.company, "payroll_import"):
			frappe.throw(
				_("Payroll import is for a US company with the Payroll journal import area turned on."),
				title=_("Payroll import"),
			)
		self.status = "Draft"
		# A draft saves with its problems (spec 4.4: save first, check later); submit stops on them
		try:
			result = journal_import.parse(self)
		except frappe.PermissionError:
			raise
		except frappe.ValidationError as e:
			frappe.clear_last_message()
			self.problems = str(e)
			self.set("lines", [])
			self.pay_date = self.run_label = self.run_key = None
			self.total_debit = self.total_credit = 0
			return
		self.problems = None
		self.pay_date, self.run_label, self.run_key = (
			result["pay_date"],
			result["run_label"],
			result["run_key"],
		)
		self.total_debit, self.total_credit = result["total_debit"], result["total_credit"]
		self.set("lines", result["lines"])
		self.check_run_key()

	def before_submit(self):
		if self.problems or not self.lines:
			frappe.throw(
				self.problems or _("The import has no lines. Save it again after you correct the file."),
				title=_("Payroll import"),
			)

	def check_run_key(self):
		"""PAY-02: a second import of one provider run is refused with a link to the first entry. A
		second run of the provider on the same pay date needs the Off-Cycle Run check."""
		other = frappe.db.get_value(
			journal_import.IMPORT,
			{"run_key": self.run_key, "name": ["!=", self.name or ""], "docstatus": ["<", 2]},
			["name", "journal_entry"],
			as_dict=True,
		)
		if not other and not self.off_cycle:
			other = frappe.db.get_value(
				journal_import.IMPORT,
				{
					"company": self.company,
					"pay_date": self.pay_date,
					"name": ["!=", self.name or ""],
					"docstatus": ["<", 2],
				},
				["name", "journal_entry"],
				as_dict=True,
			)
			if other:
				frappe.throw(
					_(
						"A payroll run of {0} is already imported: {1}. If this file is another run of that day, check Off-Cycle Run."
					).format(frappe.format(self.pay_date, "Date"), self.link(other)),
					title=_("Payroll run already imported"),
				)
		if other:
			frappe.throw(
				_("This payroll run is already imported: {0}.").format(self.link(other)),
				title=_("Payroll run already imported"),
			)

	def link(self, other) -> str:
		if other.journal_entry:
			return frappe.get_desk_link("Journal Entry", other.journal_entry)
		return frappe.get_desk_link(journal_import.IMPORT, other.name)

	def on_submit(self):
		entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": self.company,
				"posting_date": self.pay_date,
				"cheque_no": (self.run_label or self.name)[:140],
				"cheque_date": self.pay_date,
				"user_remark": _("Payroll {0} of {1}, imported from {2}").format(
					self.provider, self.pay_date, self.name
				),
				"accounts": journal_import.journal_rows(self.lines, self.company),
			}
		)
		entry.insert()
		entry.submit()
		self.db_set({"journal_entry": entry.name, "status": "Imported"})

	def on_cancel(self):
		if self.journal_entry and frappe.db.get_value("Journal Entry", self.journal_entry, "docstatus") == 1:
			frappe.get_doc("Journal Entry", self.journal_entry).cancel()
		# The run can be imported again: a cancelled import keeps no run key
		self.db_set({"run_key": None, "status": "Cancelled"})
