# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""ACH-07: a customer's authorization to debit a bank account. A debit entry in a NACHA file needs an
active authorization of its customer and bank account (nacha.authorization_for)."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

TITLE = "ACH Authorization"
# WEB Payment Type Code (SRC-BNK-01 details: WEB and TEL entry detail record field 9)
PAYMENT_TYPE_CODES = {"Single": "S", "Recurring": "R"}


class ACHAuthorization(Document):
	def validate(self):
		party_type, party, is_company_account = frappe.db.get_value(
			"Bank Account", self.bank_account, ["party_type", "party", "is_company_account"]
		)
		if is_company_account or party_type != "Customer" or party != self.customer:
			frappe.throw(
				_("Bank account {0} is not a bank account of customer {1}.").format(
					self.bank_account, self.customer
				),
				title=_(TITLE),
			)
		if self.revoked_on and getdate(self.revoked_on) < getdate(self.authorized_on):
			frappe.throw(_("Revoked On cannot be before Authorized On."), title=_(TITLE))
		if self.entry_class != "WEB":
			self.payment_type = None
		elif not self.payment_type:
			frappe.throw(
				_("A WEB authorization needs its Payment Type: Single or Recurring."), title=_(TITLE)
			)
		self.status = "Revoked" if self.revoked_on else "Active"

	@property
	def payment_type_code(self) -> str:
		return PAYMENT_TYPE_CODES.get(self.payment_type or "", "") if self.entry_class == "WEB" else ""


def active_authorization(
	party_type: str, party: str, bank_account: str, on_date
) -> "ACHAuthorization | None":
	"""The authorization in force on the date: authorized on or before it, not revoked by then."""
	if party_type != "Customer":
		return None
	on_date = getdate(on_date)
	for row in frappe.get_all(
		"ACH Authorization",
		{"customer": party, "bank_account": bank_account, "authorized_on": ("<=", on_date)},
		["name", "revoked_on"],
		order_by="authorized_on desc",
	):
		if not row.revoked_on or getdate(row.revoked_on) > on_date:
			return frappe.get_doc("ACH Authorization", row.name)
	return None
