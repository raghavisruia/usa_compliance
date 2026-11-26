# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class USAComplianceSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		enable_ach: DF.Check
		enable_checks: DF.Check
		enable_income_tax: DF.Check
		enable_payee_tax: DF.Check
		enable_payroll_import: DF.Check
		enable_sales_tax: DF.Check
		enable_state_local: DF.Check
		enable_tax_depreciation: DF.Check
	# end: auto-generated types

	_DOCTYPE_NAME = "USA Compliance Settings"
