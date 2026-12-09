"""DEC-221: the job pages of the app (1099 year-end, Sales tax by state, Tax return prep, State and
local, Bank exceptions)."""

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance import jobs, workspace
from usa_compliance.scope import US_COUNTRY
from usa_compliance.tests.utils import set_area
from usa_compliance.usa_compliance.tests.test_workspace import SWITCHES


def us_company() -> str:
	return frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name", limit=1)[0]


class TestJobs(IntegrationTestCase):
	def setUp(self):
		for field in SWITCHES:
			set_area(field, True)
		self.company = us_company()

	def tearDown(self):
		for field in SWITCHES:
			set_area(field, True)
		workspace.sync_app_shell()

	def test_each_tab_names_a_link_of_the_app(self):
		labels = {item.label for item in workspace.app_link_targets()}
		for job, spec in jobs.JOBS.items():
			for t in spec["tabs"]:
				self.assertIn(t.link_label, labels, job)

	def test_each_job_has_its_page_and_sidebar_entry(self):
		pages = {page for page, _icon in workspace.JOB_PAGES.values()}
		self.assertEqual(pages, set(jobs.JOBS))
		for page in pages:
			self.assertTrue(frappe.db.exists("Page", page), page)

	def test_get_job_gives_tabs_in_order_with_counts(self):
		data = jobs.get_job("1099-year-end", self.company)
		self.assertEqual(data["title"], "1099 Year-End")
		keys = [t["key"] for t in data["tabs"]]
		expected = [t.key for t in jobs.JOBS["1099-year-end"]["tabs"]]
		self.assertEqual(keys, [k for k in expected if k in keys])
		payees = next(t for t in data["tabs"] if t["key"] == "payees")
		self.assertIsInstance(payees["count"], int)

	def test_area_off_hides_its_job(self):
		self.assertTrue(jobs.job_shows("sales-tax-by-state"))
		set_area("enable_sales_tax", False)
		self.assertFalse(jobs.job_shows("sales-tax-by-state"))
		self.assertEqual(jobs.get_job("sales-tax-by-state", self.company)["tabs"], [])
		labels = [row.label for row in frappe.get_doc("Sidebar", workspace.APP_SIDEBAR).items]
		self.assertNotIn("Sales Tax by State", labels)

	def test_sidebar_does_not_list_a_tab_screen_again(self):
		doc = frappe.get_doc("Sidebar", workspace.APP_SIDEBAR)
		labels = [row.label for row in doc.items if row.type == "Link"]
		self.assertIn("1099 Year-End", labels)
		self.assertNotIn("IRS Filings", labels)
		self.assertEqual(len(labels), len(set(labels)))

	def test_unknown_job_is_refused(self):
		self.assertRaises(frappe.DoesNotExistError, jobs.get_job, "no-such-job")

	def test_tax_return_prep_carries_the_classification(self):
		data = jobs.get_job("tax-return-prep", self.company)
		self.assertIn("classification", data)
		self.assertIn(data["classification"]["value"], [None, "", *data["classification"]["options"]])

	def test_set_classification_takes_only_a_listed_value(self):
		self.assertRaises(frappe.ValidationError, jobs.set_classification, self.company, "Not a class")
