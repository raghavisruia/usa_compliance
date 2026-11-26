"""Rule tests of spec section 13.2 that apply to the whole app."""

from frappe.tests import UnitTestCase

from usa_compliance.tests import rules


class TestRules(UnitTestCase):
	def test_no_yearly_literal(self):
		self.assertEqual(rules.all_yearly_literals(), [])

	def test_each_throw_has_a_title(self):
		self.assertEqual(rules.throws_without_title(), [])
		self.assertEqual(rules.js_throws_without_title(), [])

	def test_lint_finds_a_yearly_literal(self):
		self.assertEqual(
			rules._python_numbers("limit = 2_000\nrate = 0.24\nx = 7\n"), [(1, "2_000"), (2, "0.24")]
		)
		self.assertEqual(rules._js_numbers("let a = 600;\n// 600\nlet b = 1.5;"), [(1, "600")])

	def test_each_whitelisted_method_names_its_methods(self):
		self.assertEqual(rules.whitelist_problems(), [])

	def test_number_lint_reads_comma_groups(self):
		self.assertEqual([v for _l, v in rules._js_numbers("x = [600,2000]; y = 1,234;")], ["600", "2000"])
		self.assertEqual(rules._js_numbers('let a = "2,000";'), [(1, "2,000")])

	def test_js_throw_title_on_the_whole_call(self):
		text = 'frappe.throw(__("Missing title: X"));'
		self.assertNotIn("title", rules.call_text(text, text.index("(") + 1))
		ok = 'frappe.throw({\n message: "x",\n title: __("T"),\n});'
		self.assertIn("title:", rules.call_text(ok, ok.index("(") + 1))

	def test_pre_commit_never_changes_a_stored_source(self):
		"""L-007: a hook that trims whitespace would change a file that is checked byte for byte. The
		stored sources live in compliance-maintenance (DEC-063); the built citation file is checked."""
		import os

		config = os.path.join(rules.REPO, ".pre-commit-config.yaml")
		with open(config) as fh:
			first_line = fh.readline()
		self.assertIn("usa_compliance/data/source_citations", first_line)

	def test_custom_field_rule(self):
		fields = {"Supplier": [{"fieldname": "tax_id_x", "fieldtype": "Data"}]}
		problems = rules.custom_field_problems(fields)
		self.assertEqual(len(problems), 3)
