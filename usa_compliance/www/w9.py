import frappe
from frappe import _

from usa_compliance.us_locale import state_codes
from usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request import open_request
from usa_compliance.us_payee_tax.w9_portal import w9_form

no_cache = 1


def get_context(context):
	context.no_breadcrumbs = True
	context.title = _("Form W-9")
	token = frappe.form_dict.get("token") or ""
	request = open_request(token)
	context.token = token
	context.valid = bool(request)
	if not request:
		return context
	context.party = request.party
	context.company = request.company
	context.form = w9_form()
	context.state_codes = state_codes()
	from usa_compliance.us_information_returns.copy_b import disclosure_items

	context.disclosures = disclosure_items()
	return context
