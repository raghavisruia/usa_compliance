# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

RECORD = "US 1099 Form Record"
RESULT_OF = {"Accepted": "Accepted", "Rejected": "Rejected"}
# An A2A submission marks its forms Sent only with its Receipt ID (also when the user records it)
A2A_RESULT_OF = {**RESULT_OF, "Sent": "Sent"}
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
		status: DF.Literal["Draft", "Sent", "Accepted", "Partly accepted", "Rejected", "Result unknown"]
		tax_year: DF.Int
		template_note: DF.SmallText | None
	# end: auto-generated types

	def on_submit(self):
		"""Submit after the upload on the IRIS Taxpayer Portal: the forms are Sent. An A2A submission
		is ready to send: it is Sent only when IRIS gives its Receipt ID (send_by_a2a)."""
		if self.channel == "A2A":
			return
		self.db_set("status", "Sent")
		self.set_record_status("Sent")
		self.update_year()

	def before_cancel(self):
		"""A form that the IRS accepted is filed: it is corrected, never filed again. An A2A
		submission that IRIS may have (a Receipt ID or no known result) keeps its forms until the
		user records the result of the IRS."""
		if (
			self.channel == "A2A"
			and (self.receipt_id or self.status == "Result unknown")
			and self.status
			in (
				"Sent",
				"Result unknown",
			)
		):
			frappe.throw(
				_("IRIS may have this submission. Request its status and record the result first."),
				title=_(TITLE),
			)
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
			result_of = A2A_RESULT_OF if self.channel == "A2A" else RESULT_OF
			status = row.status if self.status == "Partly accepted" else result_of.get(self.status)
			if status:
				values["status"] = status
			frappe.db.set_value(RECORD, row.form_record, values)
		self.update_year()

	def own_rows(self) -> list:
		"""The rows whose form is still in this submission (a rejected form may be in a newer one; a
		withdrawn form is out of every submission)."""
		rows = []
		for row in self.records:
			record = frappe.db.get_value(RECORD, row.form_record, ["submission", "status"], as_dict=True)
			if record and record.submission == self.name and record.status != "Withdrawn":
				rows.append(row)
		return rows

	def update_year(self):
		from usa_compliance.us_information_returns.filing import update_year_status

		years = {frappe.db.get_value(RECORD, row.form_record, "filing_year") for row in self.records}
		for year in years - {None}:
			update_year_status(year)

	@frappe.whitelist(methods=["POST"])
	def send_by_a2a(self):
		"""INF-13: send the submitted submission through IRIS A2A, once. It needs a signed
		authorization of the company for the tax year and the IRIS schemas of the year (owner step
		X2). The IRS keeps a file it received, so the Receipt ID, or "Result unknown" after a call
		with no answer, is committed at once: a rollback of the request cannot lose it."""
		from usa_compliance import service_log
		from usa_compliance.us_information_returns import iris_a2a
		from usa_compliance.us_information_returns.doctype.iris_filing_authorization.iris_filing_authorization import (
			check_authorized,
		)

		frappe.only_for(("Tax Manager", "System Manager"))
		self.check_permission("submit")
		if self.docstatus != 1:
			frappe.throw(_("Submit the submission before you send it."), title=_("IRIS A2A"))
		if self.channel != "A2A":
			frappe.throw(
				_("The channel of this submission is {0}.").format(self.channel), title=_("IRIS A2A")
			)
		current = frappe.db.get_value(
			self.doctype, self.name, ["receipt_id", "status"], as_dict=True, for_update=True
		)
		if current.receipt_id or current.status == "Result unknown":
			frappe.throw(
				_(
					"This submission was sent (Receipt ID {0}). Request its status; do not send it again."
				).format(current.receipt_id or _("not known")),
				title=_("IRIS A2A"),
			)
		check_authorized(self.company, self.tax_year, "Own IRIS TCC")
		payload = iris_a2a.build_transmission(self.name)
		client = iris_a2a.A2AClient.from_settings()
		# A failure before the intake call (the size, the token) sends nothing
		client.check_size(payload)
		try:
			client.token()
		except frappe.ValidationError:
			# Nothing was sent; keep the log row of the token call, then stop
			frappe.db.rollback()
			service_log.write_run_again()
			frappe.db.commit()  # nosemgrep
			raise
		try:
			result = client.submit(payload, f"{self.name}.xml")
		except iris_a2a.NoAnswer:
			# No answer: the IRS may have the file. Keep the log rows and the state, then stop.
			frappe.db.rollback()
			service_log.write_run_again()
			frappe.db.set_value(self.doctype, self.name, "status", "Result unknown")
			frappe.db.commit()  # nosemgrep
			raise
		if result["status_code"] == 200 and not result["receipt_id"]:
			# IRIS has the file but the app found no Receipt ID in the answer (kept in the log)
			frappe.db.set_value(self.doctype, self.name, "status", "Result unknown")
			frappe.db.commit()  # nosemgrep
			frappe.msgprint(
				_(
					"IRIS took the file, but its answer has no Receipt ID. Request the status before you do anything else."
				),
				title=_("IRIS A2A"),
				indicator="orange",
			)
		elif result["receipt_id"]:
			# The Receipt ID first, in its own commit: nothing after it can lose it
			frappe.db.set_value(
				self.doctype, self.name, {"status": "Sent", "receipt_id": result["receipt_id"]}
			)
			frappe.db.commit()  # nosemgrep
			for row in self.own_rows():
				frappe.db.set_value(
					RECORD, row.form_record, {"status": "Sent", "receipt_id": result["receipt_id"]}
				)
			self.update_year()
			frappe.db.commit()  # nosemgrep
		else:
			frappe.throw(
				_(
					"IRIS refused the file (HTTP {0}). The answer is in the US Service Log: correct the cause, then send again."
				).format(result["status_code"]),
				title=_("IRIS A2A"),
			)
		return result

	@frappe.whitelist(methods=["POST"])
	def record_irs_result(self, status: str, receipt_id: str):
		"""INF-10 and INF-08: the result that IRIS shows for this upload (review P03-1 B3)."""
		frappe.only_for(("Tax Manager", "System Manager"))
		# The stored submission, not the copy that the client sent: only the result of each record
		# row (Accepted or Rejected, and its errors) comes from the client
		results = {row.name: (row.status, row.get("errors")) for row in self.records}
		self.reload()
		for row in self.records:
			if row.name in results:
				row.status, row.errors = results[row.name]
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
