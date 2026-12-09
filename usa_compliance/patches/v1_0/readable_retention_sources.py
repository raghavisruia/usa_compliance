"""The source of a US Record Retention Rule row shows the readable name of its source, not its tag."""

import frappe

from usa_compliance.sources import source_name


def execute():
	for row in frappe.get_all(
		"US Record Retention Rule", filters={"source": ("like", "SRC-%")}, fields=["name", "source"]
	):
		frappe.db.set_value(
			"US Record Retention Rule", row.name, "source", source_name(row.source), update_modified=False
		)
