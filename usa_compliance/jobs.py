"""The job pages of the app (DEC-221, the UX rethink): one page for each job a user comes to do,
with the screens of that job as tabs in the order of the work.

A tab is a screen of the app's link list (workspace.APP_GROUPS and CORE_GROUP_LINKS), so a tab shows
only when its area is on, its target exists and its condition holds, as a sidebar link does. A tab
either embeds the Vue page of the screen (the page component is given by the job page) or opens a
report or list, with a count of what is open and one line that says what the screen is for.
"""

import frappe
from frappe import _

from usa_compliance.scope import applies, is_us_company
from usa_compliance.workspace import app_link_targets, shows


def tab(key, link_label, purpose, count=None):
	return frappe._dict(key=key, link_label=link_label, purpose=purpose, count=count)


def count_of(doctype, filters):
	if not frappe.has_permission(doctype, "read"):
		return None
	return frappe.db.count(doctype, filters)


# Counts: a function (company) -> int or None (None when the user cannot read the source)
def payees_to_fix(company):
	if not frappe.has_permission("Payee Tax Profile", "read"):
		return None
	return len(
		frappe.get_all(
			"Payee Tax Profile",
			or_filters={
				"tin_match_status": ("in", ["Not matched", "Invalid request"]),
				"backup_withholding": 1,
			},
			pluck="name",
		)
	)


def filings_open(company):
	return count_of(
		"IRIS Submission",
		{"company": company, "status": ("in", ["Draft", "Partly accepted", "Rejected", "Result unknown"])},
	)


def k_statements_open(company):
	return count_of("US 1099-K Statement", {"company": company, "status": "Open"})


def screenings_on_hold(company):
	return count_of("Sanctions Screening", {"status": "On hold"})


def returns_open(company):
	return count_of("Sales Tax Return", {"company": company, "status": "Open", "docstatus": ("<", 2)})


def certificates_to_chase(company):
	return count_of("Exemption Certificate", {"company": company, "status": ("in", ["Expiring", "Expired"])})


def purchases_to_review(company):
	return count_of(
		"Purchase Invoice", {"company": company, "docstatus": 1, "us_use_tax_state": "Not reviewed"}
	)


def ach_returns_to_review(company):
	return count_of("ACH Return", {"company": company, "status": "Review"})


def lockbox_to_review(company):
	return count_of("Lockbox Import", {"company": company, "status": "Review"})


JOBS = {
	"1099-year-end": {
		"title": "1099 Year-End",
		"area": "payee_tax",
		"purpose": "Get a tax form from each payee, check the 1099 amounts, file with the IRS and send the forms to payees.",
		"tabs": [
			tab(
				"payees",
				"Payee Tax Profiles",
				"Payees with no form, a TIN that did not match, or under backup withholding.",
				payees_to_fix,
			),
			tab(
				"amounts",
				"1099 Workbench",
				"The 1099 amount of each payee for the tax year, by box, and the filing.",
			),
			tab("filings", "IRS Filings", "The filings sent to the IRS and their result.", filings_open),
			tab(
				"forms",
				"Copy B, 1096 and 945",
				"The forms to send to payees, and the backup withholding of Form 945.",
			),
			tab(
				"k",
				"1099-K Reconciliation",
				"1099-K forms you received, matched to your books.",
				k_statements_open,
			),
			tab(
				"sanctions",
				"Sanctions Screening",
				"Payees checked against the OFAC sanctions list.",
				screenings_on_hold,
			),
		],
	},
	"sales-tax-by-state": {
		"title": "Sales Tax by State",
		"area": "sales_tax",
		"purpose": "What you collected and owe in each state, the returns to file, and where you have nexus.",
		"tabs": [
			tab("liability", "Sales Tax Liability", "Tax collected and owed by state for a period."),
			tab(
				"returns",
				"Sales Tax Returns",
				"The returns of each state, from open to filed and paid.",
				returns_open,
			),
			tab(
				"registrations",
				"Tax Registrations",
				"Where the company is registered, with each state's filing calendar.",
			),
			tab("nexus", "Nexus Tracker", "Sales by state against each state's economic nexus threshold."),
			tab(
				"certificates",
				"Exemption Certificates",
				"Certificates of exempt customers; expiring and expired ones first.",
				certificates_to_chase,
			),
			tab(
				"use_tax",
				"Use Tax Review",
				"Purchases with no sales tax, to self-assess or mark not taxable.",
				purchases_to_review,
			),
			tab("taxjar", "TaxJar", "Rates and filing through TaxJar."),
		],
	},
	"tax-return-prep": {
		"title": "Tax Return Prep",
		"area": "income_tax",
		"purpose": "The numbers your preparer needs for the federal income tax return of the company.",
		"tabs": [
			tab(
				"lines",
				"Tax Lines",
				"The trial balance by the lines of the company's return, and accounts with no line.",
			),
			tab(
				"book_tax",
				"Book-Tax Differences",
				"Schedules M-1 and M-2: where book income and taxable income differ.",
			),
			tab("depreciation", "Tax Depreciation", "MACRS depreciation of each asset in the tax book."),
			tab("4562", "Form 4562", "Depreciation and amortization, line by line."),
			tab("4797", "Form 4797", "Sales of business property."),
			tab("method", "Method Change", "What a change of accounting method would adjust."),
		],
	},
	"state-and-local": {
		"title": "State and Local",
		"area": "state_local",
		"purpose": "Yearly state and local reports: unclaimed property, business property and gross receipts.",
		"tabs": [
			tab(
				"unclaimed",
				"Unclaimed Property",
				"Uncashed checks and unused credits, by the state of the owner.",
			),
			tab(
				"property",
				"Property Tax List",
				"Business personal property by location, for the property tax return.",
			),
			tab("receipts", "Gross Receipts Taxes", "Gross receipts by state, for the states that tax them."),
			tab("8300", "Form 8300 (Cash)", "Cash over $10,000 from one payer, to report within 15 days."),
			tab("5472", "Related Parties (5472)", "Transactions with foreign related parties."),
		],
	},
	"bank-exceptions": {
		"title": "Bank Exceptions",
		"area": None,
		"purpose": "What the bank sent back or flagged: returned ACH payments, Positive Pay issues and lockbox lines to match.",
		"tabs": [
			tab(
				"ach_returns",
				"ACH Returns",
				"Payments the bank returned, with the reason code.",
				ach_returns_to_review,
			),
			tab(
				"positive_pay",
				"Positive Pay",
				"The issued-check file for the bank, and the exceptions it reports.",
			),
			tab("check_register", "Check Register", "Every check written, with its state."),
			tab("debits", "Customer Debits", "Customer authorizations for ACH debits."),
			tab(
				"lockbox",
				"Lockbox Import",
				"Lockbox payment files, matched to open invoices.",
				lockbox_to_review,
			),
		],
	},
}


def links_by_label():
	return {item.label: item for item in app_link_targets()}


def shown_tabs(job, settings=None):
	links = links_by_label()
	out = []
	for t in JOBS[job]["tabs"]:
		item = links.get(t.link_label)
		if item and shows(item, settings):
			out.append((t, item))
	return out


def job_shows(job, settings=None) -> bool:
	"""A job page shows when one of its tabs shows."""
	return bool(shown_tabs(job, settings))


@frappe.whitelist(methods=["GET"])
def get_job(job: str, company: str | None = None) -> dict:
	if job not in JOBS:
		frappe.throw(_("No such page."), frappe.DoesNotExistError, title=_("Page Not Found"))
	spec = JOBS[job]
	if company:
		frappe.has_permission("Company", "read", company, throw=True)
		if not is_us_company(company):
			company = None
	tabs = []
	for t, item in shown_tabs(job):
		count = t.count(company) if (t.count and company) else None
		tabs.append(
			{
				"key": t.key,
				"label": _(item.label),
				"purpose": _(t.purpose),
				"count": count,
				"link_type": item.link_type,
				"link_to": item.link_to,
			}
		)
	out = {
		"job": job,
		"title": _(spec["title"]),
		"purpose": _(spec["purpose"]),
		"company": company,
		"tabs": tabs,
	}
	if job == "tax-return-prep" and company:
		out["classification"] = classification_state(company)
	return out


def classification_state(company) -> dict:
	"""The tax classification of the company decides its return; tax lines and M-1/M-2 follow it."""
	from usa_compliance.sources import load_data

	return {
		"value": frappe.get_cached_value("Company", company, "us_tax_classification"),
		"return": frappe.get_cached_value("Company", company, "us_tax_return"),
		"options": [row["classification"] for row in load_data("tax_classifications")["rows"]],
		"can_set": bool(frappe.has_permission("Company", "write", company))
		and applies(company, "income_tax"),
	}


@frappe.whitelist(methods=["POST"])
def set_classification(company: str, classification: str) -> dict:
	"""Set the tax classification of the company from the Tax return prep page, as the guided setup
	does (the Company save sets the return from it)."""
	from usa_compliance.sources import load_data

	frappe.has_permission("Company", "write", company, throw=True)
	options = [row["classification"] for row in load_data("tax_classifications")["rows"]]
	if classification not in options:
		frappe.throw(_("Choose a tax classification from the list."), title=_("Tax Classification"))
	doc = frappe.get_doc("Company", company)
	doc.us_tax_classification = classification
	doc.save()
	return classification_state(company)
