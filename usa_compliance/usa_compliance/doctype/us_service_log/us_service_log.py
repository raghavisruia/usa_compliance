# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class USServiceLog(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		duration: DF.Float
		request: DF.Code | None
		response: DF.Code | None
		service: DF.Data | None
		started_at: DF.Datetime | None
		status: DF.Literal["Success", "Failed"]
		url: DF.Data | None
		user: DF.Link | None
	# end: auto-generated types

	_DOCTYPE_NAME = "US Service Log"
