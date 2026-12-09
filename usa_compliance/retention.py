"""OTH-03: record retention. A record of a document group cannot be deleted before its period ends.

The years of each group are rows of USA Compliance Settings (Record Retention), filled at install
from data/record_retention.json (SRC-IRS-94) and data/form_8300.json (SRC-IRS-23); the user may change
them. A property record has no rule: a cancelled asset is not a record (DEC-184). The IRS counts the years from the filing of the return (a return filed early counts as filed on
its due date): the app counts them from the end of the tax year of the record plus one year, which is
on or after the due date of that return. A Form 8300 record counts from its filing.
"""

import frappe
from frappe import _
from frappe.utils import add_years, getdate

from usa_compliance.scope import is_us_company
from usa_compliance.sources import load_data, source_name

# The documents of each group: {doctype: group}; a Journal Entry of a write off is a bad debt record
GROUPS = {
	"Sales Invoice": "Income tax records",
	"Purchase Invoice": "Income tax records",
	"Payment Entry": "Income tax records",
	"Journal Entry": "Income tax records",
	"Salary Slip": "Employment tax records",
	"Form 8300 Case": "Form 8300 records",
}


def default_rules() -> list:
	# ERPNext cancels only an asset that is not sold or scrapped, and a cancelled purchase deletes
	# the asset it made: no deletable asset is a property record, so that group is not a rule (DEC-184)
	rows = [
		{"document_group": r["group"], "years": r["years"], "source": source_name(r["source"])}
		for r in load_data("record_retention")["rows"]
		if r["group"] != "Property records"
	]
	rule = load_data("form_8300")["rows"][0]
	rows.append(
		{
			"document_group": "Form 8300 records",
			"years": rule["keep_years"],
			"source": source_name(rule["source"]),
		}
	)
	return rows


def set_default_rules():
	"""Install: the rules of the sources, when the settings have none."""
	settings = frappe.get_single("USA Compliance Settings")
	if settings.get("record_retention"):
		return
	for row in default_rules():
		settings.append("record_retention", row)
	settings.flags.ignore_permissions = True
	settings.save()


def years_of(group: str) -> int | None:
	for row in frappe.get_cached_doc("USA Compliance Settings").get("record_retention") or []:
		if row.document_group == group:
			return int(row.years)
	return None


def group_of(doc) -> str | None:
	group = GROUPS.get(doc.doctype)
	if doc.doctype == "Journal Entry" and doc.get("voucher_type") == "Write Off Entry":
		return "Bad debt and worthless securities"
	return group


def year_end(company: str, date):
	from erpnext.accounts.utils import get_fiscal_year

	year = get_fiscal_year(date, company=company, raise_on_missing=False)
	if year:
		return getdate(year[2])
	return getdate(f"{getdate(date).year}-12-31")


def keep_until(doc):
	"""The first day the record may be deleted, or None when no rule applies."""
	group = group_of(doc)
	years = years_of(group) if group else None
	if not years:
		return None
	if doc.doctype == "Form 8300 Case":
		# An open case is not a filed record: the app removes it when its receipts change
		return add_years(getdate(doc.filed_on), years) if doc.get("filed_on") else None
	start = doc.get("posting_date") or doc.get("start_date") or doc.get("creation")
	return add_years(year_end(doc.company, start), years + 1)


def check_delete(doc, method=None):
	"""Hook on_trash of each document: refuse the delete of a submitted or cancelled record of a US
	company before its period ends."""
	if doc.doctype not in GROUPS or (doc.docstatus == 0 and doc.doctype != "Form 8300 Case"):
		return
	if not is_us_company(doc.get("company")):
		return
	until = keep_until(doc)
	if until and getdate() < until:
		frappe.throw(
			_(
				"{0} {1} is a record of the group {2}: keep it until {3} (Record Retention of USA Compliance Settings)."
			).format(
				_(doc.doctype),
				doc.name,
				_(group_of(doc)),
				frappe.format(until, {"fieldtype": "Date"}) if until.year < 9999 else _("its period starts"),
			),
			title=_("Record retention"),
		)
