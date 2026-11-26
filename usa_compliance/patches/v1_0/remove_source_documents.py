"""DEC-063: a site keeps no source document. Each US Tax Year Value row gets the citation of its
source (ID, title, revision, URL) from the US Source Document it linked to, then the US Source
Document rows and DocType go. The old name form is "<SRC-ID>-<first 8 characters of the SHA-256>"."""

import frappe

from usa_compliance.sources import citation

OLD = "US Source Document"
VALUE = "US Tax Year Value"


def execute():
	if frappe.db.has_column(VALUE, "source_document"):
		copy_citations()
	if frappe.db.table_exists(OLD):
		frappe.db.delete(OLD)
	if frappe.db.exists("DocType", OLD):
		frappe.delete_doc("DocType", OLD, force=True, ignore_missing=True)


def copy_citations():
	documents = old_documents()
	rows = frappe.db.sql(
		"select name, source_document from `tabUS Tax Year Value` where ifnull(source_document, '') != ''",
		as_dict=True,
	)
	for row in rows:
		source_id = row.source_document.rsplit("-", 1)[0]
		cited = documents.get(row.source_document) or citation(source_id) or {}
		frappe.db.set_value(
			VALUE,
			row.name,
			{
				"source_id": source_id,
				"source_title": cited.get("title"),
				"source_revision": cited.get("revision"),
				"source_url": cited.get("url"),
			},
			update_modified=False,
		)


def old_documents() -> dict:
	"""The citation of each US Source Document row: it names the exact file a row cited."""
	if not frappe.db.table_exists(OLD):
		return {}
	rows = frappe.db.sql("select name, title, revision, url from `tabUS Source Document`", as_dict=True)
	return {row.name: row for row in rows}
