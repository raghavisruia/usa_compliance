"""Guided setup (LOC-11, part) and the US terms action (TR-03)."""

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.utils import make_company
from usa_compliance.usa_compliance.page.usa_compliance_setup import usa_compliance_setup as setup

US_CO = "_Test US Setup Co"
IN_CO = "_Test IN Setup Co"


class TestGuidedSetup(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_company(US_CO, "United States", "_TUSS")
		make_company(IN_CO, "India", "_TINS2")

	def company(self, state):
		return next(c for c in state["companies"] if c["name"] == US_CO)

	def test_lists_only_us_companies(self):
		names = [c["name"] for c in setup.get_state()["companies"]]
		self.assertIn(US_CO, names)
		self.assertNotIn(IN_CO, names)

	def test_steps_complete_the_company_card(self):
		setup.save_company_step(US_CO, "S corporation")
		setup.save_tax_ids_step(US_CO, "04-1234567", "1700 Lincoln St", "Denver", "CO", "80203")
		card = self.company(setup.get_state())
		self.assertEqual(card["tax_return"], "Form 1120-S")
		self.assertEqual(card["ein_masked"], "**-***4567")
		self.assertEqual(card["address"]["us_state_code"], "CO")
		# Later phases add steps (P04: checks); the two steps of this test are complete.
		self.assertEqual(
			{k: card["steps"][k] for k in ("company", "tax_ids")}, {"company": True, "tax_ids": True}
		)

	def test_step_again_updates_the_same_address(self):
		setup.save_tax_ids_step(US_CO, "04-1234567", "1700 Lincoln St", "Denver", "CO", "80203")
		first = self.company(setup.get_state())["address"]["name"]
		setup.save_tax_ids_step(US_CO, "", "1800 Lincoln St", "Denver", "CO", "80203")
		card = self.company(setup.get_state())
		self.assertEqual(card["address"]["name"], first)
		self.assertEqual(card["ein_masked"], "**-***4567", "an empty EIN keeps the EIN on file")

	def test_bad_zip_is_refused(self):
		self.assertRaises(
			frappe.ValidationError,
			setup.save_tax_ids_step,
			US_CO,
			"04-1234567",
			"1 St",
			"Denver",
			"CO",
			"8020",
		)

	def test_us_terms_for_users_of_us_companies(self):
		"""TR-03: the action sets en-US only for users whose default company is a US company."""
		users = {}
		for key, company, language in (("us", US_CO, "en"), ("in", IN_CO, "en"), ("es", US_CO, "es")):
			email = f"_test_terms_{key}@example.com"
			if not frappe.db.exists("User", email):
				frappe.get_doc(
					{"doctype": "User", "email": email, "first_name": key, "send_welcome_email": 0}
				).insert(ignore_permissions=True).add_roles("Accounts User")
			frappe.db.set_value("User", email, "language", language)
			frappe.defaults.set_user_default("company", company, email)
			users[key] = email
		frappe.clear_cache()
		candidates = setup.us_terms_candidates()
		self.assertIn(users["us"], candidates)
		self.assertNotIn(users["in"], candidates)
		self.assertNotIn(users["es"], candidates)
		setup.apply_us_terms()
		self.assertEqual(frappe.db.get_value("User", users["us"], "language"), "en-US")
		self.assertEqual(frappe.db.get_value("User", users["in"], "language"), "en")
		self.assertEqual(frappe.db.get_value("User", users["es"], "language"), "es")

	def test_a_user_with_no_language_follows_the_system_language(self):
		email = "_test_terms_none@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "none", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts User")
		frappe.db.set_value("User", email, "language", None)
		frappe.defaults.set_user_default("company", US_CO, email)
		frappe.clear_cache()
		frappe.db.set_single_value("System Settings", "language", "es")
		self.assertNotIn(email, setup.us_terms_candidates())
		frappe.db.set_single_value("System Settings", "language", "en")
		self.assertIn(email, setup.us_terms_candidates())
