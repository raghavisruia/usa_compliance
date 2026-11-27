# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""PP-01, PP-03: one Positive Pay check issue file. On submit the file is made in the layout of the
template and stored as a Bank File of core (SHA-256; only a Bank File Manager downloads it)."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

from usa_compliance.us_banking import positive_pay

TITLE = "Positive Pay"


class PositivePayFile(Document):
	def validate(self):
		if self.is_new() and not self.flags.from_make_positive_pay_file:
			frappe.throw(
				_("A Positive Pay file is made only with Create next file, from the checks it reports."),
				title=_(TITLE),
			)
		bank = positive_pay.check_bank_account(self.bank_account)
		self.company = bank.company
		self.template = self.template or bank.us_positive_pay_template
		if not self.template:
			frappe.throw(
				_("Set the Positive Pay Template of bank account {0} first.").format(self.bank_account),
				title=_(TITLE),
			)
		if not frappe.db.exists("Positive Pay Template", self.template):
			frappe.throw(_("Positive Pay Template {0} does not exist.").format(self.template), title=_(TITLE))
		# The link check of Frappe is off for this document (a void record names a cancelled check):
		# the bank account and template are checked above, the records here and on submit
		self.check_records()
		self.issue_count = sum(1 for r in self.records if r.kind == "Issue")
		self.void_count = sum(1 for r in self.records if r.kind == "Void")
		self.total_amount = sum(flt(r.amount) for r in self.records if r.kind == "Issue")

	def check_records(self):
		"""Each record comes from its check: the values are read again, never taken from input, and
		a check is in the file once."""
		cheques = {
			c.name: c
			for c in frappe.get_all(
				"Cheque",
				{"name": ("in", [r.cheque for r in self.records] or [""])},
				[
					"name",
					"bank_account",
					"status",
					"cheque_no",
					"cheque_date",
					"amount",
					"party_name",
					"modified",
				],
			)
		}
		seen = set()
		for row in self.records:
			cheque = cheques.get(row.cheque)
			if not cheque or cheque.bank_account != self.bank_account:
				frappe.throw(
					_("Row #{0}: check {1} is not a check of bank account {2}.").format(
						row.idx, row.cheque_no or row.cheque, self.bank_account
					),
					title=_(TITLE),
				)
			if row.cheque in seen:
				frappe.throw(
					_("Row #{0}: check {1} is in the file twice.").format(row.idx, cheque.cheque_no),
					title=_(TITLE),
				)
			seen.add(row.cheque)
			expected = (
				"Issue" if cheque.status == "Issued" else "Void" if cheque.status == "Cancelled" else None
			)
			if row.kind != expected:
				frappe.throw(
					_("Row #{0}: check {1} is {2}, so it is no {3} record.").format(
						row.idx, cheque.cheque_no, _(cheque.status), _(row.kind)
					),
					title=_(TITLE),
				)
			row.update(
				{
					"cheque_no": cheque.cheque_no,
					"cheque_date": cheque.cheque_date,
					"amount": cheque.amount,
					"payee": cheque.party_name,
					"void_date": getdate(cheque.modified) if row.kind == "Void" else None,
				}
			)

	def before_submit(self):
		"""Each record is still due: another file may have sent it since this one was made."""
		positive_pay.lock_bank_account(self.bank_account)
		due = {(r["cheque"], r["kind"]) for r in positive_pay.next_records(self.bank_account)}
		for row in self.records:
			if (row.cheque, row.kind) not in due:
				frappe.throw(
					_("Row #{0}: the {1} of check {2} is in another Positive Pay file, or not due.").format(
						row.idx, _(row.kind), row.cheque_no
					),
					title=_(TITLE),
				)

	def before_cancel(self):
		"""A file that may be at the bank stays: its issues are on record there, so a later void
		of one of its checks must still go out in a next file."""
		# Locked, so a download waits for the cancel, or the cancel for the download
		status = (
			frappe.db.get_value("Bank File", self.bank_file, "status", for_update=True)
			if self.bank_file
			else None
		)
		if status in positive_pay.SENT_STATES:
			frappe.throw(
				_(
					"Bank File {0} of this Positive Pay file is {1}, so the bank may have it. It cannot be cancelled: a later void of its checks goes in the next file."
				).format(self.bank_file, _(status)),
				title=_(TITLE),
			)

	def on_cancel(self):
		"""A file never downloaded goes with the cancel; its records are due again."""
		if self.bank_file and frappe.db.get_value("Bank File", self.bank_file, "status") == "Created":
			frappe.delete_doc("Bank File", self.bank_file, ignore_permissions=True, force=True)
			self.db_set("bank_file", None)

	def on_submit(self):
		from erpnext.accounts.doctype.bank_file.bank_file import store_bank_file

		bank = frappe.get_doc("Bank Account", self.bank_account)
		template = frappe.get_doc("Positive Pay Template", self.template)
		content = positive_pay.render(template, bank, self.records)
		extension = "txt" if template.layout == "Fixed width" else "csv"
		bank_file = store_bank_file(
			company=self.company,
			bank_account=self.bank_account,
			file_format=positive_pay.FORMAT,
			filename=f"{self.name}.{extension}",
			content=content,
			reference_doctype=self.doctype,
			reference_name=self.name,
			# The bank fields that the file reads (positive_pay.record_values)
			company_bank_fields=list(positive_pay.BANK_FIELDS),
		)
		self.db_set("bank_file", bank_file.name)
		self.db_set("sha256", bank_file.sha256)
