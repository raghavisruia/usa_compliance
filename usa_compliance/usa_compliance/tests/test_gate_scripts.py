"""The source check and the readiness check find each fault (spec 10.3, 20.2).

The fixture tags are split into two literals, so that the tag scan of the real app does not see them.

Each test builds a small package tree and a region folder of compliance-maintenance (DEC-063) in a
temporary folder with one fault, runs the script on them with --package and --region, and asserts
the problem line. The shipped data of the app is not read.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import yaml
from frappe.tests import UnitTestCase

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import build_citations
import maintenance_paths

SCHEMA = os.path.join(maintenance_paths.maintenance_root(), "schemas")
CODE_TAG = "# " + "SRC:"
TEST_TAG = "@" + "source"
EXTRACTOR = """import argparse, json, os
p = argparse.ArgumentParser(); p.add_argument("--out"); out = p.parse_args().out
os.makedirs(os.path.join(out, "data"), exist_ok=True)
with open(os.path.join(out, "data", "values.json"), "w") as fh:
    json.dump({"rows": [{"value": 1, "source": "SRC-TST-1 p.1"}]}, fh)
"""


class Tree:
	def __init__(self):
		self.root = tempfile.mkdtemp()
		self.pkg = os.path.join(self.root, "usa_compliance")
		self.region = os.path.join(self.root, "maintenance", "regions", "us")
		os.makedirs(os.path.join(self.region, "sources", "SRC-TST-1"))
		os.makedirs(os.path.join(self.pkg, "data"))
		shutil.copytree(SCHEMA, os.path.join(self.root, "maintenance", "schemas"))
		self.registry = [
			{
				"id": "SRC-TST-1",
				"title": "Test source",
				"issuer": "Test",
				"urls": ["https://www.irs.gov/test.pdf"],
				"access": "Free",
				"watch": {"method": "http_pdf", "frequency": "daily"},
				"extractor": "scripts/extract/SRC-TST-1.py",
				"used_by": {"data_files": ["data/values.json"], "code": ["logic.py"], "tests": ["T-1"]},
			}
		]
		self.write_source("sources/SRC-TST-1/form.pdf", b"form bytes")
		self.manifest = [self.manifest_row("sources/SRC-TST-1/form.pdf", b"form bytes")]
		self.write(
			"data/values.json", json.dumps({"rows": [{"value": 1, "source": "SRC-TST-1 p.1"}]}).encode()
		)
		self.write("data/tax_year_values.json", json.dumps({"rows": []}).encode())
		self.write("logic.py", f"x = 1  {CODE_TAG} SRC-TST-1 p.1\n".encode())
		self.write("tests/test_logic.py", f'{TEST_TAG}("SRC-TST-1")\ndef test(): pass\n'.encode())
		os.makedirs(os.path.join(self.root, "scripts", "extract"))
		with open(os.path.join(self.root, "scripts", "extract", "SRC-TST-1.py"), "w") as fh:
			fh.write(EXTRACTOR)
		self.save()

	def manifest_row(self, file, content):
		return {
			"source_id": "SRC-TST-1",
			"file": file,
			"url": "https://www.irs.gov/test.pdf",
			"revision": "Rev. 1",
			"retrieved_on": "2026-11-26",
			"sha256": hashlib.sha256(content).hexdigest(),
			"size": len(content),
		}

	def write(self, rel, content):
		path = os.path.join(self.pkg, rel)
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "wb") as fh:
			fh.write(content)

	def write_source(self, rel, content):
		"""A file of the region folder (relative to regions/us/)."""
		path = os.path.join(self.region, rel)
		os.makedirs(os.path.dirname(path), exist_ok=True)
		with open(path, "wb") as fh:
			fh.write(content)

	def save(self):
		self.write_source("manifest.json", json.dumps({"files": self.manifest}).encode())
		self.write_source("registry.yaml", yaml.safe_dump({"sources": self.registry}).encode())
		self.write("data/source_citations.json", build_citations.render(self.region).encode())

	def run(self, script, *args):
		result = subprocess.run(
			[
				sys.executable,
				os.path.join(REPO, "scripts", script),
				*args,
				"--package",
				self.pkg,
				"--region",
				self.region,
			],
			capture_output=True,
			text=True,
		)
		return result.returncode, result.stdout + result.stderr

	def cleanup(self):
		shutil.rmtree(self.root, ignore_errors=True)


class TestSourceCheck(UnitTestCase):
	def setUp(self):
		self.tree = Tree()

	def tearDown(self):
		self.tree.cleanup()

	def assertProblem(self, text):
		code, out = self.tree.run("check_sources.py")
		self.assertEqual(code, 1, out)
		self.assertIn(text, out)

	def test_clean_tree_passes(self):
		code, out = self.tree.run("check_sources.py")
		self.assertEqual(code, 0, out)

	def test_sha_mismatch(self):
		self.tree.write_source("sources/SRC-TST-1/form.pdf", b"changed")
		self.assertProblem("SHA-256 of sources/SRC-TST-1/form.pdf does not match")

	def test_unlisted_file(self):
		self.tree.write_source("sources/SRC-TST-1/extra.pdf", b"x")
		self.assertProblem("sources/SRC-TST-1/extra.pdf: no manifest row")

	def test_row_without_tag(self):
		self.tree.write("data/values.json", json.dumps({"rows": [{"value": 1}]}).encode())
		self.assertProblem("no source tag")

	def test_value_outside_rows(self):
		self.tree.write("data/values.json", json.dumps({"rows": [], "threshold": 600}).encode())
		self.assertProblem("keys with no source tag: threshold")

	def test_unknown_data_shape(self):
		self.tree.write("data/values.json", json.dumps({"values": [1]}).encode())
		self.assertProblem("a data file needs `rows`")

	def test_unfetched_confirmed_value(self):
		row = {"key": "k", "tax_year": 2026, "value": 1, "source": "SRC-TST-2 x", "confirmed": True}
		self.tree.registry.append({**self.tree.registry[0], "id": "SRC-TST-2"})
		self.tree.save()
		self.tree.write("data/tax_year_values.json", json.dumps({"rows": [row]}).encode())
		self.assertProblem("needs confirmed false and a note")

	def test_file_outside_its_folder(self):
		self.tree.manifest[0]["file"] = "data/values.json"
		self.tree.save()
		self.assertProblem("is not under sources/SRC-TST-1/")

	def test_bad_shipped_tax_year_row(self):
		rows = [
			{
				"key": "k",
				"tax_year": 2026,
				"effective_from": "2026-01-01",
				"value_type": "Currency",
				"value": 1,
				"source": "SRC-TST-1 x",
				"confirmed": True,
			},
			{
				"key": "p",
				"tax_year": 2026,
				"value_type": "Percent",
				"value": 124,
				"source": "SRC-TST-1 x",
				"confirmed": True,
			},
			{
				"key": "d",
				"tax_year": 2026,
				"value_type": "Currency",
				"value": 1,
				"source": "SRC-TST-1 x",
				"confirmed": True,
			},
			{
				"key": "d",
				"tax_year": 2026,
				"value_type": "Currency",
				"value": 2,
				"source": "SRC-TST-1 x",
				"confirmed": True,
			},
		]
		self.tree.write("data/tax_year_values.json", json.dumps({"rows": rows}).encode())
		code, out = self.tree.run("check_sources.py")
		self.assertEqual(code, 1, out)
		self.assertIn("one_period", out)
		self.assertIn("percent_range", out)
		self.assertIn("the same key and period is in the file twice", out)

	def test_row_period_format_and_source_file(self):
		rows = [
			{
				"key": "y",
				"tax_year": "2026",
				"value_type": "Currency",
				"value": 1,
				"source": "SRC-TST-1 x",
				"confirmed": True,
			},
			{
				"key": "e",
				"effective_from": "2026-1-1",
				"value_type": "Currency",
				"value": 1,
				"source": "SRC-TST-1 x",
				"confirmed": True,
			},
			{
				"key": "f",
				"tax_year": 2026,
				"value_type": "Currency",
				"value": 1,
				"source": "SRC-TST-1 x",
				"confirmed": True,
				"source_file": "sources/SRC-TST-1/typo.pdf",
			},
		]
		self.tree.write("data/tax_year_values.json", json.dumps({"rows": rows}).encode())
		code, out = self.tree.run("check_sources.py")
		self.assertEqual(code, 1, out)
		self.assertIn("tax_year_not_integer", out)
		self.assertIn("date_not_iso", out)
		self.assertIn("source_file sources/SRC-TST-1/typo.pdf is not a manifest file", out)

	def test_unstored_file_needs_an_excerpt(self):
		self.tree.manifest.append(
			{**self.tree.manifest_row("sources/SRC-TST-1/big.pdf", b"big"), "stored": False}
		)
		self.tree.save()
		self.assertProblem("is not stored and has no stored excerpt")

	def test_citations_must_be_current(self):
		"""DEC-063: data/source_citations.json is the build of the region's registry and manifest."""
		self.tree.manifest[0]["revision"] = "Rev. 2"
		self.tree.write_source("manifest.json", json.dumps({"files": self.tree.manifest}).encode())
		self.assertProblem("data/source_citations.json: not current")

	def test_citation_rows_need_no_source_tag(self):
		with open(os.path.join(self.tree.pkg, "data", "source_citations.json")) as fh:
			rows = json.load(fh)["rows"]
		self.assertEqual([(r["source_id"], r["revision"]) for r in rows], [("SRC-TST-1", "Rev. 1")])
		code, out = self.tree.run("check_sources.py")
		self.assertEqual(code, 0, out)


class TestReadinessCheck(UnitTestCase):
	def setUp(self):
		self.tree = Tree()

	def tearDown(self):
		self.tree.cleanup()

	def assertProblem(self, text):
		code, out = self.tree.run("check_readiness.py", "SRC-TST-1", "--no-lint")
		self.assertEqual(code, 1, out)
		self.assertIn(text, out)

	def test_clean_tree_passes(self):
		code, out = self.tree.run("check_readiness.py", "SRC-TST-1", "--no-lint")
		self.assertEqual(code, 0, out)

	def test_used_by_must_name_the_tagged_file(self):
		self.tree.registry[0]["used_by"]["code"] = []
		self.tree.save()
		self.assertProblem("logic.py carries the tag, but used_by does not name it")

	def test_tagged_source_needs_a_test(self):
		self.tree.write("tests/test_logic.py", b"def test(): pass\n")
		self.assertProblem(f'no test carries {TEST_TAG}("SRC-TST-1")')

	def test_unknown_source_in_a_tag(self):
		self.tree.write("other.py", f"y = 2  {CODE_TAG} SRC-TST-9 p.2\n".encode())
		self.assertProblem("SRC-TST-9: a tag names this source, but it is not in registry.yaml")

	def test_extractor_output_must_match(self):
		self.tree.write(
			"data/values.json", json.dumps({"rows": [{"value": 2, "source": "SRC-TST-1 p.1"}]}).encode()
		)
		self.assertProblem("extractor output differs from data/values.json")

	def test_extractor_reads_the_region_sources(self):
		"""DEC-063: the extractor reads the stored sources of the region from its temporary copy."""
		with open(os.path.join(self.tree.root, "scripts", "extract", "SRC-TST-1.py"), "w") as fh:
			fh.write(
				"import argparse, json, os\n"
				"p = argparse.ArgumentParser(); p.add_argument('--out'); out = p.parse_args().out\n"
				"src = os.path.join(os.environ['COMPLIANCE_MAINTENANCE_PATH'], 'regions', 'us', 'sources')\n"
				"value = len(open(os.path.join(src, 'SRC-TST-1', 'form.pdf'), 'rb').read())\n"
				"os.makedirs(os.path.join(out, 'data'), exist_ok=True)\n"
				"with open(os.path.join(out, 'data', 'values.json'), 'w') as fh:\n"
				"    json.dump({'rows': [{'value': value, 'source': 'SRC-TST-1 p.1'}]}, fh)\n"
			)
		self.tree.write(
			"data/values.json", json.dumps({"rows": [{"value": 10, "source": "SRC-TST-1 p.1"}]}).encode()
		)
		code, out = self.tree.run("check_readiness.py", "SRC-TST-1", "--no-lint")
		self.assertEqual(code, 0, out)

	def test_hand_kept_file_needs_no_extractor_output(self):
		"""DEC-019: an extractor's source may also tag a row of the hand-kept tax_year_values.json."""
		self.tree.write(
			"data/tax_year_values.json",
			json.dumps({"extractor": None, "rows": [{"key": "k", "source": "SRC-TST-1 p.1"}]}).encode(),
		)
		self.tree.registry[0]["used_by"]["data_files"].append("data/tax_year_values.json")
		self.tree.save()
		code, out = self.tree.run("check_readiness.py", "SRC-TST-1", "--no-lint")
		self.assertEqual(code, 0, out)

	def test_golden_file_needs_a_sidecar(self):
		self.tree.write("tests/golden/2026/file.txt", b"golden")
		self.assertProblem("no build-method sidecar")

	def test_tagged_data_needs_an_extractor(self):
		self.tree.registry[0]["extractor"] = ""
		self.tree.save()
		self.assertProblem("data/values.json: tagged rows, but no extractor of the registry builds the file")

	def test_bad_registry_url(self):
		self.tree.registry[0]["urls"] = ["not a uri"]
		self.tree.save()
		self.assertProblem("not a uri is not an https URL")

	def test_duplicate_registry_id(self):
		self.tree.registry.append(dict(self.tree.registry[0]))
		self.tree.save()
		self.assertProblem("the ID is in the registry twice")

	def test_invalid_registry_entry(self):
		del self.tree.registry[0]["watch"]
		self.tree.save()
		self.assertProblem("'watch' is a required property")


class TestCoreTestRules(UnitTestCase):
	"""Gate check 2: an existing core test never changes; each changed core file is covered."""

	def rules(self):
		sys.path.insert(0, os.path.join(REPO, "scripts"))
		import core_tests

		return core_tests

	OLD = "class T:\n\tdef test_a(self):\n\t\tassert 1 == 1\n"

	def test_a_new_test_is_allowed(self):
		new = self.OLD + "\tdef test_b(self):\n\t\tassert 2 == 2\n"
		self.assertEqual(self.rules().changed_definitions(self.OLD, new), [])

	def test_a_changed_or_weakened_test_is_refused(self):
		weakened = "class T:\n\tdef test_a(self):\n\t\treturn\n\t\tassert 1 == 1\n"
		self.assertEqual(self.rules().changed_definitions(self.OLD, weakened), ["T.test_a"])
		self.assertEqual(
			self.rules().changed_definitions(self.OLD, "class T:\n\tpass\n"), ["T (class header)", "T.test_a"]
		)

	def test_a_changed_module_statement_is_refused(self):
		old = "EXPECTED = 100\n" + self.OLD
		self.assertEqual(
			self.rules().changed_definitions(old, "EXPECTED = f()\n" + self.OLD),
			["a top-level statement", "an added top-level statement"],
		)

	def test_a_changed_class_base_is_refused(self):
		old = "class T(TestCase):\n\tdef test_a(self):\n\t\tassert 1 == 1\n"
		new = "class T(object):\n\tdef test_a(self):\n\t\tassert 1 == 1\n"
		self.assertEqual(self.rules().changed_definitions(old, new), ["T (class header)"])

	def test_an_added_line_that_overwrites_a_test_is_refused(self):
		new = self.OLD + "T.test_a = lambda self: None\n"
		self.assertEqual(self.rules().changed_definitions(self.OLD, new), ["an added top-level statement"])
		self.assertEqual(self.rules().changed_definitions(self.OLD, "import os\n" + self.OLD), [])
		problems = self.rules().test_file_problems(
			["M\tapp/tests/helpers.py", "M\tapp/x/test_records.json"], lambda p: self.OLD, lambda p: self.OLD
		)
		self.assertEqual(problems, ["app/x/test_records.json: changed (test data)"])

	def test_a_renamed_or_deleted_test_file_is_refused(self):
		problems = self.rules().test_file_problems(
			["R095\tapp/tests/test_x.py\tapp/tests/test_y.py", "D\tapp/tests/test_z.py"], str, str
		)
		self.assertEqual(
			problems, ["app/tests/test_x.py: renamed to app/tests/test_y.py", "app/tests/test_z.py: deleted"]
		)

	def test_retired_tests_need_a_core_change_in_the_reason(self):
		rules = self.rules()
		status = ["D\tapp/tests/test_old.py", "D\tapp/tests/test_other.py"]
		problems = rules.test_file_problems(
			status,
			str,
			str,
			{"app/tests/test_old.py": "C12 moves the report", "app/tests/test_other.py": "cleanup"},
		)
		self.assertEqual(
			problems, ["app/tests/test_other.py: retired, but the reason names no spec core change (C<n>)"]
		)

	def test_each_changed_file_needs_a_covering_module(self):
		rules = self.rules()
		problems = rules.uncovered_files(
			["app/a.py", "app/b.js", "app/tests/test_a.py"], {"app/a.py": ["m"]}, ["m"]
		)
		self.assertEqual(problems, ["app/b.js: no test module covers it (add it to `covers`)"])

	def test_front_end_code_needs_a_ui_screen(self):
		rules = self.rules()
		problems = rules.uncovered_files(
			["app/a.js", "app/b.css", "app/c.js"],
			{"app/a.js": ["m"], "app/b.css": ["ui:home"], "app/c.js": ["ui:other"]},
			["m"],
			["home"],
		)
		self.assertEqual(
			problems,
			[
				"app/a.js: front-end code needs a UI screen that runs it (`ui:<screen>`)",
				"app/c.js: its covering UI screen is not in the ui list of the phase",
			],
		)


class TestSwitchOffRules(UnitTestCase):
	"""New code in a core test file may not stop a base test from running."""

	OLD = "from x import TestCase\nclass T(TestCase):\n\tdef test_a(self):\n\t\tassert f() == 1\n\ndef f():\n\treturn 1\n"

	def problems(self, new):
		sys.path.insert(0, os.path.join(REPO, "scripts"))
		import core_tests

		return core_tests.switch_off_problems(self.OLD, new)

	def test_a_class_defined_twice(self):
		new = self.OLD + "class T(TestCase):\n\tdef test_b(self):\n\t\tpass\n"
		self.assertEqual(self.problems(new), ["T is defined twice"])

	def test_a_new_setup_or_run(self):
		for method in ("setUp", "run", "tearDownClass"):
			new = self.OLD.replace("\tdef test_a", f"\tdef {method}(self):\n\t\tpass\n\tdef test_a")
			self.assertEqual(self.problems(new), [f"new T.{method}"])

	def test_a_new_override_on_a_base_class(self):
		new = self.OLD.replace(
			"\tdef test_a",
			"\tdef assertEqual(self, *a):\n\t\tpass\n\tdef _helper(self):\n\t\tpass\n\tdef test_a",
		)
		self.assertEqual(self.problems(new), ["new T.assertEqual"])

	def test_a_new_module_hook(self):
		for name in ("load_tests", "setUpModule"):
			self.assertEqual(self.problems(self.OLD + f"def {name}(*a):\n\tpass\n"), [f"new {name}"])

	def test_an_import_that_binds_a_name_again(self):
		self.assertEqual(
			self.problems("from os import getpid as f\n" + self.OLD),
			["f is defined twice", "an import binds f again"],
		)

	def test_new_tests_and_imports_are_allowed(self):
		new = "import json\n" + self.OLD + "class U(TestCase):\n\tdef test_c(self):\n\t\tpass\n"
		self.assertEqual(self.problems(new), [])

	def test_base_test_ids(self):
		sys.path.insert(0, os.path.join(REPO, "scripts"))
		import core_tests

		self.assertEqual(core_tests.base_test_ids(self.OLD), {"T.test_a"})


class TestGoldenAndDataRules(UnitTestCase):
	def test_provisional_golden_file_names_its_step(self):
		sys.path.insert(0, os.path.join(REPO, "scripts"))
		from gate_tests import provisional_step

		with tempfile.TemporaryDirectory() as folder:
			path = os.path.join(folder, "file.txt")
			cases = [
				("Source: x\nMethod: y\n", None),
				("PROVISIONAL\nStep: X1\n", "X1"),
				("PROVISIONAL\n", ""),
			]
			for text, expected in cases:
				with open(path + ".source.md", "w") as fh:
					fh.write(text)
				self.assertEqual(provisional_step(path), expected)

	def test_non_json_data_file_is_refused(self):
		tree = Tree()
		try:
			tree.write("data/terms.csv", b"a,b\n")
			code, out = tree.run("check_sources.py")
			self.assertEqual(code, 1, out)
			self.assertIn("data/terms.csv: a data file is JSON", out)
		finally:
			tree.cleanup()


class TestJunitParse(UnitTestCase):
	"""Frappe writes one junit document for each test category into the same file."""

	def test_two_documents_in_one_file(self):
		sys.path.insert(0, os.path.join(REPO, "scripts"))
		from gate_tests import parse_junit

		unit = (
			'<?xml version="1.0" encoding="UTF-8"?><testsuites><testsuite name="u" tests="1" failures="0"'
			' errors="0" skipped="0"><testcase classname="m.TestUnit" name="test_a"/></testsuite></testsuites>'
		)
		integration = (
			'<?xml version="1.0" encoding="UTF-8"?><testsuites><testsuite name="i" tests="2" failures="1"'
			' errors="0" skipped="0"><testcase classname="m.TestInt" name="test_b"/>'
			'<testcase classname="m.TestInt" name="test_c"><failure message="x"/></testcase></testsuite></testsuites>'
		)
		counts, failing, passed, _skipped = parse_junit(unit + "\n" + integration)
		self.assertEqual((counts["tests"], counts["failures"]), (3, 1))
		self.assertEqual(passed, {"TestUnit.test_a", "TestInt.test_b"})
		self.assertEqual(failing, {"TestInt.test_c"})


class TestRound7Rules(UnitTestCase):
	def scripts(self):
		sys.path.insert(0, os.path.join(REPO, "scripts"))

	def test_merged_import_line_is_not_a_change(self):
		self.scripts()
		import core_tests

		old = "from x import a\nclass T:\n\tdef test_a(self):\n\t\tassert a\n"
		merged = old.replace("from x import a", "from x import a, b")
		self.assertEqual(core_tests.changed_definitions(old, merged), [])
		rebound = old.replace("from x import a", "from y import a")
		self.assertEqual(core_tests.changed_definitions(old, rebound), ["the import of a"])

	def test_unittest_hooks_are_refused(self):
		self.scripts()
		import core_tests

		old = "class T:\n\tdef test_a(self):\n\t\tpass\n"
		new = "class T:\n\tdef _callTestMethod(self, m):\n\t\tpass\n\tdef test_a(self):\n\t\tpass\n"
		self.assertEqual(core_tests.switch_off_problems(old, new), ["new T._callTestMethod"])

	def test_junit_output_with_xml_inside_cdata(self):
		self.scripts()
		from gate_tests import parse_junit

		doc = (
			'<?xml version="1.0" encoding="UTF-8"?>\n<testsuites><testsuite name="u" tests="1" failures="0"'
			' errors="0" skipped="0"><testcase classname="m.T" name="test_a"><system-out><![CDATA['
			'<?xml version="1.0"?><Document/>]]></system-out></testcase></testsuite></testsuites>'
		)
		counts, _failing, passed, _skipped = parse_junit(doc + "\n" + doc.replace("test_a", "test_b"))
		self.assertEqual(counts["tests"], 2)
		self.assertEqual(passed, {"T.test_a", "T.test_b"})

	def test_changed_paths_include_deletions_and_skip_empty_init(self):
		self.scripts()
		from gate_tests import core_changed_paths

		with tempfile.TemporaryDirectory() as repo:

			def git(*args):
				subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

			git("init", "-q")
			git("config", "user.email", "test@example.com")
			git("config", "user.name", "Test")
			for name, text in (("a.py", "x = 1\n"), ("gone.json", "{}"), ("pkg/__init__.py", "")):
				os.makedirs(os.path.dirname(os.path.join(repo, name)) or repo, exist_ok=True)
				with open(os.path.join(repo, name), "w") as fh:
					fh.write(text)
			git("add", ".")
			git("commit", "-q", "-m", "base")
			git("tag", "base")
			os.remove(os.path.join(repo, "gone.json"))
			with open(os.path.join(repo, "a.py"), "w") as fh:
				fh.write("x = 2\n")
			with open(os.path.join(repo, "pkg", "new.csv"), "w") as fh:
				fh.write("a\n")
			with open(os.path.join(repo, "pkg", "__init__.py"), "w") as fh:
				fh.write("\n")
			self.assertEqual(core_changed_paths(repo, "base"), ["a.py", "gone.json", "pkg/new.csv"])

	def test_extractor_cannot_read_the_shipped_data(self):
		tree = Tree()
		try:
			with open(os.path.join(tree.root, "scripts", "extract", "SRC-TST-1.py"), "w") as fh:
				fh.write(
					"import argparse, os, shutil\n"
					"p = argparse.ArgumentParser(); p.add_argument('--out'); out = p.parse_args().out\n"
					"here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
					"os.makedirs(os.path.join(out, 'data'), exist_ok=True)\n"
					"shutil.copy(os.path.join(here, 'usa_compliance', 'data', 'values.json'), os.path.join(out, 'data'))\n"
				)
			code, out = tree.run("check_readiness.py", "SRC-TST-1", "--no-lint")
			self.assertEqual(code, 1, out)
			self.assertIn("SRC-TST-1: extractor failed", out)
		finally:
			tree.cleanup()
