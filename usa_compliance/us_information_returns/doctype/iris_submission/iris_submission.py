# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

RECORD = "US 1099 Form Record"
RESULT_OF = {"Accepted": "Accepted", "Rejected": "Rejected"}
TITLE = "IRIS Submission"


class IRISSubmission(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from usa_compliance.us_information_returns.doctype.iris_submission_record.iris_submission_record import (
			IRISSubmissionRecord,
		)

		acknowledgement: DF.Code | None
		amended_from: DF.Link | None
		channel: DF.Literal["CSV", "A2A"]
		company: DF.Link
		file: DF.Attach | None
		form: DF.Literal["1099-NEC", "1099-MISC", "1099-INT"]
		kind: DF.Literal["Original", "Correction"]
		receipt_id: DF.Data | None
		records: DF.Table[IRISSubmissionRecord]
		status: DF.Literal["Draft", "Sent", "Accepted", "Partly accepted", "Rejected"]
		tax_year: DF.Int
		template_note: DF.SmallText | None
	# end: auto-generated types

	def on_submit(self):
		"""Submit after the upload on the IRIS Taxpayer Portal: the forms are Sent."""
		self.db_set("status", "Sent")
		self.set_record_status("Sent")
		self.update_year()

	def before_cancel(self):
		"""A form that the IRS accepted is filed: it is corrected, never filed again."""
		filed = [
			row.form_record
			for row in self.records
			if frappe.db.get_value(RECORD, row.form_record, "status") in ("Accepted", "Corrected")
		]
		if filed:
			frappe.throw(
				_(
					"The IRS accepted {0} forms of this submission. Correct a form instead; to file the rejected forms again, export them (they are taken again)."
				).format(len(filed)),
				title=_(TITLE),
			)

	def on_cancel(self):
		"""The forms are free for a new export (review P03-1 M4)."""
		self.db_set("status", "Draft")
		for row in self.own_rows():
			frappe.db.set_value(RECORD, row.form_record, {"status": "Ready", "submission": None})
		self.update_year()

	def on_trash(self):
		"""A deleted draft frees its forms for a new export."""
		for row in self.records:
			if frappe.db.get_value(RECORD, row.form_record, "submission") == self.name:
				frappe.db.set_value(RECORD, row.form_record, "submission", None)

	def on_update_after_submit(self):
		"""The receipt ID goes to each form as soon as it is entered. The result of the IRS sets the
		status of each form: Accepted, Rejected, or per row for Partly accepted."""
		if self.status in ("Accepted", "Partly accepted", "Rejected") and not self.receipt_id:
			frappe.throw(_("Enter the receipt ID that IRIS shows for this submission first."), title=_(TITLE))
		if self.status == "Partly accepted" and any(not row.status for row in self.records):
			frappe.throw(
				_("Set Accepted or Rejected on each record row, as the IRIS acknowledgement shows."),
				title=_(TITLE),
			)
		for row in self.own_rows():
			values = {"receipt_id": self.receipt_id}
			status = row.status if self.status == "Partly accepted" else RESULT_OF.get(self.status)
			if status:
				values["status"] = status
			frappe.db.set_value(RECORD, row.form_record, values)
		self.update_year()

	def own_rows(self) -> list:
		"""The rows whose form is still in this submission (a rejected form may be in a newer one)."""
		return [
			row
			for row in self.records
			if frappe.db.get_value(RECORD, row.form_record, "submission") == self.name
		]

	def update_year(self):
		from usa_compliance.us_information_returns.filing import update_year_status

		years = {frappe.db.get_value(RECORD, row.form_record, "filing_year") for row in self.records}
		for year in years - {None}:
			update_year_status(year)

	@frappe.whitelist(methods=["POST"])
	def record_irs_result(self, status: str, receipt_id: str):
		"""INF-10 and INF-08: the result that IRIS shows for this upload (review P03-1 B3)."""
		frappe.only_for(("Tax Manager", "System Manager"))
		if self.docstatus != 1:
			frappe.throw(_("Submit the submission after the upload first."), title=_(TITLE))
		if status not in ("Sent", "Accepted", "Partly accepted", "Rejected"):
			frappe.throw(_("Select the result: Accepted, Partly accepted or Rejected."), title=_(TITLE))
		self.status = status
		self.receipt_id = (receipt_id or "").strip()
		self.save()

	def set_record_status(self, status):
		for row in self.records:
			frappe.db.set_value(RECORD, row.form_record, "status", status)

	_DOCTYPE_NAME = "IRIS Submission"
