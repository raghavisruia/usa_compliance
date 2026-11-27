# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""SL-01: the holder report of one state and year. Submit of a remittance report moves each item to
the unclaimed property liability on the date the property is abandoned by, and attaches the NAUPA II
file; cancel undoes the moves."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

from usa_compliance.us_state_and_local import naupa, unclaimed

ITEM_FIELDS = (
	"reference_doctype",
	"reference_name",
	"party_type",
	"party",
	"owner_name",
	"owner_address",
	"property_type",
	"last_activity_date",
	"dormant_on",
	"amount",
	"cheque_no",
)


class UnclaimedPropertyReport(Document):
	def validate(self):
		from usa_compliance.scope import applies

		if not applies(self.company, unclaimed.AREA):
			frappe.throw(
				_("Unclaimed property is for a US company with the State and local area turned on."),
				title=_("Unclaimed Property"),
			)
		if not 1 <= int(self.report_number or 0) <= 99:
			frappe.throw(_("The report number is from 1 to 99."), title=_("Unclaimed Property"))
		self.state = (self.state or "").upper()
		if self.state not in unclaimed.state_rules():
			frappe.msgprint(
				_("No stored rule of {0}: check its dormancy periods and due date at the state.").format(
					self.state
				),
				indicator="orange",
				title=_("Unclaimed Property"),
			)
		self.due_on = unclaimed.report_due(self.state, self.report_year)
		self.check_items()
		self.total = flt(sum(flt(i.amount) for i in self.items), 2)

	def check_items(self):
		"""Each item is property of this state that is presumed abandoned by the date, once."""
		found = {
			(p.reference_doctype, p.reference_name): p
			for p in unclaimed.properties(self.company, self.as_of_date, self.state)
		}
		seen = set()
		for item in self.items:
			key = (item.reference_doctype, item.reference_name)
			if key in seen:
				frappe.throw(
					_("Row {0}: {1} is in the report twice.").format(item.idx, item.reference_name),
					title=_("Unclaimed Property"),
				)
			seen.add(key)
			# Also at submit: the property may have changed after the save (cleared, allocated, or
			# moved to unclaimed property by another report)
			if key not in found or not found[key].reportable:
				frappe.throw(
					_("Row {0}: {1} is not property of {2} presumed abandoned by {3}.").format(
						item.idx, item.reference_name, self.state, frappe.format(self.as_of_date, "Date")
					),
					title=_("Unclaimed Property"),
				)
			# At submit, a property that changed after the save stops the submit: the user saw and
			# accepted the amounts of the save
			if self.docstatus == 1 and flt(item.amount, 2) != flt(found[key].amount, 2):
				frappe.throw(
					_("Row {0}: {1} is now {2}. Get the property again, then submit.").format(
						item.idx,
						item.reference_name,
						frappe.format(found[key].amount, {"fieldtype": "Currency"}),
					),
					title=_("Unclaimed Property"),
				)
			# The values of the item are those of the property, never those sent with the form; the
			# entry of an escheat is set only by the submit of a remittance report
			for field in ITEM_FIELDS[2:]:
				item.set(field, found[key].get(field))
			item.escheat_entry = None

	@frappe.whitelist(methods=["POST"])
	def get_items(self):
		"""Fill the items with the property presumed abandoned by the date."""
		self.check_permission("write")
		self.set("items", [])
		for p in unclaimed.properties(self.company, self.as_of_date, self.state):
			if p.reportable:
				self.append(
					"items",
					{field: p.get(field) for field in ITEM_FIELDS},
				)
		self.total = flt(sum(flt(i.amount) for i in self.items), 2)
		return self

	def before_submit(self):
		naupa.check_holder(self)

	def on_submit(self):
		if self.report_type == "Remittance":
			for item in self.items:
				item.db_set(
					"escheat_entry", unclaimed.escheat(self.company, item, self.as_of_date, self.name)
				)
		self.attach_file()

	def on_cancel(self):
		if self.report_type != "Remittance":
			return
		for item in self.items:
			unclaimed.undo_escheat(self.company, item)
			item.db_set("escheat_entry", None)

	def attach_file(self):
		content = naupa.build(self)
		name = f"{self.name}.txt"
		file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": name,
				"attached_to_doctype": self.doctype,
				"attached_to_name": self.name,
				"attached_to_field": "naupa_file",
				"is_private": 1,
				"content": content,
			}
		).insert(ignore_permissions=True)
		self.db_set("naupa_file", file.file_url)


@frappe.whitelist(methods=["GET"])
def get_due_diligence_letters(report: str) -> str:
	"""The letters to the owners of a report, one page each (SL-01)."""
	doc = frappe.get_doc("Unclaimed Property Report", report)
	doc.check_permission("read")
	# The template is a file of the app, not user input; the values are escaped in it
	return frappe.render_template(  # nosemgrep
		"usa_compliance/templates/unclaimed_property_letter.html",
		{"doc": doc, "today": getdate(doc.as_of_date)},
	)
