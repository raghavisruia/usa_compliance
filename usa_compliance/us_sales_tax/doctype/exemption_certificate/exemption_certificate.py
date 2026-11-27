# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, nowdate

from usa_compliance.sources import load_data
from usa_compliance.us_sales_tax import exemption


def form_reasons() -> dict:
	"""{form: reasons it allows} of the stored certificate forms (SRC-SST-03, SRC-SST-04)."""
	return {
		row["form"]: row["reasons"] for row in load_data("exemption_certificate_forms")["tables"]["forms"]
	}


class ExemptionCertificate(Document):
	def validate(self):
		# Only the server sets the invoice that used a single-use certificate and the renewal date
		stored = (
			None
			if self.is_new()
			else frappe.db.get_value(
				self.doctype, self.name, ["sales_invoice", "renewal_requested_on", "expires_on"], as_dict=True
			)
		)
		self.sales_invoice = stored.sales_invoice if stored else None
		# A new expiry date (a renewed certificate) gets its own renewal request later
		same_expiry = stored and str(stored.expires_on or "") == str(self.expires_on or "")
		self.renewal_requested_on = stored.renewal_requested_on if same_expiry else None
		if self.expires_on and getdate(self.expires_on) < getdate(self.issued_on):
			frappe.throw(
				_("A certificate expires after the day it was issued."), title=_("Exemption Certificate")
			)
		allowed = form_reasons().get(self.form)
		if allowed is not None and self.reason and self.reason not in allowed:
			frappe.throw(
				_("A certificate on the form {0} cannot have the reason {1}.").format(
					self.form, _(self.reason)
				),
				title=_("Exemption Certificate"),
			)
		states = [row.state for row in self.states]
		if len(states) != len(set(states)):
			frappe.throw(_("A state is in the certificate twice."), title=_("Exemption Certificate"))
		self.status = exemption.status_of(self.expires_on, nowdate()) if self.received else "Not received"

	def on_update(self):
		# The provider gets the exemption (ST-09)
		from usa_compliance.us_sales_tax import provider

		provider.notify_exemption(self)
