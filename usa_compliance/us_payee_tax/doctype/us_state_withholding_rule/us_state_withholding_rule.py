# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class USStateWithholdingRule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		rate_percent: DF.Percent
		rule_name: DF.Data
		source: DF.Data | None
		state: DF.Data
		tax_withholding_category: DF.Link | None
		threshold: DF.Currency
	# end: auto-generated types

	_DOCTYPE_NAME = "US State Withholding Rule"
