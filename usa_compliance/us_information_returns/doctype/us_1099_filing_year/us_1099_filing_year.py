# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class US1099FilingYear(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link
		locked_by: DF.Link | None
		locked_on: DF.Datetime | None
		payer_tin: DF.Data | None
		status: DF.Literal["Preparing", "Locked", "Filed"]
		tax_year: DF.Int
	# end: auto-generated types

	_DOCTYPE_NAME = "US 1099 Filing Year"
