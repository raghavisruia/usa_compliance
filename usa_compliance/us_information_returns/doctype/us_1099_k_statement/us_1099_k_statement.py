# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import flt


class US1099KStatement(Document):
	_DOCTYPE_NAME = "US 1099-K Statement"

	def validate(self):
		"""INF-16: the books amount is what the books received through this processor in the year;
		a difference stays Open until it is explained."""
		self.books_amount = books_amount(self.company, self.tax_year, self.mode_of_payment)
		self.difference = flt(flt(self.gross_amount) - flt(self.books_amount), 2)
		if abs(self.difference) < 0.005:
			self.status = "Matched"
		elif (self.explanation or "").strip():
			self.status = "Explained"
		else:
			self.status = "Open"


def books_amount(company: str, tax_year: int, mode_of_payment: str) -> float:
	"""Payment Entries received through the mode of payment, and POS payments of Sales Invoices
	with it, in the calendar year (company currency)."""
	dates = [f"{tax_year}-01-01", f"{tax_year}-12-31"]
	received = frappe.get_all(
		"Payment Entry",
		{
			"company": company,
			"docstatus": 1,
			"payment_type": "Receive",
			"mode_of_payment": mode_of_payment,
			"posting_date": ["between", dates],
		},
		[{"SUM": "base_received_amount", "as": "total"}],
	)
	si, pay = frappe.qb.DocType("Sales Invoice"), frappe.qb.DocType("Sales Invoice Payment")
	pos = (
		frappe.qb.from_(pay)
		.join(si)
		.on(si.name == pay.parent)
		.select(frappe.query_builder.functions.Sum(pay.base_amount).as_("total"))
		.where(
			(si.company == company)
			& (si.docstatus == 1)
			& (pay.mode_of_payment == mode_of_payment)
			& (si.posting_date[dates[0] : dates[1]])
		)
		.run(as_dict=True)
	)
	return flt((received[0].total if received else 0) or 0) + flt((pos[0].total if pos else 0) or 0)
