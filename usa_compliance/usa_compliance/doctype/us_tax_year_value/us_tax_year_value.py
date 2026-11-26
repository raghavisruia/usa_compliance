# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import json

import frappe
from frappe import _
from frappe.model.document import Document

from usa_compliance.value_rules import period_problem_code, value_problem_code


class USTaxYearValue(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		confirmed: DF.Check
		effective_from: DF.Date | None
		from_app: DF.Check
		jurisdiction: DF.Data | None
		key: DF.Data
		notes: DF.SmallText | None
		shipped_value: DF.SmallText | None
		source_id: DF.Data | None
		source_revision: DF.Data | None
		source_section: DF.Data | None
		source_title: DF.Data | None
		source_url: DF.Data | None
		tax_year: DF.Int
		unit: DF.Data | None
		value: DF.JSON
		value_type: DF.Literal["Currency", "Percent", "Integer", "Text", "Object"]
	# end: auto-generated types

	# Every field that the sync of shipped rows writes: a user change to any of them keeps the row.
	SYNCED_FIELDS = (
		"key",
		"jurisdiction",
		"tax_year",
		"effective_from",
		"value",
		"value_type",
		"unit",
		"source_id",
		"source_title",
		"source_revision",
		"source_url",
		"source_section",
		"confirmed",
		"notes",
	)

	def validate(self):
		self.validate_period()
		self.validate_value()
		self.validate_unique()
		if not self.flags.from_app_sync:
			self.keep_app_fields()
			self.keep_user_edit()

	def on_trash(self):
		"""A shipped row that a user deletes stays deleted on the next migrate."""
		if self.from_app and not frappe.flags.usa_compliance_sync:
			from usa_compliance.tax_year import remember_removed
			from usa_compliance.value_rules import row_identity

			remember_removed(row_identity(self))

	def keep_app_fields(self):
		"""Only the sync of shipped rows sets "Shipped by the App" and the shipped value."""
		before = self.get_doc_before_save()
		self.from_app = before.from_app if before else 0
		self.shipped_value = before.shipped_value if before else None

	def keep_user_edit(self):
		"""A row a user makes or edits is the user's: the app never overwrites it on migrate."""
		if self.is_new():
			self.from_app = 0
		elif self.from_app and any(self.has_value_changed(f) for f in self.SYNCED_FIELDS):
			self.from_app = 0

	def validate_period(self):
		if period_problem_code(self.tax_year, self.effective_from):
			frappe.throw(
				_("Set a Tax Year or an Effective From date. One of the two, not both."),
				title=_("US Tax Year Value"),
			)

	def validate_value(self):
		try:
			value = json.loads(self.value) if isinstance(self.value, str) else self.value
		except ValueError:
			if self.value_type == "Text":
				self.value = json.dumps(self.value)
				return
			frappe.throw(
				_("The Value is not valid JSON. Enter a number such as 2000, or a JSON object."),
				title=_("US Tax Year Value"),
			)
		problem = value_problem(self.value_type, value)
		if problem:
			frappe.throw(problem, title=_("US Tax Year Value"))

	def validate_unique(self):
		filters = {
			"key": self.key,
			"jurisdiction": self.jurisdiction or ("is", "not set"),
			"name": ("!=", self.name),
		}
		if self.tax_year:
			filters["tax_year"] = self.tax_year
		else:
			filters["effective_from"] = self.effective_from
		other = frappe.db.exists("US Tax Year Value", filters)
		if other:
			frappe.throw(
				_("The row {0} has the same key and period. Change that row instead.").format(
					frappe.get_desk_link("US Tax Year Value", other)
				),
				title=_("US Tax Year Value"),
			)


def value_problem(value_type: str, value) -> str | None:
	"""The message for a value that breaks the rule of its type (usa_compliance.value_rules)."""
	messages = {
		"not_a_number": _("A value of type {0} must be a number. Enter a number such as 2000.").format(
			_(value_type)
		),
		"not_whole": _("A value of type Integer must be a whole number."),
		"percent_range": _("A Percent is a number from 0 to 100. Enter 24 for 24%."),
		"negative_currency": _("A Currency value cannot be negative."),
		"not_text": _("A value of type Text must be a JSON string, in double quotes."),
		"not_object": _("A value of type Object must be a JSON object or list."),
		"unknown_type": _("Select a Value Type."),
	}
	code = value_problem_code(value_type, value)
	return messages[code] if code else None
