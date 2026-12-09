# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class USAComplianceSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		bank_change_flag_days: DF.Int
		enable_ach: DF.Check
		enable_checks: DF.Check
		enable_income_tax: DF.Check
		enable_payee_tax: DF.Check
		enable_payroll_import: DF.Check
		enable_sales_tax: DF.Check
		enable_state_local: DF.Check
		enable_tax_depreciation: DF.Check
		first_payment_flag_amount: DF.Currency
	# end: auto-generated types

	def validate(self):
		"""MNT-12: the canary endpoint is an https URL."""
		import frappe
		from frappe import _

		if self.get("canary_endpoint") and not self.canary_endpoint.startswith("https://"):
			frappe.throw(_("The Canary Endpoint must be an https:// URL."), title=_("Canary"))

	def on_update(self):
		"""WS-04: the links of an area that is off leave the US sidebar and the app's own sidebar and
		workspace on save, and come back on."""
		from usa_compliance.workspace import sync_app_shell, sync_sidebar

		sync_sidebar(self)
		sync_app_shell(self)
		if self.enable_tax_depreciation and self.has_value_changed("enable_tax_depreciation"):
			from usa_compliance.us_tax_depreciation.assets import make_tax_book_for_site

			# The value of this save, not the cached settings
			make_tax_book_for_site(True)
