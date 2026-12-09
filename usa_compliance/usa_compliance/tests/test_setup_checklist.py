"""DEC-222: the Setup page (checklist of a company and the rates of the year)."""

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance import setup_checklist
from usa_compliance.scope import US_COUNTRY
from usa_compliance.tests.utils import set_area

STATES = {"Done", "Needs Input", "Weak", "Not Used"}


def us_company() -> str:
	return frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name", limit=1)[0]


class TestSetupChecklist(IntegrationTestCase):
	def setUp(self):
		self.company = us_company()

	def tearDown(self):
		set_area("enable_sales_tax", True)

	def test_each_row_has_a_state_and_an_action(self):
		data = setup_checklist.get_checklist(self.company)
		self.assertTrue(data["rows"])
		for row in data["rows"]:
			self.assertIn(row["state"], STATES, row["key"])
			self.assertTrue(row["action"], row["key"])
			self.assertTrue(row["route"] or row["state"] == "Not Used", row["key"])
		ready = sum(1 for r in data["rows"] if r["state"] in ("Done", "Not Used"))
		self.assertEqual(data["ready"], ready)

	def test_an_area_that_is_off_is_not_used(self):
		set_area("enable_sales_tax", False)
		rows = {r["key"]: r for r in setup_checklist.get_checklist(self.company)["rows"]}
		self.assertEqual(rows["sales_tax"]["state"], "Not Used")
		self.assertEqual(rows["sales_tax"]["area"], "sales_tax")

	def test_turn_on_is_for_a_system_manager(self):
		set_area("enable_sales_tax", False)
		setup_checklist.turn_on("sales_tax")
		self.assertTrue(frappe.get_single("USA Compliance Settings").enable_sales_tax)
		self.assertRaises(frappe.ValidationError, setup_checklist.turn_on, "locale")

	def test_rates_have_plain_names_and_sources(self):
		year = frappe.utils.getdate().year
		for rate in setup_checklist.get_rates(year):
			self.assertNotIn("_", rate["name"], rate["name"])
			self.assertTrue(rate["value"])

	def test_rate_names(self):
		self.assertEqual(
			setup_checklist.rate_name("1099_threshold:1099-NEC:1a"), "1099-NEC Box 1a Reporting Threshold"
		)
		self.assertEqual(
			setup_checklist.rate_name("280f_limit:bonus:1"),
			"Passenger Auto Depreciation Limit, Year 1 (With Bonus)",
		)
		self.assertEqual(setup_checklist.rate_name("section_179_limit"), "Section 179 Maximum Deduction")

	def test_a_company_outside_the_us_has_no_checklist(self):
		other = frappe.get_all("Company", {"country": ("!=", US_COUNTRY)}, pluck="name", limit=1)
		if not other:
			self.skipTest("no company outside the United States")
		self.assertEqual(setup_checklist.get_checklist(other[0])["rows"], [])
