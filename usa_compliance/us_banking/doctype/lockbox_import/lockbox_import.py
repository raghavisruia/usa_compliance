# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt
"""BNK-06: lockbox files. The bank receives customer checks at its lockbox and sends a file of them;
each line names the payer, the check number, the amount and the remittance text. Match finds the
open Sales Invoices of the company that the remittance text names; a line matches when they belong
to one customer and their outstanding amounts add up to the check. Other lines wait for review: a
user sets the customer and matches again, or posts the line by hand. Post makes one Payment Entry
(Receive) into the bank ledger for each matched line.

The file is a CSV with the columns Payer, Check Number, Amount and Remittance. The layouts of the
lockbox files of each bank wait for owner step X1 (BLOCKED:X1), as for Positive Pay.
"""

import csv
import hashlib
import io
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from usa_compliance.scope import applies

TITLE = "Lockbox Import"
# The fields of a line that the file and the server set
SERVER_LINE_FIELDS = (
	"payer",
	"check_number",
	"amount",
	"remittance",
	"matched_invoices",
	"status",
	"note",
	"payment_entry",
)
COLUMNS = {"payer": "Payer", "check_number": "Check Number", "amount": "Amount", "remittance": "Remittance"}


class LockboxImport(Document):
	def validate(self):
		bank = frappe.db.get_value(
			"Bank Account", self.bank_account, ["is_company_account", "company"], as_dict=True
		)
		if not bank or not bank.is_company_account or not applies(bank.company, "ach"):
			frappe.throw(
				_("A lockbox file is for a company bank account of a US company with ACH turned on."),
				title=_(TITLE),
			)
		if self.is_new():
			self.status = "Draft"
			if not self.flags.from_server:
				# The lines come from the file only (Read and match), never from the client
				self.set("lines", [])
				self.sha256 = None
		before = None if self.is_new() else self.get_doc_before_save()
		if before and before.lines and (before.file != self.file or before.bank_account != self.bank_account):
			frappe.throw(
				_("A lockbox file that was read keeps its file and its bank account."), title=_(TITLE)
			)
		if before and not self.flags.from_server:
			self.keep_lines_as_read(before)
		self.count_lines()

	def keep_lines_as_read(self, before):
		"""The lines are the file as it was read, and their match and posting are the server's: a
		user sets only the customer of a line to review. No line is added or removed."""
		current = {row.name: row for row in self.lines}
		if set(current) != {row.name for row in before.lines}:
			frappe.throw(_("The lines of a lockbox file are not added or removed by hand."), title=_(TITLE))
		for old in before.lines:
			row = current[old.name]
			customer = row.customer
			for field in SERVER_LINE_FIELDS:
				row.set(field, old.get(field))
			if old.status == "Posted":
				row.customer = old.customer
			elif customer != old.customer:
				# Another customer: the line is matched again
				row.status, row.matched_invoices = "Review", None
				row.note = _("The customer changed: match the line again.")

	def count_lines(self):
		self.lines_matched = sum(1 for row in self.lines if row.status == "Matched")
		self.lines_to_review = sum(1 for row in self.lines if row.status == "Review")
		self.lines_posted = sum(1 for row in self.lines if row.status == "Posted")
		if self.lines:
			self.status = (
				"Posted"
				if self.lines_posted == len(self.lines)
				else "Review"
				if self.lines_to_review
				else "Matched"
			)

	def on_trash(self):
		# The posted lines are the record of what was received; a new import would post them again
		if any(row.status == "Posted" for row in self.lines):
			frappe.throw(_("A Lockbox Import with posted lines cannot be deleted."), title=_(TITLE))

	@frappe.whitelist(methods=["POST"])
	def match_lines(self):
		self.check_permission("write")
		# The stored document, locked: the copy that the client sends is never used
		stored = frappe.get_doc(self.doctype, self.name, for_update=True)
		return stored.match_stored_lines()

	def match_stored_lines(self):
		if not self.lines:
			if self.sha256:
				frappe.throw(_("This lockbox file was read already."), title=_(TITLE))
			self.read_file()
		used = set()
		for row in self.lines:
			if row.status != "Posted":
				match_line(self.company, row)
				invoices = set((row.matched_invoices or "").split("\n")) - {""}
				if row.status == "Matched" and invoices & used:
					row.status = "Review"
					row.note = _("Another line of the file pays the same invoice.")
				used |= invoices
				if row.status == "Matched" and (posted := posted_before(self, row)):
					row.status = "Review"
					row.note = _("Check {0} of this amount was posted in {1}.").format(
						row.check_number, posted
					)
		self.flags.from_server = True
		self.save()
		return {"matched": self.lines_matched, "review": self.lines_to_review}

	@frappe.whitelist(methods=["POST"])
	def post_matched(self):
		self.check_permission("write")
		frappe.has_permission("Payment Entry", "create", throw=True)
		stored = frappe.get_doc(self.doctype, self.name, for_update=True)
		# One posting at a time for the bank account, and each check is looked for again first
		frappe.db.get_value("Bank Account", stored.bank_account, "name", for_update=True)
		posted = 0
		for row in stored.lines:
			if row.status == "Matched" and not row.payment_entry:
				if other := posted_before(stored, row):
					row.status = "Review"
					row.note = _("Check {0} of this amount was posted in {1}.").format(
						row.check_number, other
					)
					continue
				row.payment_entry = make_payment(stored, row).name
				row.status = "Posted"
				posted += 1
		stored.flags.from_server = True
		stored.save()
		return {"posted": posted}

	def read_file(self):
		file = frappe.get_doc("File", {"file_url": self.file})
		file.check_permission("read")
		content = file.get_content()
		text = content.decode("utf-8-sig") if isinstance(content, bytes) else content.lstrip("\ufeff")
		# A file is read once: the same file in another import would post its checks twice
		self.sha256 = hashlib.sha256(text.encode()).hexdigest()
		if other := frappe.db.get_value("Lockbox Import", {"sha256": self.sha256, "name": ["!=", self.name]}):
			frappe.throw(
				_("This lockbox file is in Lockbox Import {0} already.").format(other), title=_(TITLE)
			)
		reader = csv.DictReader(io.StringIO(text))
		missing = [title for title in COLUMNS.values() if title not in (reader.fieldnames or [])]
		if missing:
			frappe.throw(_("The lockbox file has no column {0}.").format(", ".join(missing)), title=_(TITLE))
		for number, line in enumerate(reader, 2):
			try:
				amount = flt(str(line[COLUMNS["amount"]]).replace(",", "").replace("$", ""))
			except ValueError:
				amount = 0
			if amount <= 0:
				frappe.throw(_("Line {0} of the file has no amount.").format(number), title=_(TITLE))
			self.append(
				"lines",
				{
					field: (line.get(title) or "").strip()
					for field, title in COLUMNS.items()
					if field != "amount"
				}
				| {"amount": amount, "status": "Review"},
			)


def posted_before(doc, row) -> str | None:
	"""Another lockbox import of the bank account that posted a line with this check number and amount."""
	if not row.check_number:
		# A receipt of a line with no check number carries the name of its lockbox import
		return frappe.db.get_value(
			"Payment Entry",
			{
				"docstatus": 1,
				"payment_type": "Receive",
				"reference_no": doc.name,
				"paid_amount": row.amount,
				**({"party": row.customer} if row.customer else {}),
			},
		)
	# A receipt of the check that is on the books already (made by a lockbox import or by hand)
	if existing := frappe.db.get_value(
		"Payment Entry",
		{
			"docstatus": 1,
			"payment_type": "Receive",
			"bank_account": doc.bank_account,
			"reference_no": row.check_number,
			"paid_amount": row.amount,
			**({"party": row.customer} if row.customer else {}),
		},
	):
		return existing
	line, parent = frappe.qb.DocType("Lockbox Import Line"), frappe.qb.DocType("Lockbox Import")
	found = (
		frappe.qb.from_(line)
		.join(parent)
		.on(parent.name == line.parent)
		.select(parent.name)
		.where(parent.bank_account == doc.bank_account)
		.where(parent.name != doc.name)
		.where(line.check_number == row.check_number)
		.where(line.amount == row.amount)
		# Two customers may write checks with the same number: the same payer only
		.where(line.payer == (row.payer or ""))
		.where(line.status == "Posted")
		.limit(1)
		.run()
	)
	return found[0][0] if found else None


def invoice_names(company: str, text: str) -> list[str]:
	"""The submitted Sales Invoices of the company that the remittance text names."""
	tokens = {token.strip(".,;:") for token in re.split(r"[\s,;]+", text or "") if token.strip(".,;:")}
	if not tokens:
		return []
	return frappe.get_all(
		"Sales Invoice",
		filters={
			"company": company,
			"docstatus": 1,
			"name": ["in", sorted(tokens)],
			"outstanding_amount": [">", 0],
		},
		pluck="name",
	)


def match_line(company: str, row):
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"name": ["in", invoice_names(company, row.remittance) or [""]]},
		fields=["name", "customer", "outstanding_amount"],
	)
	if not invoices and row.customer:
		# Set by the user: the oldest open invoices of the customer up to the check
		invoices = frappe.get_all(
			"Sales Invoice",
			filters={
				"company": company,
				"docstatus": 1,
				"customer": row.customer,
				"outstanding_amount": [">", 0],
			},
			fields=["name", "customer", "outstanding_amount"],
			order_by="due_date, posting_date, name",
		)
		left, chosen = flt(row.amount), []
		for invoice in invoices:
			if left <= 0:
				break
			chosen.append(invoice)
			left -= flt(invoice.outstanding_amount)
		invoices = chosen
	customers = {invoice.customer for invoice in invoices}
	total = sum(flt(invoice.outstanding_amount) for invoice in invoices)
	row.matched_invoices = "\n".join(invoice.name for invoice in invoices) or None
	if not invoices:
		row.status, row.note = "Review", _("No open invoice of the company is named in the remittance text.")
	elif len(customers) > 1:
		row.status, row.note = "Review", _("The invoices belong to more than one customer.")
	elif flt(total, 2) != flt(row.amount, 2) and not row.customer:
		row.status, row.note = (
			"Review",
			_("The check is {0}; the invoices owe {1}.").format(
				frappe.format(row.amount, "Currency"), frappe.format(total, "Currency")
			),
		)
	elif row.customer and row.customer not in customers:
		row.status, row.note = "Review", _("The invoices are not of customer {0}.").format(row.customer)
	else:
		row.customer = customers.pop()
		row.status, row.note = "Matched", None


def make_payment(doc, row):
	from erpnext.accounts.party import get_party_account

	company = doc.company
	invoices = (row.matched_invoices or "").split("\n")
	left = flt(row.amount)
	payment = frappe.get_doc(
		{
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"company": company,
			"posting_date": doc.deposit_date,
			"party_type": "Customer",
			"party": row.customer,
			"paid_from": get_party_account("Customer", row.customer, company),
			"paid_to": frappe.db.get_value("Bank Account", doc.bank_account, "account"),
			"bank_account": doc.bank_account,
			"paid_amount": row.amount,
			"received_amount": row.amount,
			"reference_no": row.check_number or doc.name,
			"reference_date": doc.deposit_date,
			"remarks": _("Lockbox {0}: check {1} of {2}").format(
				doc.name, row.check_number or "", row.payer or ""
			),
		}
	)
	for name in invoices:
		if not name or left <= 0:
			continue
		outstanding = flt(frappe.db.get_value("Sales Invoice", name, "outstanding_amount"))
		allocated = min(outstanding, left)
		payment.append(
			"references",
			{"reference_doctype": "Sales Invoice", "reference_name": name, "allocated_amount": allocated},
		)
		left -= allocated
	payment.setup_party_account_field()
	payment.set_missing_values()
	payment.insert()
	payment.submit()
	return payment
