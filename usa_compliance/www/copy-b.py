import frappe
from frappe import _

from usa_compliance.us_information_returns.copy_b import record_of_token

no_cache = 1


def get_context(context):
	context.no_breadcrumbs = True
	context.title = _("Your Form 1099")
	record = record_of_token(frappe.form_dict.get("token") or "")
	context.valid = bool(record)
	context.doc = record
	return context
