# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""INF-13: a company signs this before its returns go to IRIS by A2A."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

TEXT = (
	"{company} authorizes {transmitter} to transmit its information returns of tax year {tax_year} to the "
	"Internal Revenue Service through IRIS A2A, to request their status and acknowledgements, and to send "
	"their corrections. {company} stays responsible for the content of its returns. {signer}, {title}."
)


class IRISFilingAuthorization(Document):
	def validate(self):
		self.authorization_text = _(TEXT).format(
			company=self.company,
			transmitter=_("Frappe (its IRIS transmission service)")
			if self.transmitter == "Frappe IRIS service"
			else _(
				"the company itself, under the IRIS TCC {0} of the USA Compliance Settings of this site"
			).format(frappe.db.get_single_value("USA Compliance Settings", "iris_tcc") or _("(not set)")),
			tax_year=self.tax_year,
			signer=self.signer_name,
			title=self.signer_title,
		)

	def before_submit(self):
		if not self.signed:
			frappe.throw(_("Check I Sign This Authorization to sign it."), title=_("IRIS A2A"))
		self.signed_by, self.signed_on = frappe.session.user, now_datetime()


def check_authorized(company: str, tax_year: int, transmitter: str):
	"""A2A needs a signed authorization of the company for the tax year and for the transmitter that
	sends (the company's own TCC, or the Frappe IRIS service)."""
	if not frappe.db.exists(
		"IRIS Filing Authorization",
		{"company": company, "tax_year": int(tax_year), "transmitter": transmitter, "docstatus": 1},
	):
		frappe.throw(
			_(
				"Sign an IRIS Filing Authorization of {0} for tax year {1} and the transmitter {2} first."
			).format(company, tax_year, _(transmitter)),
			title=_("IRIS A2A"),
		)
