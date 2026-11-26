import os
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance import sources
from usa_compliance.tax_year import REMOVED_KEY, sync_shipped_values
from usa_compliance.tests.utils import clear_tax_year_values

FAKE_SHA = "ab" * 32
ENTRY = {
	"source_id": "SRC-IRS-01",
	"file": "data/sources/SRC-IRS-01/test.pdf",
	"url": "https://www.irs.gov/pub/irs-pdf/f1099nec.pdf",
	"title": "Test form",
	"revision": "Rev. 12-2026",
	"retrieved_on": "2026-11-26",
	"sha256": FAKE_SHA,
	"size": 10,
}
REGISTRY = [{"id": "SRC-IRS-01", "title": "Test form", "issuer": "Test issuer", "used_by": {"area": ["x"]}}]


def row(key, value, source="SRC-IRS-01 box 1", confirmed=True):
	return {
		"key": key,
		"tax_year": 2026,
		"value_type": "Currency",
		"value": value,
		"source": source,
		"confirmed": confirmed,
	}


class TestSources(IntegrationTestCase):
	def setUp(self):
		clear_tax_year_values("_test_shipped_a", "_test_shipped_b")
		frappe.defaults.clear_default(REMOVED_KEY)

	def test_sync_source_documents_is_idempotent(self):
		with (
			patch.object(sources, "load_manifest", return_value=[ENTRY]),
			patch.object(sources, "load_registry", return_value=REGISTRY),
		):
			sources.sync_source_documents()
			sources.sync_source_documents()
		name = f"SRC-IRS-01-{FAKE_SHA[:8]}"
		self.assertEqual(frappe.db.count("US Source Document", {"name": name}), 1)
		doc = frappe.get_doc("US Source Document", name)
		self.assertEqual(doc.issuer, "Test issuer")
		self.assertEqual(doc.sha256, FAKE_SHA)

	def test_shipped_value_links_its_source(self):
		data = {"rows": [row("_test_shipped_a", 2000), row("_test_shipped_b", 5, "SRC-IRS-02 box 2")]}
		with (
			patch.object(sources, "load_manifest", return_value=[ENTRY]),
			patch.object(sources, "load_registry", return_value=REGISTRY),
			patch.object(sources, "load_data", return_value=data),
		):
			sources.sync_source_documents()
			sync_shipped_values()
			sync_shipped_values()
		a = frappe.get_all("US Tax Year Value", {"key": "_test_shipped_a"}, ["*"])
		b = frappe.get_all("US Tax Year Value", {"key": "_test_shipped_b"}, ["*"])
		self.assertEqual(len(a), 1)
		self.assertEqual(a[0].source_document, f"SRC-IRS-01-{FAKE_SHA[:8]}")
		self.assertEqual(a[0].confirmed, 1)
		self.assertEqual(a[0].source_section, "box 1")
		self.assertEqual(b[0].confirmed, 0, "a source with no fetched file gives an unconfirmed row")
		self.assertTrue(b[0].notes)

	def test_user_edit_survives_sync(self):
		data = {"rows": [row("_test_shipped_a", 2000)]}
		with (
			patch.object(sources, "load_manifest", return_value=[]),
			patch.object(sources, "load_data", return_value=data),
		):
			sync_shipped_values()
			doc = frappe.get_last_doc("US Tax Year Value", {"key": "_test_shipped_a"})
			doc.value = "2100"
			doc.save()
			sync_shipped_values()
		self.assertEqual(frappe.parse_json(frappe.db.get_value("US Tax Year Value", doc.name, "value")), 2100)

	def test_dropped_shipped_row_is_removed(self):
		two = {"rows": [row("_test_shipped_a", 1), row("_test_shipped_b", 2)]}
		one = {"rows": two["rows"][:1]}
		with patch.object(sources, "load_manifest", return_value=[]):
			with patch.object(sources, "load_data", return_value=two):
				sync_shipped_values()
			with patch.object(sources, "load_data", return_value=one):
				sync_shipped_values()
		self.assertTrue(frappe.db.exists("US Tax Year Value", {"key": "_test_shipped_a"}))
		self.assertFalse(frappe.db.exists("US Tax Year Value", {"key": "_test_shipped_b"}))

	def test_user_deleted_row_stays_deleted(self):
		data = {"rows": [row("_test_shipped_a", 2000)]}
		with (
			patch.object(sources, "load_manifest", return_value=[]),
			patch.object(sources, "load_data", return_value=data),
		):
			sync_shipped_values()
			frappe.get_last_doc("US Tax Year Value", {"key": "_test_shipped_a"}).delete()
			sync_shipped_values()
		self.assertFalse(frappe.db.exists("US Tax Year Value", {"key": "_test_shipped_a"}))

	def test_user_row_shows_the_shipped_value(self):
		data = {"rows": [row("_test_shipped_a", 2000)]}
		with (
			patch.object(sources, "load_manifest", return_value=[]),
			patch.object(sources, "load_data", return_value=data),
		):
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

	def test_dropped_source_document_is_kept_as_superseded(self):
		"""A row of an older tax year keeps its source: the document stays, marked superseded."""
		with (
			patch.object(sources, "load_manifest", return_value=[ENTRY]),
			patch.object(sources, "load_registry", return_value=REGISTRY),
		):
			sources.sync_source_documents()
		with (
			patch.object(sources, "load_manifest", return_value=[]),
			patch.object(sources, "load_registry", return_value=REGISTRY),
		):
			sources.sync_source_documents()
		name = f"SRC-IRS-01-{FAKE_SHA[:8]}"
		self.assertEqual(frappe.db.get_value("US Source Document", name, "superseded"), 1)

	def test_row_can_name_its_source_file(self):
		"""MNT-06: a 2025 row cites the 2025 file, not the newest file of the source."""
		old = {
			**ENTRY,
			"file": "data/sources/SRC-IRS-01/2025.pdf",
			"sha256": "ef" * 32,
			"retrieved_on": "2025-11-01",
		}
		data = {"rows": [{**row("_test_shipped_a", 600), "tax_year": 2025, "source_file": old["file"]}]}
		with (
			patch.object(sources, "load_manifest", return_value=[ENTRY, old]),
			patch.object(sources, "load_registry", return_value=REGISTRY),
			patch.object(sources, "load_data", return_value=data),
		):
			sources.sync_source_documents()
			sync_shipped_values()
		cited = frappe.db.get_value("US Tax Year Value", {"key": "_test_shipped_a"}, "source_document")
		self.assertEqual(cited, f"SRC-IRS-01-{'ef' * 4}")
