"""Asset hooks of the tax depreciation (FA-03, FA-04, FA-09) and the federal tax book (FA-01)."""

import frappe
from frappe import _
from frappe.utils import flt

from usa_compliance.scope import applies
from usa_compliance.sources import load_data

FEDERAL_TAX_BOOK = "US Federal Tax"


def make_tax_book():
	"""FA-01: the federal tax book (a Finance Book that never posts to the General Ledger)."""
	if frappe.db.exists("Finance Book", FEDERAL_TAX_BOOK):
		# Is Tax Book is a core field; an ERPNext without it has no tax book to check.
		has_field = frappe.get_meta("Finance Book").has_field("is_tax_book")
		if has_field and not frappe.db.get_value("Finance Book", FEDERAL_TAX_BOOK, "is_tax_book"):
			# Review 2 m6: a book of this name that posts is not changed; the log tells the user
			frappe.log_error(
				title=f"Finance Book {FEDERAL_TAX_BOOK} is not a tax book",
				message="The tax depreciation reports use the federal tax book by this name. Set Is Tax Book on it, or rename it.",
			)
		return
	if not frappe.db.exists("Finance Book", FEDERAL_TAX_BOOK):
		frappe.get_doc(
			{"doctype": "Finance Book", "finance_book_name": FEDERAL_TAX_BOOK, "is_tax_book": 1}
		).insert(ignore_permissions=True)


def make_tax_book_for_site(area_on: bool):
	"""The federal tax book when the area is on and the site has a US company."""
	from usa_compliance.scope import US_COUNTRY

	if area_on and frappe.db.exists("Company", {"country": US_COUNTRY}):
		make_tax_book()


def company_tax_book(doc, method=None):
	"""Company on_update: a new US company (for example from the setup wizard) gets the federal tax
	book when the area is on."""
	from usa_compliance.scope import US_COUNTRY, area_enabled

	# The saved country of the document (the cached value is cleared after on_update)
	if (
		doc.country == US_COUNTRY
		and area_enabled("tax_depreciation")
		and not frappe.db.exists("Finance Book", FEDERAL_TAX_BOOK)
	):
		make_tax_book()


def de_minimis_default() -> float:
	"""The de minimis safe harbor limit of a taxpayer without an applicable financial statement."""
	return flt(load_data("de_minimis")["tables"]["limits"][0]["limit"])


def validate_asset(doc, method=None):
	if not doc.company or not applies(doc.company, "tax_depreciation"):
		return
	if doc.get("us_business_use") is not None and not 0 <= flt(doc.us_business_use) <= 100:
		frappe.throw(_("Business Use must be from 0 to 100 percent."), title=_("Tax Depreciation"))
	from usa_compliance.us_tax_depreciation.macrs import ADS, REAL_PROPERTY

	if (
		doc.get("us_macrs_class")
		and doc.get("us_depreciation_system") == ADS
		and doc.us_macrs_class not in REAL_PROPERTY
		and flt(doc.get("us_ads_recovery_period")) <= 0
	):
		frappe.throw(_("Enter the ADS Recovery Period of the asset."), title=_("Tax Depreciation"))
	if flt(doc.get("us_section_179")) < 0:
		frappe.throw(_("Section 179 Amount cannot be less than zero."), title=_("Tax Depreciation"))
	limit = flt(frappe.get_cached_value("Company", doc.company, "us_de_minimis_limit"))
	if limit and below_de_minimis(doc, limit) and not doc.get("us_capitalize_below_de_minimis"):
		frappe.msgprint(
			_(
				"The cost of {0} is at or below the de minimis limit of the company ({1}): expense it, or check Capitalize Below the De Minimis Limit."
			).format(
				frappe.bold(doc.asset_name or doc.name), frappe.format(limit, {"fieldtype": "Currency"})
			),
			title=_("De Minimis Safe Harbor"),
			indicator="orange",
		)


def before_submit_asset(doc, method=None):
	"""FA-09: a purchase at or below the de minimis limit makes no asset unless the user keeps it."""
	if not doc.company or not applies(doc.company, "tax_depreciation"):
		return
	limit = flt(frappe.get_cached_value("Company", doc.company, "us_de_minimis_limit"))
	if limit and below_de_minimis(doc, limit) and not doc.get("us_capitalize_below_de_minimis"):
		frappe.throw(
			_(
				"The cost of each item is at or below the de minimis limit of the company: expense it, or check Capitalize Below the De Minimis Limit."
			),
			title=_("De Minimis Safe Harbor"),
		)


def below_de_minimis(doc, limit: float) -> bool:
	quantity = flt(doc.get("asset_quantity")) or 1
	return flt(doc.get("net_purchase_amount")) / quantity <= limit
