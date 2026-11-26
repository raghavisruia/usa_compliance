# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from usa_compliance import tin
from usa_compliance.us_payee_tax.payee_tax import W9, b_notice_dates, w8_expires_on

TITLE = "Payee Tax Profile"


def b_notice_ended(row) -> bool:
	# SRC: SRC-IRS-22 p1281.pdf page 9 question 19 (data/b_notice_rules.json)
	return bool(row.resolved_on) and (row.kind != "Second" or bool(row.validation_received))


class PayeeTaxProfile(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from usa_compliance.us_payee_tax.doctype.us_b_notice.us_b_notice import USBNotice

		address_line1: DF.Data | None
		b_notices: DF.Table[USBNotice]
		backup_withholding: DF.Check
		backup_withholding_reason: DF.Literal["", "No TIN", "W-9 not signed", "IRS notice"]
		business_name: DF.Data | None
		ch3_exemption_code: DF.Literal[
			"",
			"01 Effectively connected income",
			"02 Exempt or reduced withholding under IRC",
			"03 Income is not from U.S. sources",
			"04 Exempt or reduced withholding under tax treaty",
		]
		ch4_exemption_code: DF.Literal[
			"", "16 Excluded nonfinancial payment", "21 Other payment not subject to chapter 4 withholding"
		]
		chapter3_status: DF.Data | None
		chapter4_status: DF.Data | None
		city: DF.Data | None
		country: DF.Link | None
		e_delivery_company: DF.Link | None
		e_delivery_consent: DF.Check
		e_delivery_consent_on: DF.Date | None
		e_delivery_disclosure: DF.Data | None
		exempt_payee_code: DF.Data | None
		expires_on: DF.Date | None
		fatca_code: DF.Data | None
		federal_tax_classification: DF.Literal[
			"",
			"Individual/sole proprietor",
			"C corporation",
			"S corporation",
			"Partnership",
			"Trust/estate",
			"LLC (C corporation)",
			"LLC (S corporation)",
			"LLC (partnership)",
			"Other",
		]
		foreign_tin: DF.Data | None
		form: DF.Literal["W-9", "W-8BEN", "W-8BEN-E"]
		form_file: DF.Attach | None
		has_foreign_owners: DF.Check
		income_code_1042s: DF.Literal[
			"",
			"10 Industrial royalties",
			"12 Other royalties (for example, copyright, software, broadcasting, endorsement payments)",
			"14 Real property income and natural resources royalties",
			"17 Compensation for independent personal services",
			"23 Other income",
		]
		irs_notice: DF.Check
		legal_name: DF.Data
		nonresident_state: DF.Data | None
		other_classification: DF.Data | None
		party: DF.DynamicLink
		party_type: DF.Literal["Supplier", "Employee", "Shareholder"]
		pincode: DF.Data | None
		signed_on: DF.Date | None
		state: DF.Data | None
		state_withholding_rule: DF.Link | None
		tin: DF.Password | None
		tin_masked: DF.Data | None
		tin_match_code: DF.Data | None
		tin_match_date: DF.Date | None
		tin_match_status: DF.Literal[
			"", "Not checked", "Matched", "Not matched", "Not issued", "Invalid request"
		]
		tin_type: DF.Literal["", "EIN", "SSN", "ITIN"]
		treaty_article: DF.Data | None
		treaty_rate: DF.Percent
		w8_alerted_on: DF.Date | None
		w8_country: DF.Link | None
	# end: auto-generated types

	def validate(self):
		self.check_party_is_kept()
		self.check_one_profile_for_each_party()
		self.set_tin()
		self.set_w8_expiry()
		self.set_b_notice_dates()
		self.check_b_notices()
		self.set_backup_withholding()

	def on_update(self):
		if self.party_type == "Supplier" and frappe.db.has_column("Supplier", "us_payee_tax_profile"):
			frappe.db.set_value(
				"Supplier", self.party, "us_payee_tax_profile", self.name, update_modified=False
			)

	def check_party_is_kept(self):
		"""A profile belongs to one party for good; its IRS notice and B-notices stay with it."""
		previous = self.get_doc_before_save()
		if previous and (previous.party_type, previous.party) != (self.party_type, self.party):
			frappe.throw(
				_("A Payee Tax Profile keeps its party. Make a new profile for the other party."),
				title=_(TITLE),
			)

	def check_one_profile_for_each_party(self):
		other = frappe.db.get_value(
			TITLE, {"party_type": self.party_type, "party": self.party, "name": ("!=", self.name)}
		)
		if other:
			frappe.throw(
				_("{0} already has the Payee Tax Profile {1}. Open that profile to change it.").format(
					self.party, other
				),
				title=_(TITLE),
			)

	def set_tin(self):
		"""A TIN only for a W-9. A new TIN is checked and kept masked for display."""
		if self.form != W9:
			self.tin = None
			self.tin_masked = None
			self.tin_type = None
			return
		value = self.tin
		if value and not set(value) <= {"*"}:
			# A TIN written with dashes shows its type (XX-XXXXXXX or XXX-XX-XXXX); plain digits keep
			# the type the user selected.
			written_type = tin.tin_type_of(value) if "-" in value else None
			self.tin_type = written_type or self.tin_type or tin.tin_type_of(value)
			self.tin = tin.validate_tin(value, self.tin_type)
			self.tin_masked = tin.mask_tin(self.tin, self.tin_type)
			self.reset_tin_match()
		elif not value:
			self.tin_masked = None
			self.reset_tin_match()

	def reset_tin_match(self):
		"""A new TIN was never matched: the result of the old TIN does not apply to it."""
		self.tin_match_status = "Not checked"
		self.tin_match_code = None
		self.tin_match_date = None

	def set_w8_expiry(self):
		"""A new signature date gives a new expiry, and the alert of PTP-06 can fire again."""
		expires_on = w8_expires_on(self.form, self.signed_on) if self.form != W9 and self.signed_on else None
		if str(expires_on or "") != str(self.expires_on or ""):
			self.w8_alerted_on = None
		self.expires_on = expires_on

	def set_b_notice_dates(self):
		for row in self.b_notices:
			row.response_due = b_notice_dates(row.received_on)["send_by"] if row.received_on else None

	def set_backup_withholding(self):
		"""The box follows the facts of the payee, never a hand edit (the box and its reason are
		read-only): the IRS notice (only a Tax Manager sets or clears it, permission level 1), then the
		W-9 rule of the payments (payee_tax.has_valid_w9). An open B-notice is a fact of one payer, so
		payer.open_b_notices decides it for each company (DEC-052)."""
		if self.irs_notice:
			# Whatever the form: only a Tax Manager ends an IRS notice.
			self.backup_withholding, self.backup_withholding_reason = 1, "IRS notice"
			return
		if self.form != W9:
			self.backup_withholding, self.backup_withholding_reason = 0, None
			return
		if not self.tin_masked:
			reason = "No TIN"
		elif not self.signed_on:
			reason = "W-9 not signed"
		else:
			reason = None
		self.backup_withholding, self.backup_withholding_reason = (1, reason) if reason else (0, None)

	def check_b_notices(self):
		"""Pub 1281: a first B-notice ends with a W-9 signed on or after the notice; after a second
		B-notice, only a TIN validation from the SSA or the IRS ends backup withholding. Only a Tax
		Manager ends or removes an open notice (its end fields are at permission level 1)."""
		previous = self.get_doc_before_save()
		if previous and not tin.can_see_full_tin():
			now_open = {row.name for row in self.b_notices}
			for row in previous.b_notices:
				if not b_notice_ended(row) and row.name not in now_open:
					frappe.throw(_("Only a Tax Manager can remove an open B-notice."), title=_(TITLE))
		for row in self.b_notices:
			if (
				row.kind == "First"
				and row.resolved_on
				and (not self.signed_on or getdate(self.signed_on) < getdate(row.received_on))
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

	_DOCTYPE_NAME = "Payee Tax Profile"
