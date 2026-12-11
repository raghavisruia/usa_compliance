"""The rules of the payee tax fields of a Supplier or a Shareholder (validate hook).

They were the rules of the Payee Tax Profile doctype: the TIN only for a W-9, the W-8 expiry, the
B-notice dates and ends, and backup withholding that follows the facts of the payee.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from usa_compliance import tin
from usa_compliance.us_payee_tax.payee_fields import PREFIX
from usa_compliance.us_payee_tax.payee_tax import W9, b_notice_dates, w8_expires_on

TITLE = "Payee Tax"


def b_notice_ended(row) -> bool:
	# SRC: SRC-IRS-22 p1281.pdf page 9 question 19 (data/b_notice_rules.json)
	return bool(row.resolved_on) and (row.kind != "Second" or bool(row.validation_received))


def validate_payee(doc, method=None):
	"""Supplier and Shareholder validate. A party with no tax form has no payee data to check."""
	if not doc.get(PREFIX + "form"):
		clear_payee(doc)
		return
	PayeeRules(doc).apply()


def clear_payee(doc):
	"""A party whose form was cleared keeps no TIN and no backup withholding from it. The IRS
	notice and the B-notices stay: only a Tax Manager ends them."""
	for field in ("tin", "tin_masked", "tin_type", "expires_on"):
		doc.set(PREFIX + field, None)
	if not doc.get(PREFIX + "irs_notice"):
		doc.set(PREFIX + "backup_withholding", 0)
		doc.set(PREFIX + "backup_withholding_reason", None)


class PayeeRules:
	def __init__(self, doc):
		self.doc = doc

	def get(self, field):
		return self.doc.get(PREFIX + field)

	def set(self, field, value):
		self.doc.set(PREFIX + field, value)

	def apply(self):
		self.set_payee_id()
		self.set_tin()
		self.set_w8_expiry()
		self.set_b_notice_dates()
		self.check_b_notices()
		self.set_backup_withholding()

	def set_payee_id(self):
		"""A short ID for IRS files: the account of TIN Matching (20 characters at most)."""
		if not self.get("payee_id"):
			self.set("payee_id", frappe.generate_hash(length=10))
		if not self.get("tin_match_status"):
			self.set("tin_match_status", "Not checked")

	def set_tin(self):
		"""A TIN only for a W-9. A new TIN is checked and kept masked for display."""
		if self.get("form") != W9:
			for field in ("tin", "tin_masked", "tin_type"):
				self.set(field, None)
			return
		value = self.get("tin")
		if value and not set(value) <= {"*"}:
			# A TIN written with dashes shows its type (XX-XXXXXXX or XXX-XX-XXXX); plain digits keep
			# the type the user selected.
			written_type = tin.tin_type_of(value) if "-" in value else None
			self.set("tin_type", written_type or self.get("tin_type") or tin.tin_type_of(value))
			self.set("tin", tin.validate_tin(value, self.get("tin_type")))
			self.set("tin_masked", tin.mask_tin(self.get("tin"), self.get("tin_type")))
			self.reset_tin_match()
		elif not value:
			self.set("tin_masked", None)
			self.reset_tin_match()

	def reset_tin_match(self):
		"""A new TIN was never matched: the result of the old TIN does not apply to it."""
		self.set("tin_match_status", "Not checked")
		self.set("tin_match_code", None)
		self.set("tin_match_date", None)

	def set_w8_expiry(self):
		"""A new signature date gives a new expiry, and the alert of PTP-06 can fire again."""
		form, signed_on = self.get("form"), self.get("signed_on")
		expires_on = w8_expires_on(form, signed_on) if form != W9 and signed_on else None
		if str(expires_on or "") != str(self.get("expires_on") or ""):
			self.set("w8_alerted_on", None)
		self.set("expires_on", expires_on)

	def set_b_notice_dates(self):
		for row in self.get("b_notices"):
			row.response_due = b_notice_dates(row.received_on)["send_by"] if row.received_on else None

	def set_backup_withholding(self):
		"""The box follows the facts of the payee, never a hand edit (the box and its reason are
		read-only): the IRS notice (only a Tax Manager sets or clears it), then the W-9 rule of the
		payments (payee_tax.has_valid_w9). An open B-notice is a fact of one payer, so
		payee_tax.open_b_notices decides it for each company (DEC-052)."""
		if self.get("irs_notice"):
			# Whatever the form: only a Tax Manager ends an IRS notice.
			self.set_withholding(1, "IRS notice")
		elif self.get("form") != W9:
			self.set_withholding(0, None)
		elif not self.get("tin_masked"):
			self.set_withholding(1, "No TIN")
		elif not self.get("signed_on"):
			self.set_withholding(1, "W-9 not signed")
		else:
			self.set_withholding(0, None)

	def set_withholding(self, on: int, reason: str | None):
		self.set("backup_withholding", on)
		self.set("backup_withholding_reason", reason)

	def check_b_notices(self):
		"""Pub 1281: a first B-notice ends with a W-9 signed on or after the notice; after a second
		B-notice, only a TIN validation from the SSA or the IRS ends backup withholding. Only a Tax
		Manager ends or removes an open notice (its end fields are at a Tax Manager level)."""
		self.check_removed_notices()
		signed_on = self.get("signed_on")
		for row in self.get("b_notices"):
			if (
				row.kind == "First"
				and row.resolved_on
				and (not signed_on or getdate(signed_on) < getdate(row.received_on))
			):
				frappe.throw(
					_(
						"Row {0}: a first B-notice ends with a W-9 signed on or after the notice. Set Signed On to the date of the new W-9."
					).format(row.idx),
					title=_(TITLE),
				)
			if row.kind == "Second" and row.resolved_on and not row.validation_received:
				frappe.throw(
					_(
						"Row {0}: a second B-notice ends only with a TIN validation from the SSA or the IRS. Tick TIN Validation Received when you have it."
					).format(row.idx),
					title=_(TITLE),
				)

	def check_removed_notices(self):
		previous = self.doc.get_doc_before_save()
		if not previous or tin.can_see_full_tin():
			return
		now_open = {row.name for row in self.get("b_notices")}
		for row in previous.get(PREFIX + "b_notices"):
			if not b_notice_ended(row) and row.name not in now_open:
				frappe.throw(_("Only a Tax Manager can remove an open B-notice."), title=_(TITLE))
