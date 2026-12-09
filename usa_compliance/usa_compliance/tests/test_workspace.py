"""The US Accounting sidebar and the en-US words (spec section 5, US-WS-01, US-WS-02, US-TR-01, MIG-05)."""

from unittest.mock import patch

import frappe
from frappe.desk.doctype.sidebar.sidebar import get_sidebar_bases
from frappe.tests import IntegrationTestCase

from usa_compliance import workspace
from usa_compliance.scope import AREAS
from usa_compliance.tests import rules
from usa_compliance.tests.utils import set_area

SWITCHES = [field for field in AREAS.values() if field]
US_GROUPS_IN_ORDER = ["Sales and receivables", "Purchases and payables", "Banking", "Accounting"]


def rows_for(region):
	frappe.local.request_cache.clear()
	with patch("frappe.desk.doctype.sidebar.sidebar.get_desk_country", return_value=region):
		return get_sidebar_bases(["Accounts"])


def labels(rows, kind=None):
	return [row.label for row in rows if kind is None or row.type == kind]


class TestAccountingSidebar(IntegrationTestCase):
	def setUp(self):
		for field in SWITCHES:
			set_area(field, True)
		# The app ships the US sidebar (DEC-060); install makes it.
		workspace.make_us_sidebar()
		workspace.sync_sidebar()

	def tearDown(self):
		for field in SWITCHES:
			set_area(field, True)
		workspace.sync_sidebar()

	def test_us_company_sees_the_groups_in_order(self):
		"""US-WS-01: a US company sees the core groups in order, the app groups before Setup, Setup last."""
		bases = rows_for("United States")
		rows = bases["Accounting"].rows
		groups = labels(rows, "Section Break")
		self.assertEqual(groups[: len(US_GROUPS_IN_ORDER)], US_GROUPS_IN_ORDER)
		self.assertEqual(groups[-1], "Setup")
		self.assertEqual(rows[0].label, "Home")
		setup = labels(rows)[labels(rows).index("Setup") :]
		for link in ("Guided Setup", "USA Compliance Settings", "Tax Year Values"):
			self.assertIn(link, setup)

	def test_other_company_sees_todays_accounts_sidebar(self):
		"""US-WS-01 and MIG-05: an Indian company sees the Accounts sidebar, with no row of the app."""
		bases = rows_for("India")
		self.assertNotIn("Accounting", bases)
		names = [row.get("name") or "" for row in bases["Accounts"].rows]
		self.assertFalse([n for n in names if n.startswith(workspace.ROW_PREFIX)])

	def test_area_off_removes_its_group_and_on_brings_it_back(self):
		"""US-WS-02: switching the area off removes its links on settings save; on again: back."""
		test_link = workspace.link(
			"Test state link", "DocType", "US Tax Year Value", "map-pin", "state_local"
		)
		groups = [("State and Local", "map-pin", [test_link])]
		with patch.object(workspace, "APP_GROUPS", groups):
			workspace.sync_sidebar()
			self.assertIn("State and Local", labels(rows_for("United States")["Accounting"].rows))
			set_area("enable_state_local", False)
			self.assertNotIn("State and Local", labels(rows_for("United States")["Accounting"].rows))
			set_area("enable_state_local", True)
			self.assertIn("Test state link", labels(rows_for("United States")["Accounting"].rows))

	def test_link_with_no_target_is_not_shown(self):
		missing = workspace.link(
			"Test missing report", "Report", "_Test No Such Report", "map-pin", "payee_tax"
		)
		present = workspace.link(
			"Test present doctype", "DocType", "US Tax Year Value", "map-pin", "payee_tax"
		)
		with patch.object(workspace, "APP_GROUPS", [("1099 and Payees", "users-round", [missing, present])]):
			workspace.sync_sidebar()
			rows = labels(rows_for("United States")["Accounting"].rows)
		self.assertNotIn("Test missing report", rows)
		self.assertIn("Test present doctype", rows)
		workspace.sync_sidebar()

	def test_sync_is_idempotent_and_never_touches_core_rows(self):
		"""WS-03: two syncs give the same rows; core rows keep their order and names."""
		sidebar = workspace.us_sidebars()[0]
		core_before = frappe.get_all(
			"Sidebar Item",
			{"parent": sidebar, "name": ("not like", workspace.ROW_PREFIX + "%")},
			pluck="name",
			order_by="idx",
		)
		workspace.sync_sidebar()
		first = frappe.get_all("Sidebar Item", {"parent": sidebar}, ["name", "idx", "label"], order_by="idx")
		workspace.sync_sidebar()
		second = frappe.get_all("Sidebar Item", {"parent": sidebar}, ["name", "idx", "label"], order_by="idx")
		self.assertEqual(first, second)
		core_after = [r.name for r in second if not r.name.startswith(workspace.ROW_PREFIX)]
		self.assertEqual(core_before, core_after)

	def test_uninstall_removes_exactly_its_rows(self):
		sidebar = workspace.us_sidebars()[0]
		core = frappe.db.count(
			"Sidebar Item", {"parent": sidebar, "name": ("not like", workspace.ROW_PREFIX + "%")}
		)
		workspace.remove_rows()
		self.assertEqual(frappe.db.count("Sidebar Item", {"parent": sidebar}), core)

	def test_fixture_modified_time_does_not_change(self):
		"""The rows are written without a document save, so a newer ERPNext fixture still imports."""
		sidebar = workspace.us_sidebars()[0]
		before = frappe.db.get_value("Sidebar", sidebar, "modified")
		workspace.sync_sidebar()
		self.assertEqual(frappe.db.get_value("Sidebar", sidebar, "modified"), before)

	def test_icons_exist(self):
		"""WS-06: each icon of the app and of the US sidebar is in the lucide sprite."""
		names = [item.icon for item in workspace.app_link_targets()]
		names += [icon for _label, icon, _links in workspace.APP_GROUPS]
		names += frappe.get_all("Sidebar Item", {"parent": ("in", workspace.us_sidebars())}, pluck="icon")
		self.assertEqual(rules.unknown_icons([n for n in names if n]), [])

	def test_accounts_user_never_gets_a_refused_link(self):
		"""WS-07: each link the Accounts User sees opens a target the user can read."""
		user = "ui.accountsuser@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "AU", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts User")
		from frappe.desk.doctype.sidebar.sidebar import resolve_sidebar

		frappe.set_user(user)
		try:
			with patch("frappe.desk.doctype.sidebar.sidebar.get_desk_country", return_value="United States"):
				frappe.local.request_cache.clear()
				resolved = resolve_sidebar("Accounting", user)
			self.assertTrue(resolved and resolved.items)
			links = [item for item in resolved.items if item.get("type") == "Link"]
			self.assertTrue(links)
			for item in links:
				if item["link_type"] == "DocType":
					self.assertTrue(frappe.has_permission(item["link_to"], "read"), item["link_to"])
				elif item["link_type"] == "Report":
					self.assertTrue(frappe.get_doc("Report", item["link_to"]).is_permitted(), item["link_to"])
				elif item["link_type"] == "Page":
					self.assertTrue(frappe.get_doc("Page", item["link_to"]).is_permitted(), item["link_to"])
				elif item["link_type"] == "Workspace":
					self.assertTrue(frappe.db.exists("Workspace", item["link_to"]), item["link_to"])
				elif item["link_type"] == "Dashboard":
					self.assertTrue(
						frappe.has_permission("Dashboard", "read", item["link_to"]), item["link_to"]
					)
				elif item["link_type"] == "URL":
					self.assertTrue(item.get("url", "").startswith("/"), item)
				else:
					self.fail(f"link type with no check: {item['link_type']}")
		finally:
			frappe.set_user("Administrator")


class TestUSWords(IntegrationTestCase):
	def test_bill_for_en_us(self):
		"""US-TR-01: with en-US the form title of a Purchase Invoice is Bill; with en it is Purchase Invoice."""
		frappe.db.delete("Translation", {"language": "en-US", "source_text": "Purchase Invoice"})
		frappe.get_doc(
			{
				"doctype": "Translation",
				"language": "en-US",
				"source_text": "Purchase Invoice",
				"translated_text": "Bill",
			}
		).insert()
		frappe.translate.clear_cache()
		self.assertEqual(frappe.translate.get_all_translations("en-US").get("Purchase Invoice"), "Bill")
		self.assertNotEqual(frappe.translate.get_all_translations("en").get("Purchase Invoice"), "Bill")


class TestUSSidebarOfTheApp(IntegrationTestCase):
	"""DEC-060: the app ships the US "Accounting" sidebar (it was core change C14)."""

	def test_us_company_gets_the_us_accounting_sidebar(self):
		from unittest.mock import patch

		from frappe.desk.doctype.sidebar.sidebar import get_sidebar_bases

		from usa_compliance.workspace import make_us_sidebar

		make_us_sidebar()
		with patch("frappe.desk.doctype.sidebar.sidebar.get_desk_country", return_value="United States"):
			bases = get_sidebar_bases(["Accounts"])
		self.assertIn("Accounting", bases)
		self.assertNotIn("Accounts", bases)
		core = ["Sales and receivables", "Purchases and payables", "Banking", "Accounting", "Other", "Setup"]
		groups = [
			row.label for row in bases["Accounting"].rows if row.type == "Section Break" and row.label in core
		]
		self.assertEqual(groups, core)
		self.assertEqual(
			frappe.db.get_value("Sidebar", "Accounting", ["standard", "app"]), (0, "usa_compliance")
		)
		with patch("frappe.desk.doctype.sidebar.sidebar.get_desk_country", return_value="India"):
			self.assertNotIn("Accounting", get_sidebar_bases(["Accounts"]))

	def test_us_sidebar_keeps_each_link_of_the_accounts_sidebar(self):
		"""A user of a US company loses no link of the core Accounts sidebar."""
		import json

		from usa_compliance.workspace import US_SIDEBAR_FILE

		key = ("link_type", "link_to", "url", "filters")

		def links(path):
			with open(path) as fh:
				rows = json.load(fh)["items"]
			return {tuple(r.get(k) for k in key) for r in rows if r.get("type") == "Link"}

		core = frappe.get_app_path("erpnext", "accounts", "sidebar", "accounts", "accounts.json")
		self.assertEqual(links(core) - links(US_SIDEBAR_FILE), set())

	def test_a_new_link_of_the_app_file_reaches_an_existing_sidebar(self):
		"""A link new in the app file is added on migrate; a link an admin removed stays removed."""
		workspace.make_us_sidebar()
		doc = frappe.get_doc("Sidebar", "Accounting")
		doc.items = [r for r in doc.items if r.link_to not in ("Cheque", "Cheque Book")]
		doc.save(ignore_permissions=True)
		workspace.make_us_sidebar()
		links = [r.link_to for r in frappe.get_doc("Sidebar", "Accounting").items]
		self.assertNotIn("Cheque", links)  # removed by an admin, shipped before
		shipped = frappe.parse_json(frappe.db.get_default(workspace.SHIPPED_LINKS_KEY))
		frappe.db.set_default(
			workspace.SHIPPED_LINKS_KEY,
			frappe.as_json([k for k in shipped if not k.startswith("DocType:Cheque Book:")]),
		)
		workspace.make_us_sidebar()  # Cheque Book is new to the app file now
		links = [r.link_to for r in frappe.get_doc("Sidebar", "Accounting").items]
		self.assertIn("Cheque Book", links)
		self.assertNotIn("Cheque", links)


class TestAppShell(IntegrationTestCase):
	"""DEC-218, DEC-219: the app has its own icon on the apps screen, a rail, a sidebar and a Home page."""

	def setUp(self):
		for field in SWITCHES:
			set_area(field, True)
		workspace.sync_app_shell()

	def tearDown(self):
		for field in SWITCHES:
			set_area(field, True)
		workspace.sync_app_shell()

	def sidebar_labels(self, kind=None):
		doc = frappe.get_doc("Sidebar", workspace.APP_SIDEBAR)
		return [row.label for row in doc.items if kind is None or row.type == kind]

	def test_sidebar_and_home_are_made(self):
		doc = frappe.get_doc("Sidebar", workspace.APP_SIDEBAR)
		self.assertEqual(
			(doc.module, doc.country, doc.app, doc.standard),
			(workspace.APP_MODULE, workspace.REGION, workspace.APP_NAME, 0),
		)
		self.assertEqual(
			(doc.items[0].label, doc.items[0].link_type, doc.items[0].link_to),
			("Home", "Page", workspace.APP_HOME_PAGE),
		)
		self.assertTrue(frappe.db.exists("Page", workspace.APP_HOME_PAGE))
		groups = self.sidebar_labels("Section Break")
		self.assertEqual(groups[0], "Pay")
		self.assertEqual(groups[-1], workspace.ALL_SCREENS_GROUP)

	def test_sidebar_groups_screens_by_job(self):
		doc = frappe.get_doc("Sidebar", workspace.APP_SIDEBAR)
		links = [row.label for row in doc.items if row.type == "Link" and row.label != "Home"]
		shown = [item.label for _l, _i, items in workspace.shown_groups() for item in items]
		# Every screen of the app is in the sidebar, or a tab of a job page in it
		from usa_compliance import jobs

		tabs = {
			t.link_label for page, _icon in workspace.JOB_PAGES.values() for t, _i in jobs.shown_tabs(page)
		}
		self.assertEqual(set(shown) - tabs, set(links) - set(workspace.JOB_PAGES) - {"Setup"} - tabs)
		self.assertEqual(len(links), len(set(links)))
		sections = [row for row in doc.items if row.type == "Section Break"]
		self.assertEqual(
			[row.label for row in sections][:5], [label for label, _i, _l in workspace.JOB_GROUPS]
		)
		closed = [row.label for row in sections if row.keep_closed]
		self.assertIn(closed, ([], [workspace.ALL_SCREENS_GROUP]))

	def test_old_link_list_workspace_is_removed(self):
		frappe.get_doc(
			{
				"doctype": "Workspace",
				"label": workspace.OLD_APP_WORKSPACE,
				"title": workspace.OLD_APP_WORKSPACE,
				"module": workspace.APP_MODULE,
				"public": 1,
				"standard": 0,
				"content": "[]",
			}
		).insert(ignore_permissions=True, ignore_if_duplicate=True)
		workspace.sync_app_shell()
		self.assertFalse(frappe.db.exists("Workspace", workspace.OLD_APP_WORKSPACE))

	def test_links_of_the_app_open_in_its_sidebar(self):
		doc = frappe.get_doc("Sidebar", workspace.APP_SIDEBAR)
		links = [row for row in doc.items if row.type == "Link" and row.label != "Home"]
		self.assertTrue(links)
		self.assertTrue(all(row.is_default_module for row in links))

	def test_area_off_removes_its_group_from_sidebar_and_home(self):
		self.assertIn("Sales Tax", self.sidebar_labels())
		set_area("enable_sales_tax", False)
		self.assertNotIn("Sales Tax", self.sidebar_labels())
		self.assertNotIn("Sales Tax", [label for label, _icon, _links in workspace.shown_groups()])
		set_area("enable_sales_tax", True)
		self.assertIn("Sales Tax", self.sidebar_labels())

	def test_sync_is_idempotent(self):
		first = self.sidebar_labels()
		workspace.sync_app_shell()
		self.assertEqual(self.sidebar_labels(), first)

	def test_apps_screen_icon_only_for_a_us_desk_with_a_role(self):
		target = "frappe.desk.doctype.sidebar.sidebar.get_desk_country"
		with patch(target, return_value="United States"):
			self.assertTrue(workspace.has_app_permission())
		with patch(target, return_value="India"):
			self.assertFalse(workspace.has_app_permission())
		with patch(target, return_value="United States"), patch("frappe.get_roles", return_value=["Guest"]):
			self.assertFalse(workspace.has_app_permission())

	def test_hook_and_dock_name_the_shell(self):
		entry = frappe.get_hooks("add_to_apps_screen", app_name=workspace.APP_NAME)[0]
		self.assertEqual(entry["route"], "/desk/" + workspace.APP_HOME_PAGE)
		dock = frappe.get_file_json(
			frappe.get_app_path(workspace.APP_NAME, "dock", workspace.APP_NAME, f"{workspace.APP_NAME}.json")
		)
		self.assertEqual(
			[(row["link_type"], row["link_to"]) for row in dock["items"]],
			[("Sidebar", workspace.APP_SIDEBAR)],
		)

	def test_icons_exist(self):
		doc = frappe.get_doc("Sidebar", workspace.APP_SIDEBAR)
		dock = frappe.get_file_json(
			frappe.get_app_path(workspace.APP_NAME, "dock", workspace.APP_NAME, f"{workspace.APP_NAME}.json")
		)
		names = [row.icon for row in doc.items if row.icon] + [doc.header_icon]
		names += [row["icon"] for row in dock["items"]]
		names += [icon for _label, icon, _links in workspace.app_groups()]
		self.assertEqual(rules.unknown_icons(names), [])

	def test_uninstall_removes_the_shell(self):
		workspace.remove_app_shell()
		self.assertFalse(frappe.db.exists("Sidebar", workspace.APP_SIDEBAR))
		self.assertFalse(frappe.db.exists("Workspace", workspace.OLD_APP_WORKSPACE))
		workspace.sync_app_shell()
