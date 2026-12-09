"""DEC-219: the Home page of the app (due dates, what needs attention, the areas)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate

from usa_compliance import home
from usa_compliance.scope import US_COUNTRY


def us_company() -> str:
	return frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name", limit=1)[0]


class TestHome(IntegrationTestCase):
	def setUp(self):
		self.company = us_company()
		self.on_date = getdate("2026-12-04")

	def test_a_company_outside_the_us_is_not_shown(self):
		other = frappe.get_all("Company", {"country": ("!=", US_COUNTRY)}, pluck="name", limit=1)
		if not other:
			self.skipTest("no company outside the United States")
		self.assertEqual(home.get_home(other[0]), {"company": other[0], "us": False})

	def test_home_has_its_three_parts(self):
		data = home.get_home(self.company, str(self.on_date))
		self.assertTrue(data["us"])
		self.assertEqual(data["window_days"], home.DUE_DATE_WINDOW_DAYS)
		for key in ("due_dates", "attention", "areas"):
			self.assertIsInstance(data[key], list)
		self.assertTrue(data["areas"])

	def test_due_dates_inside_the_window_in_date_order(self):
		rows = [
			{"date": add_days(self.on_date, 30), "label": "Later", "route": "/app/tax-registration/A"},
			{"date": add_days(self.on_date, 5), "label": "Sooner", "route": "/app/tax-registration/B"},
			{"date": add_days(self.on_date, 200), "label": "Too far", "route": "/app/x"},
			{"date": add_days(self.on_date, -1), "label": "Past", "route": "/app/x"},
		]
		with patch.object(home, "hook_rows", return_value=rows):
			due = home.get_due_dates(self.company, self.on_date)
		self.assertEqual([row["label"] for row in due], ["Sooner", "Later"])

	def test_attention_drops_rows_with_no_count_and_tags_hook_rows(self):
		hook = [
			{"label": "Certificates", "count": 2, "route": "/app/exemption-certificate?status=Expiring"},
			{"label": "Nothing", "count": 0, "route": "/app/use-tax-review"},
		]
		with (
			patch.object(home, "hook_rows", return_value=hook),
			patch.object(home, "setup_rows", return_value=[]),
			patch.object(home, "payment_rows", return_value=[]),
			patch.object(home, "payee_rows", return_value=[]),
			patch.object(home, "income_tax_rows", return_value=[]),
		):
			rows = home.get_attention(self.company, self.on_date)
		self.assertEqual([(r["label"], r["area"]) for r in rows], [("Certificates", "Sales Tax")])

	def test_areas_are_the_job_pages_with_their_open_count(self):
		from usa_compliance.jobs import get_job

		for area in home.get_areas(self.company):
			self.assertEqual(area["link_type"], "Page")
			self.assertTrue(frappe.db.exists("Page", area["link_to"]))
			job = get_job(area["key"], self.company)
			unset = job.get("classification") and not job["classification"]["value"]
			self.assertEqual(area["open"], sum(t["count"] or 0 for t in job["tabs"]) + (1 if unset else 0))

	def test_route_of_a_core_list_route(self):
		self.assertEqual(
			home.route_of(["List", "Bank Transaction", {"status": "Unreconciled"}]), "/app/bank-transaction"
		)
		self.assertEqual(home.route_of("/app/use-tax-review"), "/app/use-tax-review")
		self.assertEqual(home.route_of(None), "")

	def test_a_user_without_read_on_the_company_is_refused(self):
		with patch("frappe.has_permission", side_effect=frappe.PermissionError):
			self.assertRaises(frappe.PermissionError, home.get_home, self.company)
