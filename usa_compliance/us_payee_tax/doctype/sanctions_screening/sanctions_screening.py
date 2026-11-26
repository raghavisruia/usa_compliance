# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

TITLE = "Sanctions Screening"


class SanctionsScreening(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		cleared_by: DF.Link | None
		list_date: DF.Date | None
		matched_entry: DF.Code | None
		party: DF.DynamicLink
		party_type: DF.Literal["Supplier", "Customer", "Employee"]
		reason: DF.SmallText | None
		result: DF.Literal["No match", "Possible match"]
		score: DF.Float
		screened_name: DF.Data | None
		status: DF.Literal["Cleared", "On hold"]
	# end: auto-generated types

	_DOCTYPE_NAME = "Sanctions Screening"

	def validate(self):
		"""A hold ends only one way: a Tax Manager clears it with a reason (PTP-07). A row keeps its
		party and its matched entry."""
		previous = self.get_doc_before_save()
		if not previous:
			return
		for field in ("party_type", "party", "matched_entry", "result"):
			if self.get(field) != previous.get(field):
				frappe.throw(_("A screening keeps its party and its result."), title=_(TITLE))
		if previous.status != "On hold" or self.status == "On hold":
			return
		if "Tax Manager" not in frappe.get_roles() or not (self.reason or "").strip():
			frappe.throw(_("Only a Tax Manager can clear a possible match, with a reason."), title=_(TITLE))
		self.cleared_by = frappe.session.user

	def on_trash(self):
		if self.status == "On hold":
			frappe.throw(
				_("A possible match on hold cannot be deleted. A Tax Manager clears it with a reason."),
				title=_(TITLE),
			)
