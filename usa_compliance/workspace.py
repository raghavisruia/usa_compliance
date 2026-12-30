"""The app's links and sidebars.

- The app keeps all of its screens in its own sidebar "USA Compliance", which opens from its icon
  on the apps screen. It adds no row to the ERPNext "Accounting" sidebar.
- The app also ships the US "Accounting" sidebar of module Accounts (DEC-060), with core screens only.

A link shows only when its area is on and its target (DocType, Report, Page, Workspace) exists, so a
later phase adds a link by making its target. ROW_PREFIX names the rows that older versions of the
app wrote into the Accounting sidebar; migrate deletes them.
"""

import os

import frappe

from usa_compliance.scope import AREAS, area_enabled

ROW_PREFIX = "usacomp-"
REGION = "United States"
SETUP_GROUP = "Setup"


def link(label, link_type, link_to, icon, area, filters=None, when=None):
	return frappe._dict(
		label=label, link_type=link_type, link_to=link_to, icon=icon, area=area, filters=filters, when=when
	)


# The compliance groups of spec section 5.1, in order. A group shows when one of its links shows.
APP_GROUPS = [
	(
		"Sales Tax",
		"percent",
		[
			link("Sales Tax Liability", "Report", "Sales Tax Liability", "scale", "sales_tax"),
			link("Sales Tax Returns", "DocType", "Sales Tax Return", "file-check", "sales_tax"),
			link("Tax Registrations", "DocType", "Tax Registration", "file-badge", "sales_tax"),
			link("Exemption Certificates", "DocType", "Exemption Certificate", "shield-check", "sales_tax"),
			link("Use Tax Review", "Page", "use-tax-review", "list-checks", "sales_tax"),
			link("Nexus Tracker", "Report", "Economic Nexus", "map", "sales_tax"),
			link("TaxJar", "Workspace", "TaxJar Integration", "percent", "sales_tax"),
		],
	),
	(
		"1099 and Payees",
		"users-round",
		[
			link("1099 Workbench", "Page", "1099-workbench", "file-spreadsheet", "payee_tax"),
			link("Payees", "Page", "payee-tax-review", "users", "payee_tax"),
			link("IRS Filings", "DocType", "IRIS Submission", "upload", "payee_tax"),
			link("Copy B, 1096 and 945", "Report", "Form 945 Backup Withholding", "printer", "payee_tax"),
			link("1099-K Reconciliation", "DocType", "US 1099-K Statement", "scale", "payee_tax"),
			link("Sanctions Screening", "DocType", "Sanctions Screening", "shield-check", "payee_tax"),
		],
	),
	(
		"Income Tax",
		"calculator",
		[
			link("Tax Lines", "Page", "tax-lines", "sigma", "income_tax"),
			link("Book-Tax Differences", "Report", "Book-Tax Worksheet", "scale", "income_tax"),
			link("Tax Depreciation", "Report", "Tax Depreciation Schedule", "calculator", "tax_depreciation"),
			link("Form 4562", "Report", "Form 4562", "file-text", "tax_depreciation"),
			link("Form 4797", "Report", "Form 4797", "file-text", "tax_depreciation"),
			link("Method Change", "Report", "Accounting Method Change", "repeat", "income_tax"),
		],
	),
	(
		"State and Local",
		"map-pin",
		[
			link("Unclaimed Property", "Report", "Unclaimed Property", "wallet", "state_local"),
			link("Property Tax List", "Report", "Business Personal Property", "building", "state_local"),
			link("Gross Receipts Taxes", "Report", "Gross Receipts by State", "chart-column", "state_local"),
		],
	),
	(
		"Other Federal Reports",
		"file-text",
		[
			link("Form 8300 (Cash)", "Report", "Form 8300 Cash Receipts", "banknote", "payee_tax"),
			link(
				"Related Parties (5472)",
				"Report",
				"Related Party Transactions",
				"users",
				"payee_tax",
				when="foreign_owned",
			),
			link("Payment Controls Review", "Report", "Payment Controls Review", "shield-check", "ach"),
		],
	),
	(
		"Payroll",
		"wallet",
		[link("Payroll Import", "DocType", "Payroll Journal Import", "upload", "payroll_import")],
	),
]

# The payment and banking screens, and the setup screens. They are in the app sidebar only.
PAYMENT_LINKS = [
	link("Payment Runs", "Page", "payment-runs", "send", "ach"),
	link("Print Checks", "Page", "print-checks", "printer", "checks"),
	link("Check Register", "Report", "Check Register", "notebook-pen", "checks"),
	link("Positive Pay", "Page", "positive-pay", "shield-check", "checks"),
	link("ACH Returns", "DocType", "ACH Return", "repeat", "ach"),
	link("Customer Debits", "DocType", "ACH Authorization", "hand-coins", "ach"),
	link("Lockbox Import", "DocType", "Lockbox Import", "upload", "ach"),
]
SETUP_LINKS = [
	link("Guided Setup", "Page", "usa-compliance-setup", "wand-sparkles", "locale"),
	link("USA Compliance Settings", "DocType", "USA Compliance Settings", "settings", "locale"),
	link("Tax Year Values", "DocType", "US Tax Year Value", "calendar-days", "locale"),
]

TARGET_DOCTYPES = {"DocType": "DocType", "Report": "Report", "Page": "Page", "Workspace": "Workspace"}


def target_exists(item) -> bool:
	return bool(frappe.db.exists(TARGET_DOCTYPES[item.link_type], item.link_to))


def condition_holds(item) -> bool:
	if item.when == "foreign_owned":
		meta = frappe.get_meta("Company")
		return bool(
			meta.has_field("us_foreign_owned")
			and frappe.db.exists("Company", {"country": REGION, "us_foreign_owned": 1})
		)
	return True


def shows(item, settings=None) -> bool:
	"""`settings`: the USA Compliance Settings being saved. The cached copy is cleared only after the
	commit, so a save passes its own document."""
	if settings is not None and AREAS[item.area]:
		enabled = bool(settings.get(AREAS[item.area]))
	else:
		enabled = area_enabled(item.area)
	return enabled and condition_holds(item) and target_exists(item)


US_SIDEBAR = "Accounting"
US_SIDEBAR_FILE = os.path.join(os.path.dirname(__file__), "sidebar_data", "us_accounting_sidebar.json")


def make_us_sidebar():
	"""DEC-060: the app ships the US "Accounting" sidebar of module Accounts (region United States);
	core keeps the regional sidebar mechanism. Made once; a later edit by an admin stays, and a link
	new in the app file is added."""
	shipped = frappe.get_file_json(US_SIDEBAR_FILE)
	# A link to a core DocType that this ERPNext does not have yet is left out and not recorded as
	# shipped, so it is added on the first migrate after core has it.
	shipped["items"] = [row for row in shipped["items"] if link_target_exists(row)]
	keys = [link_key(row) for row in shipped["items"] if row.get("type") == "Link"]
	if frappe.db.exists("Sidebar", US_SIDEBAR):
		add_new_links(shipped, keys)
	else:
		doc = frappe.get_doc({"doctype": "Sidebar", **shipped})
		doc.standard = 0
		doc.app = "usa_compliance"
		doc.insert(ignore_permissions=True)
	frappe.db.set_default(SHIPPED_LINKS_KEY, frappe.as_json(keys))


SHIPPED_LINKS_KEY = "usa_compliance_us_sidebar_links"


def link_key(row) -> str:
	return f"{row.get('link_type')}:{row.get('link_to')}:{row.get('url') or ''}"


def add_new_links(shipped: dict, keys: list[str]):
	"""A link that a newer app file adds reaches an existing sidebar, after the link before it; a link
	that an admin removed stays removed (it was in the file before)."""
	before = set(frappe.parse_json(frappe.db.get_default(SHIPPED_LINKS_KEY) or "null") or keys)
	new = [row for row in shipped["items"] if row.get("type") == "Link" and link_key(row) not in before]
	if not new:
		return
	doc = frappe.get_doc("Sidebar", US_SIDEBAR)
	have = {link_key(row) for row in doc.items}
	for row in new:
		if link_key(row) in have:
			continue
		position = shipped["items"].index(row)
		previous = next(
			(link_key(r) for r in reversed(shipped["items"][:position]) if r.get("type") == "Link"), None
		)
		index = next((i + 1 for i, r in enumerate(doc.items) if link_key(r) == previous), len(doc.items))
		child = doc.append("items", row)
		doc.items.remove(child)
		doc.items.insert(index, child)
	for idx, row in enumerate(doc.items, 1):
		row.idx = idx
	doc.save(ignore_permissions=True)


def link_target_exists(row) -> bool:
	if row.get("type") != "Link" or row.get("link_type") not in TARGET_DOCTYPES:
		return True
	return bool(frappe.db.exists(TARGET_DOCTYPES[row["link_type"]], row.get("link_to")))


def remove_us_sidebar():
	if frappe.db.exists("Sidebar", {"name": US_SIDEBAR, "app": "usa_compliance", "standard": 0}):
		frappe.delete_doc("Sidebar", US_SIDEBAR, ignore_permissions=True, force=True)


def remove_accounting_rows():
	"""Delete the rows that older versions of the app wrote into the US Accounting sidebars. The app
	now keeps all of its screens in its own sidebar."""
	frappe.db.delete("Sidebar Item", {"name": ("like", ROW_PREFIX + "%"), "parenttype": "Sidebar"})
	# Release Frappe has no country on Sidebar (compat.py): clear every sidebar there.
	filters = {"country": REGION} if frappe.db.has_column("Sidebar", "country") else {}
	for sidebar in frappe.get_all("Sidebar", filters, pluck="name"):
		frappe.clear_document_cache("Sidebar", sidebar)
	frappe.cache.delete_key("bootinfo")


def app_link_targets() -> list:
	"""Every link of the app, for the icon and permission tests."""
	items = [item for _label, _icon, links in APP_GROUPS for item in links]
	return items + PAYMENT_LINKS + SETUP_LINKS


# The app's own place on the desk (DEC-218, DEC-219): an icon on the apps screen, a rail (Dock) with
# one sidebar, and the Home page (page usa-compliance-home: due dates, what needs attention, the
# areas). An area that is off and a target that does not exist hide a link. The sidebar is an app record
# (standard 0), made again on each migrate and on each save of USA Compliance Settings; the Dock
# is a file (dock/usa_compliance/usa_compliance.json).

APP_NAME = "usa_compliance"
APP_TITLE = "USA Compliance"
APP_MODULE = "USA Compliance"
APP_SIDEBAR = "USA Compliance"
APP_HOME_PAGE = "usa-compliance-home"
# The link-list workspace of DEC-218, replaced by the Home page; removed on migrate.
OLD_APP_WORKSPACE = "USA Compliance"
APP_ROLES = ("System Manager", "Accounts Manager", "Accounts User", "Tax Manager")


def app_groups():
	"""The groups of the app sidebar and of the Home page, in order."""
	return [
		("Payments and Banking", "landmark", PAYMENT_LINKS),
		*APP_GROUPS,
		(SETUP_GROUP, "settings", SETUP_LINKS),
	]


def shown_groups(settings=None):
	out = []
	for label, icon, links in app_groups():
		shown = [item for item in links if shows(item, settings)]
		if shown:
			out.append((label, icon, shown))
	return out


# Site config key: while it is set, no user gets the app on the apps screen or the app rail. A site
# sets it until the app is published to its users; the pages still open by their URL.
HIDE_APP_KEY = "usa_compliance_hide_app"


def has_app_permission() -> bool:
	"""The apps screen shows the icon to a user of a US desk with a role of the app."""
	if frappe.conf.get(HIDE_APP_KEY):
		return False
	user = frappe.session.user
	try:
		from frappe.desk.doctype.sidebar.sidebar import get_desk_country
	except ImportError:
		# Release Frappe has no desk country (compat.py): a site with a US company counts as US.
		get_desk_country = None
	if get_desk_country:
		if get_desk_country(user) != REGION:
			return False
	elif not frappe.db.exists("Company", {"country": REGION}):
		return False
	return bool(set(APP_ROLES) & set(frappe.get_roles(user)))


# The app sidebar groups its screens by the job a user comes to do (DEC-220, the UX rethink): the
# main screen of each job is in its group, and every other screen of the app is in the group
# "All Screens", kept closed. Each label names a link of the link list; a link that does not show
# (area off, no target) leaves its group, and a group with no link does not show.
JOB_GROUPS = [
	("Pay", "send", ["Payment Runs", "Print Checks", "Bank Exceptions"]),
	("Sales Tax", "percent", ["Sales Tax by State", "Exemption Certificates", "Use Tax Review"]),
	("Yearly Filings", "calendar-check", ["1099 Year-End", "Tax Return Prep", "State and Local"]),
	("Review", "shield-check", ["Payment Controls Review", "Payroll Import"]),
	(SETUP_GROUP, "settings", ["Setup"]),
]
# The Setup page (DEC-222): the checklist of a company and the rates of the year. Guided Setup,
# USA Compliance Settings and Tax Year Values open from its rows and stay in "All Screens".
SETUP_PAGE = "compliance-setup"
# The job pages (DEC-221, usa_compliance/jobs.py): {label: (page, icon)}. A job page shows when one
# of its tabs shows; the screens of its tabs are not listed again in "All Screens".
JOB_PAGES = {
	"Bank Exceptions": ("bank-exceptions", "triangle-alert"),
	"Sales Tax by State": ("sales-tax-by-state", "map"),
	"1099 Year-End": ("1099-year-end", "file-spreadsheet"),
	"Tax Return Prep": ("tax-return-prep", "calculator"),
	"State and Local": ("state-and-local", "map-pin"),
}
ALL_SCREENS_GROUP = "All Screens"


def section_row(label, icon, keep_closed=0) -> dict:
	return {
		"type": "Section Break",
		"label": label,
		"icon": icon,
		"indent": 1,
		"collapsible": 1,
		"keep_closed": keep_closed,
		"link_type": "DocType",
	}


def sidebar_link_row(item) -> dict:
	row = {
		"type": "Link",
		"label": item.label,
		"link_type": item.link_type,
		"link_to": item.link_to,
		"icon": item.icon,
		"child": 1,
		"collapsible": 1,
		# A page or list opened by its bare URL opens in this sidebar, not in the sidebar that
		# the desk makes for the module of the target.
		"is_default_module": 1,
	}
	if item.filters:
		row["filters"] = frappe.as_json(item.filters)
	return row


def sidebar_items(settings=None) -> list[dict]:
	items = [
		{
			"type": "Link",
			"label": "Home",
			"link_type": "Page",
			"link_to": APP_HOME_PAGE,
			"icon": "house",
			"collapsible": 1,
			"is_default_module": 1,
		}
	]
	from usa_compliance import jobs

	shown = [item for _label, _icon, links in shown_groups(settings) for item in links]
	by_label = {item.label: item for item in shown}
	placed = set()
	if frappe.db.exists("Page", SETUP_PAGE):
		by_label["Setup"] = link("Setup", "Page", SETUP_PAGE, "settings", "locale")
	for label, (page, icon) in JOB_PAGES.items():
		if frappe.db.exists("Page", page) and jobs.job_shows(page, settings):
			by_label[label] = link(label, "Page", page, icon, "locale")
			placed.update(t.link_label for t, _item in jobs.shown_tabs(page, settings))
	for label, icon, labels in JOB_GROUPS:
		links = [by_label[name] for name in labels if name in by_label]
		if not links:
			continue
		items.append(section_row(label, icon))
		items += [sidebar_link_row(item) for item in links]
		placed.update(item.label for item in links)
	rest = [item for item in shown if item.label not in placed]
	if rest:
		items.append(section_row(ALL_SCREENS_GROUP, "layout-grid", keep_closed=1))
		items += [sidebar_link_row(item) for item in rest]
	return items


def make_app_sidebar(settings=None):
	"""The sidebar of the app rail. Made again from the link list each time (the app owns it)."""
	if frappe.db.exists("Sidebar", APP_SIDEBAR):
		doc = frappe.get_doc("Sidebar", APP_SIDEBAR)
	else:
		doc = frappe.new_doc("Sidebar")
		doc.name = APP_SIDEBAR
		doc.title = APP_TITLE
	doc.update(
		{
			"module": APP_MODULE,
			"title": APP_TITLE,
			"header_icon": "landmark",
			"app": APP_NAME,
			"standard": 0,
		}
	)
	if frappe.db.has_column("Sidebar", "country"):
		doc.country = REGION
	doc.set("items", [])
	for row in sidebar_items(settings):
		doc.append("items", row)
	# Frappe lets an app's sidebar change only in developer mode or as a system write
	# (Sidebar.validate_app_content). A save of the settings on a customer site makes this sidebar
	# again, so the app writes it as an import: without the flag the save is refused.
	in_import = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		if doc.is_new():
			doc.insert(ignore_permissions=True, set_name=APP_SIDEBAR)
		else:
			doc.save(ignore_permissions=True)
	finally:
		frappe.flags.in_import = in_import


def remove_old_workspace():
	"""The link-list workspace that DEC-218 made, when the app made it."""
	if frappe.db.exists("Workspace", {"name": OLD_APP_WORKSPACE, "module": APP_MODULE, "standard": 0}):
		frappe.delete_doc("Workspace", OLD_APP_WORKSPACE, ignore_permissions=True, force=True)


def sync_app_shell(settings=None):
	remove_old_workspace()
	make_app_sidebar(settings)
	frappe.cache.delete_key("bootinfo")


def remove_app_shell():
	if frappe.db.exists("Sidebar", APP_SIDEBAR):
		frappe.delete_doc("Sidebar", APP_SIDEBAR, ignore_permissions=True, force=True)
	remove_old_workspace()
