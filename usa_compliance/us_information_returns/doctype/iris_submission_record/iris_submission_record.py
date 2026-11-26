# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class IRISSubmissionRecord(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		errors: DF.SmallText | None
		form_record: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		record_id: DF.Data | None
		status: DF.Literal["", "Accepted", "Rejected"]
	# end: auto-generated types

	_DOCTYPE_NAME = "IRIS Submission Record"
