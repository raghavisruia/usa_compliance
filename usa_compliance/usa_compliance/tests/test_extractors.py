"""Each extractor reads its stored source sample and gives the facts of the source (MNT-03).

The stored source files are the samples: fixed files with a SHA-256 in the manifest. The tests read
the extractor output, not the shipped data files. Gate check 8 compares the output with the
shipped files byte for byte.
"""

import json
import os
import subprocess
import sys
import tempfile

from frappe.tests import UnitTestCase

from usa_compliance import sources
from usa_compliance.tests.utils import source

REPO = os.path.dirname(sources.APP_PATH)


def extract(source_id):
	"""Run scripts/extract/<source_id>.py into a temporary folder and return the rows it wrote."""
	with tempfile.TemporaryDirectory() as out:
		result = subprocess.run(
			[sys.executable, "-I", os.path.join(REPO, "scripts", "extract", f"{source_id}.py"), "--out", out],
			capture_output=True,
			text=True,
		)
		if result.returncode != 0:
			raise AssertionError(result.stderr)
		written = [os.path.join(root, f) for root, _d, files in os.walk(out) for f in files]
		with open(written[0]) as built:
			return json.load(built)["rows"]


class TestExtractors(UnitTestCase):
	@source("SRC-STL-04")
	def test_usps_state_codes(self):
		rows = {r["code"]: r for r in extract("SRC-STL-04")}
		self.assertEqual(rows["CO"]["name"], "Colorado")
		self.assertEqual(rows["AE"]["kind"], "military")
		self.assertEqual(sum(1 for r in rows.values() if r["in_app_list"]), 59)
		self.assertFalse(rows["PW"]["in_app_list"])

	@source("SRC-STL-05")
	def test_usps_zip_format(self):
		patterns = [r["pattern"] for r in extract("SRC-STL-05")]
		self.assertEqual(patterns, [r"^\d{5}$", r"^\d{5}-\d{4}$"])

	@source("SRC-IRS-92")
	def test_ein_prefixes(self):
		prefixes = {r["prefix"]: r["locations"] for r in extract("SRC-IRS-92")}
		self.assertIn("Andover", prefixes["10"])
		self.assertIn("Internet", prefixes["20"])
		self.assertNotIn("07", prefixes)

	@source("SRC-IRS-93")
	def test_itin_format(self):
		ranges = [(r["from"], r["to"]) for r in extract("SRC-IRS-93")]
		self.assertEqual(ranges, [(50, 65), (70, 88), (90, 92), (94, 99)])

	@source("SRC-ITR-01", "SRC-ITR-02", "SRC-ITR-03", "SRC-ITR-04")
	def test_tax_classifications(self):
		forms = {r["classification"]: r["return_form"] for r in extract("SRC-ITR-01")}
		self.assertEqual(forms["S corporation"], "Form 1120-S")
		self.assertEqual(forms["Sole proprietorship"], "Schedule C (Form 1040)")
