import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.scope import AREAS, applies, area_enabled, is_us_company
from usa_compliance.tests.utils import make_company, set_area

US_CO = "_Test US Scope Co"
IN_CO = "_Test IN Scope Co"
SWITCHES = [field for field in AREAS.values() if field]


class TestScope(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_company(US_CO, "United States", "TUSC")
		make_company(IN_CO, "India", "TINS")

	def setUp(self):
		for field in SWITCHES:
			set_area(field, True)

	def tearDown(self):
		frappe.clear_document_cache("USA Compliance Settings", "USA Compliance Settings")

	def test_us_company_with_area_on(self):
		self.assertTrue(applies(US_CO, "payee_tax"))

	def test_area_off(self):
		set_area("enable_state_local", False)
		self.assertFalse(applies(US_CO, "state_local"))
		self.assertTrue(applies(US_CO, "payee_tax"))

	def test_non_us_company(self):
		for area in AREAS:
			self.assertFalse(applies(IN_CO, area), area)
		self.assertFalse(is_us_company(None))

	def test_locale_always_on(self):
		for field in SWITCHES:
			set_area(field, False)
		self.assertTrue(applies(US_CO, "locale"))

	def test_unknown_area(self):
		self.assertRaises(frappe.ValidationError, area_enabled, "unknown")
		self.assertRaises(frappe.ValidationError, applies, IN_CO, "unknown")

	def test_no_query_for_cached_company(self):
		is_us_company(IN_CO)
		is_us_company(US_CO)
		area_enabled("payee_tax")
		with self.assertQueryCount(0):
			applies(IN_CO, "payee_tax")
			applies(US_CO, "payee_tax")
