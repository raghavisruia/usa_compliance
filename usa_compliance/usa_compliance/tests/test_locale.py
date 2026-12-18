"""US locale: addresses, TIN formats, amount in words, page size, tax classification (LOC-01 to LOC-06)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import money_in_words

try:
	# Only the core branch us-accounting-final has this; release Frappe does not.
	from frappe.utils.print_utils import resolve_page_size
except ImportError:
	resolve_page_size = None

from usa_compliance import tin
from usa_compliance.tests.utils import make_company, source
from usa_compliance.us_locale import ZIP_ERROR

US_CO = "_Test US Locale Co"
IN_CO = "_Test IN Locale Co"


def address(**values):
	doc = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": "Test",
			"address_type": "Billing",
			"address_line1": "1 Test Street",
			"city": "Denver",
			"country": "United States",
			**values,
		}
	)
	return doc


class TestAddress(IntegrationTestCase):
	@source("SRC-STL-05", "SRC-STL-04")
	def test_zip_code(self):
		"""US-LOC-03: 8020 is refused with the error text; 80202 and 80202-1218 are accepted."""
		with self.assertRaises(frappe.ValidationError) as ctx:
			address(pincode="8020", us_state_code="CO").insert()
		self.assertIn(ZIP_ERROR, str(ctx.exception))
		self.assertEqual(address(pincode="80202-1218", us_state_code="CO").insert().pincode, "80202-1218")
		self.assertTrue(address(pincode="80202", us_state_code="CO").insert().name)

	@source("SRC-STL-04")
	def test_state_code_sets_state(self):
		"""LOC-02: the USPS code is stored in State; a typed code is read back into the list."""
		doc = address(pincode="80202", us_state_code="CO").insert()
		self.assertEqual(doc.state, "CO")
		doc = address(pincode="80202", state="co").insert()
		self.assertEqual((doc.us_state_code, doc.state), ("CO", "CO"))
		doc = address(pincode="80202", state="Colorado").insert()
		self.assertEqual((doc.us_state_code, doc.state), ("CO", "CO"))

	def test_old_address_stays_editable_and_a_set_state_is_kept(self):
		"""An address with an old ZIP format can be edited; a State set by an import sets the code."""
		doc = address(pincode="80202", us_state_code="CO").insert()
		frappe.db.set_value("Address", doc.name, "pincode", "802021234")
		doc = frappe.get_doc("Address", doc.name)
		doc.phone = "555-0100"
		doc.save()
		doc.state = "TX"
		doc.save()
		self.assertEqual((doc.us_state_code, doc.state), ("TX", "TX"))
		doc.us_state_code = "NM"
		doc.save()
		self.assertEqual((doc.us_state_code, doc.state), ("NM", "NM"))

	def test_a_state_with_no_code_is_refused(self):
		doc = address(pincode="80202", us_state_code="CO").insert()
		doc.state = "Colorad"
		with self.assertRaises(frappe.ValidationError) as ctx:
			doc.save()
		self.assertIn("State (USPS code)", str(ctx.exception))
		with self.assertRaises(frappe.ValidationError):
			address(pincode="80202", state="Ontario").insert()

	@source("SRC-STL-04")
	def test_state_list_has_the_59_codes(self):
		from usa_compliance.us_locale import state_codes

		codes = state_codes()
		self.assertEqual(len(codes), 59)
		for code in ("DC", "PR", "GU", "VI", "AS", "MP", "AA", "AE", "AP"):
			self.assertIn(code, codes)
		for code in ("FM", "MH", "PW"):
			self.assertNotIn(code, codes)

	def test_non_us_address_is_not_checked(self):
		doc = address(country="India", pincode="8020", state="Karnataka").insert()
		self.assertEqual(doc.state, "Karnataka")


class TestTIN(IntegrationTestCase):
	@source("SRC-IRS-92")
	def test_ein(self):
		"""LOC-04: EIN XX-XXXXXXX with a valid IRS prefix; masked to the last 4 digits."""
		self.assertEqual(tin.validate_tin("041234567", tin.EIN), "04-1234567")
		self.assertRaises(frappe.ValidationError, tin.validate_tin, "07-1234567", tin.EIN)
		self.assertRaises(frappe.ValidationError, tin.validate_tin, "04-12345", tin.EIN)
		self.assertEqual(tin.mask_tin("04-1234567", tin.EIN), "**-***4567")

	@source("SRC-IRS-93")
	def test_itin_and_ssn(self):
		"""LOC-04: an ITIN starts with 9 with digits 4-5 in the IRS ranges; an SSN does not start with 9."""
		self.assertEqual(tin.validate_tin("912701234", tin.ITIN), "912-70-1234")
		self.assertRaises(frappe.ValidationError, tin.validate_tin, "912691234", tin.ITIN)
		self.assertRaises(frappe.ValidationError, tin.validate_tin, "912931234", tin.ITIN)
		self.assertEqual(tin.tin_type_of("912-70-1234"), tin.ITIN)
		self.assertEqual(tin.tin_type_of("04-1234567"), tin.EIN)
		self.assertEqual(tin.validate_tin("123-45-6789", tin.SSN), "123-45-6789")
		self.assertRaises(frappe.ValidationError, tin.validate_tin, "912-70-1234", tin.SSN)
		self.assertEqual(tin.mask_tin("123456789", tin.SSN), "***-**-6789")


class TestCompany(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_company(US_CO, "United States", "_TULC")
		make_company(IN_CO, "India", "_TILC")

	@source("SRC-ITR-01", "SRC-ITR-02", "SRC-ITR-03", "SRC-ITR-04")
	def test_tax_classification_sets_the_return(self):
		"""LOC-06: each classification gives its federal return."""
		doc = frappe.get_doc("Company", US_CO)
		expected = {
			"C corporation": "Form 1120",
			"S corporation": "Form 1120-S",
			"Partnership": "Form 1065",
			"Sole proprietorship": "Schedule C (Form 1040)",
		}
		for classification, form in expected.items():
			doc.us_tax_classification = classification
			doc.save()
			self.assertEqual(doc.us_tax_return, form)

	@source("SRC-IRS-92")
	def test_ein_is_checked_and_masked(self):
		doc = frappe.get_doc("Company", US_CO)
		doc.us_ein = "04-1234567"
		doc.save()
		self.assertEqual(doc.us_ein_masked, "**-***4567")
		doc.us_ein = "07-1234567"
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_full_ein_only_for_tax_manager(self):
		from usa_compliance.us_locale import get_company_ein

		doc = frappe.get_doc("Company", US_CO)
		doc.us_ein = "04-1234567"
		doc.save()
		self.assertEqual(get_company_ein(US_CO), "04-1234567")
		user = "_test_no_tax_manager@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "No", "send_welcome_email": 0}
			).insert(ignore_permissions=True).add_roles("Accounts Manager")
		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, get_company_ein, US_CO)
		finally:
			frappe.set_user("Administrator")

	def test_page_size_by_country(self):
		if not resolve_page_size:
			self.skipTest("Frappe has no resolve_page_size (core change not upstream)")
		"""US-LOC-01 and US-LOC-02 (page part): Letter for a US company, A4 for a company in India."""
		frappe.db.set_single_value("Print Settings", "use_country_page_size", 1)
		self.assertEqual(resolve_page_size("A4", frappe._dict(company=US_CO)), "Letter")
		self.assertEqual(resolve_page_size("A4", frappe._dict(company=IN_CO)), "A4")

	def test_amount_in_words(self):
		"""US-LOC-01: the fraction style of a check; US-LOC-02: INR keeps its words."""
		frappe.db.set_value("Currency", "USD", "money_in_words_unit", "Dollars")
		cases = {
			0.05: "Zero and 05/100 Dollars",
			1: "One and 00/100 Dollars",
			1250.50: "One Thousand Two Hundred Fifty and 50/100 Dollars",
			1000000: "One Million and 00/100 Dollars",
			19.99: "Nineteen and 99/100 Dollars",
		}
		for amount, words in cases.items():
			self.assertEqual(money_in_words(amount, "USD", style="Fraction"), words)
		self.assertNotIn("/100", money_in_words(1250.50, "INR"))


class TestCustomFieldRules(IntegrationTestCase):
	def test_each_custom_field_has_prefix_anchor_and_scope(self):
		"""Spec 13.2: prefix us_, an insert_after, and a depends_on with the scope of a US company."""
		from usa_compliance.custom_fields import get_custom_fields
		from usa_compliance.tests import rules

		self.assertEqual(rules.custom_field_problems(get_custom_fields()), [])

	def test_each_anchor_exists(self):
		from usa_compliance.custom_fields import get_custom_fields

		for doctype, fields in get_custom_fields().items():
			names = {f.fieldname for f in frappe.get_meta(doctype).fields} | {f["fieldname"] for f in fields}
			for field in fields:
				self.assertIn(field["insert_after"], names, f"{doctype}.{field['fieldname']}")
