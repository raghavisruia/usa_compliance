import os
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance import sources
from usa_compliance.tax_year import REMOVED_KEY, get_value, sync_shipped_values
from usa_compliance.tests.utils import clear_tax_year_values

FAKE_SHA = "ab" * 32
CITATION = {
	"source_id": "SRC-IRS-01",
	"title": "Test form",
	"issuer": "Test issuer",
	"revision": "Rev. 12-2026",
	"url": "https://www.irs.gov/pub/irs-pdf/f1099nec.pdf",
	"sha256": FAKE_SHA,
	"retrieved_on": "2026-11-26",
	"superseded": False,
}


def row(key, value, source="SRC-IRS-01 box 1", confirmed=True):
	return {
		"key": key,
		"tax_year": 2026,
		"value_type": "Currency",
		"value": value,
		"source": source,
		"confirmed": confirmed,
	}


def own_data(values, citations=()):
	"""Patch the shipped data: the tax year values and the citations of this test."""
	files = {"tax_year_values": values, "source_citations": {"rows": list(citations)}}
	return patch.object(sources, "load_data", side_effect=lambda name: files[name])


class TestSources(IntegrationTestCase):
	def setUp(self):
		clear_tax_year_values("_test_shipped_a", "_test_shipped_b")
		frappe.defaults.clear_default(REMOVED_KEY)

	def test_citation_of_a_shipped_source(self):
		"""DEC-063: the site reads each citation from data/source_citations.json, not from a source file."""
		cited = sources.citation("SRC-IRS-01")
		self.assertEqual(cited["source_id"], "SRC-IRS-01")
		self.assertTrue(cited["url"].startswith("https://"))
		self.assertEqual(len(cited["sha256"]), 64)
		self.assertIsNone(sources.citation("SRC-NONE-0"))
		with own_data({"rows": []}, [CITATION]):
			self.assertEqual(sources.citation("SRC-IRS-01")["issuer"], "Test issuer")

	def test_site_keeps_no_source_file(self):
		"""DEC-063: the package ships no source file, manifest or registry."""
		self.assertFalse(os.path.exists(os.path.join(sources.DATA_PATH, "sources")))
		self.assertFalse(frappe.db.exists("DocType", "US Source Document"))

	def test_shipped_value_carries_its_citation(self):
		data = {"rows": [row("_test_shipped_a", 2000), row("_test_shipped_b", 5, "SRC-IRS-02 box 2")]}
		with own_data(data, [CITATION]):
			sync_shipped_values()
			sync_shipped_values()
		a = frappe.get_all("US Tax Year Value", {"key": "_test_shipped_a"}, ["*"])
		b = frappe.get_all("US Tax Year Value", {"key": "_test_shipped_b"}, ["*"])
		self.assertEqual(len(a), 1)
		self.assertEqual(
			(a[0].source_id, a[0].source_title, a[0].source_revision, a[0].source_url),
			("SRC-IRS-01", "Test form", "Rev. 12-2026", CITATION["url"]),
		)
		self.assertEqual(a[0].confirmed, 1)
		self.assertEqual(a[0].source_section, "box 1")
		self.assertEqual(b[0].source_id, "SRC-IRS-02")
		self.assertEqual(b[0].confirmed, 0, "a source with no fetched file gives an unconfirmed row")
		self.assertTrue(b[0].notes)
		value = get_value("_test_shipped_a", "2026-06-30")
		self.assertEqual((value.source_id, value.source_url), ("SRC-IRS-01", CITATION["url"]))

	def test_user_edit_survives_sync(self):
		data = {"rows": [row("_test_shipped_a", 2000)]}
		with own_data(data):
			sync_shipped_values()
			doc = frappe.get_last_doc("US Tax Year Value", {"key": "_test_shipped_a"})
			doc.value = "2100"
			doc.save()
			sync_shipped_values()
		self.assertEqual(frappe.parse_json(frappe.db.get_value("US Tax Year Value", doc.name, "value")), 2100)

	def test_dropped_shipped_row_is_removed(self):
		two = {"rows": [row("_test_shipped_a", 1), row("_test_shipped_b", 2)]}
		one = {"rows": two["rows"][:1]}
		with own_data(two):
			sync_shipped_values()
		with own_data(one):
			sync_shipped_values()
		self.assertTrue(frappe.db.exists("US Tax Year Value", {"key": "_test_shipped_a"}))
		self.assertFalse(frappe.db.exists("US Tax Year Value", {"key": "_test_shipped_b"}))

	def test_user_deleted_row_stays_deleted(self):
		data = {"rows": [row("_test_shipped_a", 2000)]}
		with own_data(data):
			sync_shipped_values()
			frappe.get_last_doc("US Tax Year Value", {"key": "_test_shipped_a"}).delete()
			sync_shipped_values()
		self.assertFalse(frappe.db.exists("US Tax Year Value", {"key": "_test_shipped_a"}))

	def test_user_row_shows_the_shipped_value(self):
		data = {"rows": [row("_test_shipped_a", 2000)]}
		with own_data(data):
			sync_shipped_values()
			doc = frappe.get_last_doc("US Tax Year Value", {"key": "_test_shipped_a"})
			doc.value = "2100"
			doc.save()
			sync_shipped_values()
		self.assertEqual(frappe.db.get_value("US Tax Year Value", doc.name, "shipped_value"), "2000")

	def test_read_outside_the_package_is_refused(self):
		self.assertRaises(ValueError, sources.read_app_file, "/etc/hosts")
		self.assertRaises(
			ValueError, sources.read_app_file, os.path.join(sources.APP_PATH, "..", "README.md")
		)

	def test_citation_changes_with_a_new_revision(self):
		"""A new fetched file of a source: the next sync cites its revision on the shipped row."""
		data = {"rows": [row("_test_shipped_a", 600)]}
		with own_data(data, [CITATION]):
			sync_shipped_values()
		newer = {**CITATION, "revision": "Rev. 1-2027", "sha256": "ef" * 32}
		with own_data(data, [newer]):
			sync_shipped_values()
		cited = frappe.db.get_value("US Tax Year Value", {"key": "_test_shipped_a"}, "source_revision")
		self.assertEqual(cited, "Rev. 1-2027")

	def test_row_can_name_its_source_file(self):
		"""MNT-06: a 2025 row cites the 2025 file, not the newest file of the source."""
		old = {
			"file": "sources/SRC-IRS-01/2025.pdf",
			"title": "Test form (2025)",
			"revision": "Rev. 1-2025",
			"url": "https://www.irs.gov/pub/irs-prior/f1099nec--2025.pdf",
			"sha256": "ef" * 32,
			"retrieved_on": "2025-11-01",
		}
		with_files = {**CITATION, "files": [old]}
		data = {"rows": [{**row("_test_shipped_a", 600), "tax_year": 2025, "source_file": old["file"]}]}
		with own_data(data, [with_files]):
			sync_shipped_values()
			self.assertNotIn("files", sources.citation("SRC-IRS-01"))
			self.assertIsNone(sources.citation("SRC-IRS-01", "sources/SRC-IRS-01/none.pdf"))
		cited = frappe.db.get_value(
			"US Tax Year Value", {"key": "_test_shipped_a"}, ["source_revision", "source_url"], as_dict=True
		)
		self.assertEqual((cited.source_revision, cited.source_url), ("Rev. 1-2025", old["url"]))

	def test_patch_copies_the_old_citation(self):
		"""DEC-063 patch: a row that linked a US Source Document gets the citation of its source."""
		if not frappe.db.has_column("US Tax Year Value", "source_document"):
			self.skipTest("the site has no source_document column (a new site)")
		from usa_compliance.patches.v1_0 import remove_source_documents

		doc = frappe.get_doc(
			{
				"doctype": "US Tax Year Value",
				"key": "_test_shipped_a",
				"tax_year": 2026,
				"value_type": "Currency",
				"value": "600",
			}
		).insert(ignore_permissions=True)
		frappe.db.sql(
			"update `tabUS Tax Year Value` set source_document=%s where name=%s",
			(f"SRC-IRS-01-{FAKE_SHA[:8]}", doc.name),
		)
		with patch.object(remove_source_documents, "citation", return_value=CITATION):
			remove_source_documents.execute()
		cited = frappe.db.get_value(
			"US Tax Year Value", doc.name, ["source_id", "source_title", "source_url"], as_dict=True
		)
		self.assertEqual(
			(cited.source_id, cited.source_title, cited.source_url),
			("SRC-IRS-01", "Test form", CITATION["url"]),
		)
		self.assertFalse(frappe.db.exists("DocType", "US Source Document"))
