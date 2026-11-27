# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""PP-02: the layout of a bank's Positive Pay check issue file. The presets come from the public
bank specifications (data/positive_pay_presets.json, SRC-BNK-11); a bank of owner step X1 gets its
template the same way."""

import frappe
from frappe import _
from frappe.model.document import Document

TITLE = "Positive Pay Template"


class PositivePayTemplate(Document):
	def validate(self):
		seen = set()
		for row in self.fields:
			if row.field in seen:
				frappe.throw(
					_("Row #{0}: {1} is in the fields twice.").format(row.idx, row.field), title=_(TITLE)
				)
			seen.add(row.field)
		# The bank matches a presented check by its account, number and amount (PP-01); the record
		# type tells the bank an issue from a void, without it a void reads as an issue
		for needed in ("account_number", "check_number", "amount", "issue_date", "record_type"):
			if needed not in seen:
				frappe.throw(_("A Positive Pay file needs the field {0}.").format(needed), title=_(TITLE))
		if not self.issue_code or not self.void_code or self.issue_code == self.void_code:
			frappe.throw(
				_(
					"Set an Issue Code and a Void Code that differ: the bank tells a void from an issue by them."
				),
				title=_(TITLE),
			)
		if self.layout == "Fixed width":
			self.validate_positions()

	def validate_positions(self):
		taken = set()
		for row in self.fields:
			if not row.start or not row.length or row.start < 1 or row.length < 1:
				frappe.throw(
					_("Row #{0}: a fixed-width field needs a start and a length.").format(row.idx),
					title=_(TITLE),
				)
			span = set(range(row.start, row.start + row.length))
			if span & taken:
				frappe.throw(
					_("Row #{0}: {1} overlaps another field.").format(row.idx, row.field), title=_(TITLE)
				)
			taken |= span


def make_presets():
	"""The presets of the public specifications, made once (an admin's edit stays)."""
	from usa_compliance.sources import load_data

	data = load_data("positive_pay_presets")["tables"]
	for preset in data["presets"]:
		existing = frappe.db.get_value(TITLE, {"preset": preset["preset"]}) or frappe.db.exists(
			TITLE, preset["title"]
		)
		if existing:
			# A value added to the presets later reaches a template made before it, once
			if preset.get("void_record_date") and not frappe.db.get_value(
				TITLE, existing, "void_record_date"
			):
				frappe.db.set_value(TITLE, existing, "void_record_date", preset["void_record_date"])
			for row in data["fields"]:
				if row["preset"] != preset["preset"] or not row.get("length"):
					continue
				for field in frappe.get_all(
					"Positive Pay Template Field",
					{"parent": existing, "parenttype": TITLE, "field": row["field"]},
					["name", "length"],
				):
					if not field.length:
						frappe.db.set_value(
							"Positive Pay Template Field", field.name, "length", row["length"]
						)
			continue
		doc = frappe.get_doc(
			{
				"doctype": TITLE,
				"template_name": preset["title"],
				"preset": preset["preset"],
				"source": preset["source"],
				**{
					k: preset[k]
					for k in (
						"bank",
						"layout",
						"delimiter",
						"header_row",
						"issue_code",
						"void_code",
						"date_format",
						"amount_format",
					)
				},
				"void_record_date": preset.get("void_record_date"),
				"fields": [
					{
						k: row[k]
						for k in ("field", "title", "start", "length", "align", "pad", "source")
						if row.get(k) is not None
					}
					for row in sorted(data["fields"], key=lambda r: r["idx"])
					if row["preset"] == preset["preset"]
				],
			}
		)
		doc.insert(ignore_permissions=True)
