# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class US1099FormRecord(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		address: DF.SmallText | None
		boxes: DF.Code | None
		company: DF.Link | None
		copy_b_token_hash: DF.Data | None
		correction_kind: DF.Literal["", "Amount", "TIN or name", "Zero"]
		federal_withheld: DF.Currency
		filing_year: DF.Link
		form: DF.Literal["1099-NEC", "1099-MISC", "1099-INT"]
		furnished_by: DF.Literal["", "Mail", "Email"]
		furnished_on: DF.Date | None
		legal_name: DF.Data | None
		original: DF.Link | None
		party: DF.DynamicLink | None
		party_type: DF.Link | None
		payee_profile: DF.Link | None
		payer_tin: DF.Data | None
		receipt_id: DF.Data | None
		record_id: DF.Data | None
		second_tin_notice: DF.Check
		state_rows: DF.Code | None
		status: DF.Literal["Ready", "Sent", "Accepted", "Rejected", "Corrected", "Withdrawn"]
		submission: DF.Link | None
		tax_year: DF.Int
		tin: DF.Password | None
		tin_masked: DF.Data | None
		tin_type: DF.Data | None
		version: DF.Int
	# end: auto-generated types

	_DOCTYPE_NAME = "US 1099 Form Record"
