"""NACHA files (ACH-02, ACH-03, ACH-05, ACH-06, ACH-07).

Core C5 calls `make_nacha_file(payment_order, bank_account)` through the hook `bank_file_generators`
and stores the file with its SHA-256. The positions, lengths, kinds and constants of each record come
from data/nacha_layout.json (SRC-BNK-01); this module holds no position, except the CTX entry fields
of the paid Nacha rules, which are PROVISIONAL (DEC-072, owner step X1).

A file: a file header, one batch for each entry class, description and effective date (one company
for each file), each batch with its entries, their addenda and an offset entry when the bank account
is balanced, then the file control, and lines of 9s up to a multiple of the blocking factor.
"""

import math
import unicodedata
from dataclasses import dataclass, field

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, get_datetime, getdate, now_datetime

from usa_compliance.scope import applies
from usa_compliance.sources import load_data
from usa_compliance.us_banking import ach

FORMAT = "NACHA"
TITLE = "NACHA File"
# File ID Modifier: the files of one bank account on one day, in order (DEC-070)
FILE_ID_MODIFIERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
# Company Entry Description of each kind of entry (DEC-071). PAYROLL and PURCHASE: spec ACH-03, ACH-07.
DESCRIPTIONS = {"wages": "PAYROLL", "web_debit": "PURCHASE", "payment": "PAYMENT", "prenote": "PRENOTE"}
# Originator Status Code of a non-government originator (DEC-070, [M])
ORIGINATOR_STATUS = "1"
# A NACHA file moves US dollars only
CURRENCY = "USD"
# Fields that must never be cut to fit: a cut account number pays another account
NO_TRUNCATE = ("dfi_account_number",)
# The references of a Payment Entry that make it a salary payment (PAYROLL, ACH-03)
SALARY_DOCTYPES = ("Payroll Entry", "Salary Slip")

# SRC: SRC-BNK-14 nacha-iso20022-pain001-credit.pdf p.71 (CTX Entry Detail Record: 8 Number of
# Addenda 4 55-58 M, 9 Name of Receiver 16 59-74 R, 10 Reserved 2 75-76 N/A) and SRC-BNK-15
# firstcitizens-nacha-file-specs.pdf p.9 (CTX Entry Detail - Number SIX Record, the same positions);
# they replace field 8 (Receiving Company Name 55-76) of the CCD entry (DEC-211)
CTX_FIELDS = [
	{"field": "number_of_addenda_records", "start": 55, "length": 4, "kind": "N", "required": "Y"},
	{"field": "receiving_company_name", "start": 59, "length": 16, "kind": "AN", "required": "Y"},
	{"field": "reserved", "start": 75, "length": 2, "kind": "AN", "required": "N/A"},
]


def layout() -> dict:
	return load_data("nacha_layout")["tables"]


def rule(key: str):
	return ach.nacha_rule(key)


def field_length(record: str, field: str) -> int:
	"""The length of a field of a record, from the layout (data/nacha_layout.json)."""
	# SRC: SRC-BNK-01 ach-file-layout.txt details: the field lengths of each record
	return next(r["length"] for r in layout()["fields"] if r["record"] == record and r["field"] == field)


def addenda_text_length() -> int:
	"""The characters of the text of one addenda record (Payment Related Information)."""
	return field_length("addenda", "payment_related_information")


def fields_of(record: str) -> list[dict]:
	rows = [r for r in layout()["fields"] if r["record"] == record]
	if record == "entry_ctx":
		rows = [r for r in layout()["fields"] if r["record"] == "entry"]
		index = next(i for i, r in enumerate(rows) if r["field"] == "receiving_individual_company_name")
		rows = rows[:index] + CTX_FIELDS + rows[index + 1 :]
	return sorted(rows, key=lambda r: r["start"])


def transaction_code(account_type: str, debit: bool, prenote: bool = False) -> str:
	direction = "debit" if debit else "credit"
	for row in layout()["transaction_codes"]:
		if (
			row["account_type"] == account_type
			and row["direction"] == direction
			and row["prenote"] == prenote
		):
			return row["code"]
	frappe.throw(
		_("Set the account type (Checking or Savings) of the bank account."), title=_("Account Type")
	)


def service_class(kind: str) -> str:
	return next(r["code"] for r in layout()["service_class_codes"] if r["kind"] == kind)


def ascii_text(value) -> str:
	"""Uppercase printable ASCII: accents are dropped and other characters become a space."""
	text = unicodedata.normalize("NFKD", cstr(value)).encode("ascii", "ignore").decode()
	return "".join(c if 32 <= ord(c) < 127 else " " for c in text).upper()


def fit(value, spec: dict) -> str:
	length, kind = spec["length"], spec["kind"]
	if value is None or value == "":
		if spec.get("required") == "Y":
			frappe.throw(
				_("The NACHA field {0} has no value.").format(spec.get("name") or spec["field"]),
				title=_(TITLE),
			)
		return " " * length
	text = ascii_text(value).strip()
	if kind == "N":
		if not text.isdigit() or len(text) > length:
			frappe.throw(
				_("The NACHA field {0} holds {1}: it takes up to {2} digits.").format(
					spec.get("name") or spec["field"], text, length
				),
				title=_(TITLE),
			)
		return text.rjust(length, "0")
	if kind == "RB":
		if len(text) > length:
			frappe.throw(
				_("The NACHA field {0} holds {1}: it takes up to {2} characters.").format(
					spec.get("name") or spec["field"], text, length
				),
				title=_(TITLE),
			)
		return text.rjust(length)
	if len(text) > length and spec["field"] in NO_TRUNCATE:
		frappe.throw(
			_("The NACHA field {0} holds {1}: it takes up to {2} characters. Check the bank account.").format(
				spec.get("name") or spec["field"], text, length
			),
			title=_(TITLE),
		)
	return text[:length].ljust(length)


def record_line(record: str, values: dict) -> str:
	parts = []
	for spec in fields_of(record):
		value = spec["constant"] if "constant" in spec else values.get(spec["field"])
		parts.append(fit(value, spec))
	line = "".join(parts)
	if len(line) != rule("record_length"):
		frappe.throw(
			_("A NACHA {0} record is not {1} characters long.").format(record, rule("record_length")),
			title=_(TITLE),
		)
	return line


def cents(amount) -> int:
	return round(flt(amount) * 100)


@dataclass
class Entry:
	party_type: str
	party: str
	name: str
	routing: str
	account_no: str
	account_type: str
	amount: int
	sec: str
	description: str
	effective_date: object
	identification: str
	debit: bool = False
	prenote: bool = False
	addenda: list[str] = field(default_factory=list)
	payment_type_code: str = ""
	bank_account: str = ""
	# The document that the entry pays (a Payment Entry or a Payment Request), for an ACH return
	source_doctype: str = ""
	source_name: str = ""


@dataclass
class Batch:
	sec: str
	description: str
	effective_date: object
	entries: list[Entry] = field(default_factory=list)


class NachaFile:
	def __init__(self, company: str, bank, created=None):
		self.company = company
		self.bank = bank
		self.created = get_datetime(created or now_datetime())
		self.batches: dict[tuple, Batch] = {}
		self.traces: dict[str, dict] = {}
		self.check_bank()
		# One file at a time for the bank account, so two files never get the same File ID Modifier
		lock_bank_account(bank.name)

	def check_bank(self):
		bank = self.bank
		ach.validate_routing_number(bank.us_routing_number, _("ABA Routing Number of {0}").format(bank.name))
		ledger_currency = bank.account and frappe.get_cached_value(
			"Account", bank.account, "account_currency"
		)
		if ledger_currency and ledger_currency != CURRENCY:
			frappe.throw(
				_("Bank account {0} keeps {1}: a NACHA file moves US dollars only.").format(
					bank.name, ledger_currency
				),
				title=_(TITLE),
			)
		if not bank.us_ach_company_id:
			frappe.throw(
				_("Set the ACH Company ID of bank account {0}: your bank gives it.").format(bank.name),
				title=_(TITLE),
			)
		if bank.us_ach_balanced and not (bank.bank_account_no and bank.us_account_type):
			frappe.throw(
				_(
					"A balanced file debits bank account {0}: set its Bank Account No and Account Type."
				).format(bank.name),
				title=_(TITLE),
			)

	def add(self, entry: Entry):
		key = (entry.sec, entry.description, getdate(entry.effective_date))
		self.batches.setdefault(key, Batch(*key)).entries.append(entry)

	def file_id_modifier(self) -> str:
		"""The next modifier of the bank account's day: a counter kept on the bank account under its
		row lock, so a deleted file never frees its modifier for another file of that day."""
		day = self.created.date()
		last_day, count = frappe.db.get_value(
			"Bank Account", self.bank.name, ["us_ach_file_id_date", "us_ach_file_id_count"], for_update=True
		)
		used = cint(count) if last_day and getdate(last_day) == day else 0
		if used >= len(FILE_ID_MODIFIERS):
			frappe.throw(
				_("Bank account {0} has made {1} NACHA files today, the most one day allows.").format(
					self.bank.name, len(FILE_ID_MODIFIERS)
				),
				title=_(TITLE),
			)
		frappe.db.set_value(
			"Bank Account",
			self.bank.name,
			{"us_ach_file_id_date": day, "us_ach_file_id_count": used + 1},
			update_modified=False,
		)
		return FILE_ID_MODIFIERS[used]

	def offset_entry(self, batch: Batch, debit_total: int, credit_total: int) -> Entry | None:
		if not self.bank.us_ach_balanced or debit_total == credit_total:
			return None
		credits_more = credit_total > debit_total
		return Entry(
			party_type="",
			party="",
			name=self.bank.us_ach_company_name or self.company,
			routing=self.bank.us_routing_number,
			account_no=self.bank.bank_account_no,
			account_type=self.bank.us_account_type,
			amount=abs(credit_total - debit_total),
			sec=batch.sec,
			description=batch.description,
			effective_date=batch.effective_date,
			identification=self.bank.us_ach_company_id,
			debit=credits_more,
		)

	def render(self) -> str:
		odfi = self.bank.us_routing_number[:8]
		lines = [
			record_line(
				"file_header",
				{
					"immediate_destination": self.bank.us_ach_immediate_destination
					or self.bank.us_routing_number,
					"immediate_origin": self.bank.us_ach_immediate_origin or self.bank.us_ach_company_id,
					"file_creation_date": self.created.strftime("%y%m%d"),
					"file_creation_time": self.created.strftime("%H%M"),
					"file_id_modifier": self.file_id_modifier(),
					"immediate_destination_name": self.bank.us_ach_destination_name or self.bank.bank,
					"immediate_origin_name": self.bank.us_ach_origin_name or self.company,
				},
			)
		]
		sequence = 0
		totals = {"count": 0, "hash": 0, "debit": 0, "credit": 0}
		for number, key in enumerate(sorted(self.batches), 1):
			batch = self.batches[key]
			entries = list(batch.entries)
			debit = sum(e.amount for e in entries if e.debit)
			credit = sum(e.amount for e in entries if not e.debit)
			offset = self.offset_entry(batch, debit, credit)
			if offset:
				entries.append(offset)
				debit, credit = (
					(debit + offset.amount, credit) if offset.debit else (debit, credit + offset.amount)
				)
			# By the kind of the entries, so a batch of zero-dollar debit prenotes is debits only
			has_debit = any(e.debit for e in entries)
			has_credit = any(not e.debit for e in entries)
			if self.bank.us_ach_balanced or (has_debit and has_credit):
				kind = "mixed debits and credits"
			else:
				kind = "debits only" if has_debit else "credits only"
			header = {
				"service_class_code": service_class(kind),
				"company_name": self.bank.us_ach_company_name or self.company,
				"company_identification": self.bank.us_ach_company_id,
				"standard_entry_class_code": batch.sec,
				"company_entry_description": batch.description,
				"effective_entry_date": getdate(batch.effective_date).strftime("%y%m%d"),
				"originator_status_code": ORIGINATOR_STATUS,
				"originating_dfi_identification": odfi,
				"batch_number": number,
			}
			lines.append(record_line("batch_header", header))
			count = entry_hash = 0
			for entry in entries:
				sequence += 1
				trace = f"{odfi}{sequence:07d}"
				lines += entry_lines(entry, trace)
				# What each trace number pays: an ACH return names the trace number (BNK-04)
				self.traces[trace] = {
					"doctype": entry.source_doctype,
					"name": entry.source_name,
					"bank_account": entry.bank_account,
					"amount": entry.amount,
					"prenote": entry.prenote,
					# What the bank sends back in the returned entry, to make the match sure
					# As the file writes it (uppercase ASCII, 15 characters)
					"identification": ascii_text(entry.identification)[:15].strip(),
					"routing": entry.routing[:8],
					# The last four digits only: the marks never hold a full account number
					"account_last4": ascii_text(entry.account_no).strip()[-4:],
				}
				count += 1 + len(entry.addenda)
				entry_hash += int(entry.routing[:8])
			# The hash keeps its last digits that fit in its field
			batch_hash = entry_hash % 10 ** field_length("batch_control", "entry_hash")
			lines.append(
				record_line(
					"batch_control",
					{
						"service_class_code": header["service_class_code"],
						"entry_addenda_count": count,
						"entry_hash": batch_hash,
						"total_debit_entry_dollar_amount": debit,
						"total_credit_entry_dollar_amount": credit,
						"company_identification": self.bank.us_ach_company_id,
						"originating_dfi_identification": odfi,
						"batch_number": number,
					},
				)
			)
			totals["count"] += count
			totals["hash"] += batch_hash
			totals["debit"] += debit
			totals["credit"] += credit
		blocking = rule("blocking_factor")
		blocks = math.ceil((len(lines) + 1) / blocking)
		lines.append(
			record_line(
				"file_control",
				{
					"batch_count": len(self.batches),
					"block_count": blocks,
					"entry_addenda_count": totals["count"],
					"entry_hash": totals["hash"] % 10 ** field_length("file_control", "entry_hash"),
					"total_debit_entry_dollar_amount_in_file": totals["debit"],
					"total_credit_entry_dollar_amount_in_file": totals["credit"],
				},
			)
		)
		padding = rule("padding_character") * rule("record_length")
		lines += [padding] * (blocks * blocking - len(lines))
		return "".join(line + "\n" for line in lines)


def entry_lines(entry: Entry, trace: str) -> list[str]:
	values = {
		"transaction_code": transaction_code(entry.account_type, entry.debit, entry.prenote),
		"receiving_dfi_identification": entry.routing[:8],
		"check_digit": entry.routing[8],
		"dfi_account_number": entry.account_no,
		"amount": 0 if entry.prenote else entry.amount,
		"identification_number": entry.identification,
		"individual_identification_number": entry.identification,
		"receiving_individual_company_name": entry.name,
		"individual_name": entry.name,
		"receiving_company_name": entry.name,
		"number_of_addenda_records": len(entry.addenda),
		"payment_type_code": entry.payment_type_code,
		"addenda_record_indicator": 1 if entry.addenda else 0,
		"trace_number": trace,
	}
	record = {"CTX": "entry_ctx", "WEB": "entry_web"}.get(entry.sec, "entry")
	lines = [record_line(record, values)]
	for number, text in enumerate(entry.addenda, 1):
		lines.append(
			record_line(
				"addenda",
				{
					"payment_related_information": text,
					"addenda_sequence_number": number,
					"entry_detail_sequence_number": trace[-7:],
				},
			)
		)
	return lines


def lock_bank_account(bank_account: str):
	"""Lock the row of the company bank account until the transaction ends."""
	frappe.db.get_value("Bank Account", bank_account, "name", for_update=True)


# The entries of a payment run ----------------------------------------------------------------------


def make_nacha_file(payment_order, bank_account) -> tuple[str, bytes]:
	"""The generator of core C5 (hook bank_file_generators)."""
	if not applies(payment_order.company, "ach"):
		frappe.throw(
			_(
				"NACHA files are for a company in the United States with ACH turned on in USA Compliance Settings."
			),
			title=_(TITLE),
		)
	nacha = NachaFile(payment_order.company, bank_account)
	for row in payment_order.references:
		entry = order_entry(payment_order, row, nacha)
		nacha.add(entry)
	if not nacha.batches:
		frappe.throw(
			_("Payment Order {0} has no payment for the file.").format(payment_order.name), title=_(TITLE)
		)
	content = nacha.render()
	# A live entry makes its account Active when the file is downloaded (ach.apply_marks_of_nacha_file)
	ach.stash_marks(
		payment_order.name,
		{
			"traces": nacha.traces,
			"live": {
				entry.bank_account: str(getdate(batch.effective_date))
				for batch in nacha.batches.values()
				for entry in batch.entries
				if entry.bank_account
			},
		},
	)
	filename = f"NACHA-{payment_order.name}-{nacha.created:%Y%m%d%H%M}.txt"
	return filename, content.encode("ascii")


def order_entry(order, row, nacha: NachaFile) -> Entry:
	salary = False
	if row.payment_request:
		source = frappe.get_doc("Payment Request", row.payment_request)
		if source.get("payment_request_type") == "Inward":
			frappe.throw(
				_(
					"Payment Request {0} asks for money in. A NACHA file of a payment run pays out only."
				).format(source.name),
				title=_(TITLE),
			)
		party_type, party = source.party_type, source.party
		check_currency(source.name, source.get("currency"), source.get("party_account_currency"))
		party_bank = row.bank_account or source.get("bank_account")
		debit, posting_date, same_day, sec = False, order.posting_date, False, ""
		salary = source.reference_doctype in SALARY_DOCTYPES
		invoices = (
			[invoice_number(source.reference_doctype, source.reference_name, row.amount)]
			if source.reference_name
			else []
		)
		identification = source.name[-15:]
	else:
		source = frappe.get_doc("Payment Entry", row.reference_name)
		check_not_a_cheque(source)
		check_currency(
			source.name,
			source.paid_from_account_currency
			if source.payment_type == "Pay"
			else source.paid_to_account_currency,
		)
		party_type, party = source.party_type, source.party
		party_bank = row.bank_account or source.party_bank_account
		debit = source.payment_type == "Receive"
		posting_date, same_day = source.posting_date, cint(source.get("us_same_day_ach"))
		sec = source.get("us_ach_entry_class") or ""
		invoices = [
			invoice_number(ref.reference_doctype, ref.reference_name, ref.allocated_amount)
			for ref in source.references
			if ref.reference_doctype in ("Purchase Invoice", "Sales Invoice", "Expense Claim")
		]
		salary = any(ref.reference_doctype in SALARY_DOCTYPES for ref in source.references)
		identification = source.name[-15:]
		check_paid_amount(row, source)
	if not party_bank:
		frappe.throw(
			_("Set the bank account of {0} {1} on its payment.").format(_(party_type), frappe.bold(party)),
			title=_(TITLE),
		)
	check_party_bank(party_bank, party_type, party, debit, posting_date)
	bank = frappe.get_doc("Bank Account", party_bank)
	routing = ach.party_routing_number(bank)
	ach.validate_routing_number(routing, _("The routing number of bank account {0}").format(bank.name))
	if not bank.bank_account_no or not bank.us_account_type:
		frappe.throw(
			_("Set the Bank Account No and the Account Type of bank account {0}.").format(bank.name),
			title=_(TITLE),
		)
	amount = cents(row.amount)
	effective = effective_date(posting_date, same_day, amount, nacha)
	payment_type_code = ""
	if debit:
		authorization = authorization_for(party_type, party, bank.name, effective)
		sec, payment_type_code = authorization.entry_class, authorization.payment_type_code
	sec = sec or default_entry_class(party_type, invoices)
	entry = Entry(
		party_type=party_type,
		party=party,
		# The name of the payment, which the approval covers; else the party's name
		name=source.get("party_name")
		or frappe.db.get_value(party_type, party, party_name_field(party_type))
		or party,
		routing=routing,
		account_no=bank.bank_account_no,
		account_type=bank.us_account_type,
		amount=amount,
		sec="CCD" if sec == "CCD+" else sec,
		description=description_of(party_type, sec, debit, salary),
		effective_date=effective,
		identification=identification,
		debit=debit,
		payment_type_code=payment_type_code,
		bank_account=bank.name,
		source_doctype=source.doctype,
		source_name=source.name,
	)
	if sec == "CTX":
		entry.addenda = ctx_addenda(order, source, entry, invoices, nacha)
	elif sec == "CCD+" and invoices:
		entry.addenda = [remittance_text(invoices)]
	return entry


def check_not_a_cheque(payment_entry):
	"""A payment by cheque is paid by its cheque, never again by an ACH entry."""
	from erpnext.accounts.doctype.cheque.cheque_payment import is_cheque_payment

	if (
		payment_entry.get("cheque")
		or cint(payment_entry.get("print_later"))
		or is_cheque_payment(payment_entry)
	):
		frappe.throw(
			_("Payment Entry {0} is paid by cheque, so it is not in a NACHA file.").format(
				payment_entry.name
			),
			title=_(TITLE),
		)


def check_currency(name: str, *currencies):
	"""Each amount of an entry is in US dollars."""
	other = sorted({c for c in currencies if c and c != CURRENCY})
	if other:
		frappe.throw(
			_("{0} is in {1}: a NACHA file moves US dollars only.").format(name, ", ".join(other)),
			title=_(TITLE),
		)


def check_paid_amount(row, payment_entry):
	"""The entry sends what the bank pays: a payment out after its deducted taxes, such as backup
	withholding (P03); a receipt its paid amount."""
	from erpnext.accounts.doctype.payment_order.payment_order import get_bank_amount

	if cents(row.amount) != cents(get_bank_amount(payment_entry)):
		frappe.throw(
			_(
				"Row #{0}: the amount {1} is not what Payment Entry {2} pays ({3}, after its deducted taxes). Make the payment run again."
			).format(
				row.idx,
				frappe.format(row.amount, "Currency"),
				payment_entry.name,
				frappe.format(get_bank_amount(payment_entry), "Currency"),
			),
			title=_(TITLE),
		)


def check_party_bank(bank_account: str, party_type: str, party: str, debit: bool, posting_date):
	"""Core checks again, right before the entry is written: the account is an enabled account of
	the party (never a company account), and no bank detail change holds a payment to it."""
	from erpnext.accounts.doctype.bank_account.bank_account import validate_party_bank_account
	from erpnext.accounts.doctype.bank_detail_change.bank_detail_change import validate_payment_not_on_hold

	validate_party_bank_account(bank_account, party_type, party)
	# PTP-07: a party put on hold after its payment was submitted gets no entry in the file
	from usa_compliance.us_payee_tax.sanctions import SCREENED_PARTIES, is_on_hold

	if party_type in SCREENED_PARTIES and is_on_hold(party_type, party):
		frappe.throw(
			_(
				"Payments to {0} are on hold: the name is a possible match on the OFAC sanctions list. A Tax Manager must clear the Sanctions Screening of {0} before the file."
			).format(party),
			title=_(TITLE),
		)
	# The bank returned an entry to the account (BNK-04): no file pays it until its details change
	state, code = frappe.db.get_value("Bank Account", bank_account, ["us_ach_state", "us_ach_return_code"])
	if state == "Returned":
		frappe.throw(
			_(
				"The bank returned an ACH entry to bank account {0} ({1}). Correct the bank details of the party before the next file."
			).format(bank_account, code or ""),
			title=_(TITLE),
		)
	if not debit:
		# On the day the money leaves (today), as core checks it
		validate_payment_not_on_hold(party_type, party, bank_account=bank_account)


def party_name_field(party_type: str) -> str:
	return {"Supplier": "supplier_name", "Customer": "customer_name", "Employee": "employee_name"}.get(
		party_type, "name"
	)


def invoice_number(doctype: str, name: str, amount) -> tuple[str, float]:
	number = frappe.db.get_value(doctype, name, "bill_no") if doctype == "Purchase Invoice" else None
	return (number or name, flt(amount))


def default_entry_class(party_type: str, invoices: list) -> str:
	"""ACH-03: PPD for wages, CCD+ with the paid bills for a supplier, CCD without bills."""
	if party_type == "Employee":
		return "PPD"
	return "CCD+" if invoices else "CCD"


def description_of(party_type: str, sec: str, debit: bool, salary: bool = False) -> str:
	"""PAYROLL only for the salary of an employee; another payment, such as an expense claim, is a
	PAYMENT."""
	if party_type == "Employee" and sec == "PPD" and not debit and salary:
		return DESCRIPTIONS["wages"]
	if sec == "WEB" and debit:
		return DESCRIPTIONS["web_debit"]
	return DESCRIPTIONS["payment"]


def remittance_text(invoices: list) -> str:
	"""The one 05 addenda of a CCD+ entry: the numbers of the paid bills, in the length of its text
	field (DEC-071)."""
	length = addenda_text_length()
	text = "INV"
	for index, (number, _amount) in enumerate(invoices):
		more = f" +{len(invoices) - index} MORE"
		candidate = f"{text} {ascii_text(number)}"
		if len(candidate) + (len(more) if index < len(invoices) - 1 else 0) > length:
			return text + more
		text = candidate
	return text


def effective_date(posting_date, same_day: bool, amount: int, nacha: NachaFile):
	"""Same Day ACH settles on the day of the file, before the bank's cut-off and up to the limit of
	US Tax Year Value same_day_ach_limit; another entry settles on its posting date, or the next
	business day after the file when that date has passed."""
	from usa_compliance.tax_year import get_value

	today = nacha.created.date()
	earliest = ach.next_business_day(today)
	if not same_day or getdate(posting_date) > today:
		# A later posting date settles on that day, or the next business day after a weekend;
		# Same Day ACH only settles on the day of the file
		return max(ach.business_day_on_or_after(posting_date), earliest)
	limit = get_value("same_day_ach_limit", today).value
	if amount > cents(limit):
		frappe.throw(
			_("A Same Day ACH entry is at most {0}. Send this payment as a normal ACH entry.").format(
				frappe.format(limit, "Currency")
			),
			title=_("Same Day ACH"),
		)
	cutoff = nacha.bank.us_ach_cutoff_time
	if not cutoff:
		frappe.throw(
			_("Set the Same Day Cut-Off Time of bank account {0} first.").format(nacha.bank.name),
			title=_("Same Day ACH"),
		)
	if nacha.created.time() > get_datetime(f"{today} {cutoff}").time():
		frappe.throw(
			_("The Same Day cut-off of the bank ({0}) has passed. Clear Same Day ACH on the payment.").format(
				cstr(cutoff)
			),
			title=_("Same Day ACH"),
		)
	if today.weekday() >= 5:
		frappe.throw(_("Same Day ACH settles on a business day."), title=_("Same Day ACH"))
	return today


def authorization_for(party_type: str, party: str, bank_account: str, on_date):
	"""ACH-07: a debit needs an active ACH Authorization of the customer for this bank account."""
	from usa_compliance.us_banking.doctype.ach_authorization.ach_authorization import active_authorization

	authorization = active_authorization(party_type, party, bank_account, on_date)
	if not authorization:
		frappe.throw(
			_(
				"{0} {1} has no active ACH Authorization for bank account {2}. Record the signed authorization before you debit the account."
			).format(_(party_type), frappe.bold(party), bank_account),
			title=_("ACH Authorization"),
		)
	if authorization.entry_class == "WEB" and not authorization.payment_type_code:
		frappe.throw(
			_(
				"ACH Authorization {0} is a WEB authorization with no Payment Type. Set Single or Recurring on it before you debit the account."
			).format(frappe.get_desk_link("ACH Authorization", authorization.name)),
			title=_("ACH Authorization"),
		)
	return authorization


# CTX with an X12 820 message (ACH-06, PROVISIONAL, DEC-072) ---------------------------------------

# SRC: SRC-BNK-01 ach-file-layout.txt details: SEC codes CTX (up to 9,999 addenda records)
CTX_MAX_ADDENDA = 9999


def x12_820(order, source, entry: Entry, invoices: list, nacha: NachaFile) -> str:
	"""An X12 820 (version 004010) in the STP 820 convention of Nacha (DEC-211): the payer N1 with
	its EIN, the payee N1 and one RMR segment for each paid bill. The envelope (ISA, GS, ST, BPR,
	TRN, ENT, SE, GE, IEA) is in no free source: the X12 standard is paid, so it stays PROVISIONAL
	until a bank's EDI specification (owner step X1) confirms it."""
	from usa_compliance.us_information_returns.filing import company_ein

	# SRC: SRC-BNK-14 nacha-iso20022-pain001-credit.pdf p.100 N1 - Originator Name Identification:
	# N102 Payer Name {Mandatory field}; N103 "24 = Employer ID"; N104 Payer Tax ID {Mandatory field}
	ein = "".join(c for c in company_ein(order.company) if c.isdigit())
	if len(ein) != 9:
		frappe.throw(
			_(
				"A CTX payment carries the EIN of the payer in its remittance. Set the EIN of company {0}."
			).format(order.company),
			title=_(TITLE),
		)
	created = nacha.created
	control = f"{cint(''.join(c for c in order.name if c.isdigit())[-9:] or 1):09d}"
	sender = ascii_text(nacha.bank.us_ach_company_id)[:15].ljust(15)
	receiver = ascii_text(entry.party)[:15].ljust(15)
	total = f"{entry.amount / 100:.2f}"
	segments = [
		f"ISA*00*{' ' * 10}*00*{' ' * 10}*ZZ*{sender}*ZZ*{receiver}*{created:%y%m%d}*{created:%H%M}*U*00401*{control}*0*P*>",
		f"GS*RA*{sender.strip()}*{receiver.strip()}*{created:%Y%m%d}*{created:%H%M}*{int(control)}*X*004010",
		"ST*820*0001",
		f"BPR*{'D' if entry.debit else 'C'}*{total}*C*ACH",
		f"TRN*1*{ascii_text(source.name)}",
		f"N1*PR*{ascii_text(order.company)}*24*{ein}",
		f"N1*PE*{ascii_text(entry.name)}",
		"ENT*1",
	]
	# SRC: SRC-BNK-14 nacha-iso20022-pain001-credit.pdf p.99 Table 4: RMR01 IV (invoice), RMR02 the
	# invoice number, RMR03 Payment Action Code "not typically used" (empty), RMR04 Amount Paid
	segments += [f"RMR*IV*{ascii_text(number)}**{flt(amount):.2f}" for number, amount in invoices]
	segments.append(f"SE*{len(segments) - 1}*0001")
	segments += [f"GE*1*{int(control)}", f"IEA*1*{control}"]
	return "".join(segment + "\\" for segment in segments)


def ctx_addenda(order, source, entry: Entry, invoices: list, nacha: NachaFile) -> list[str]:
	message = x12_820(order, source, entry, invoices, nacha)
	length = addenda_text_length()
	addenda = [message[i : i + length] for i in range(0, len(message), length)]
	if len(addenda) > CTX_MAX_ADDENDA:
		frappe.throw(
			_("The remittance of {0} needs more than {1} addenda records. Split the payment.").format(
				source.name, CTX_MAX_ADDENDA
			),
			title=_(TITLE),
		)
	return addenda


# Prenotes (ACH-05) ---------------------------------------------------------------------------------


def build_prenote_file(
	company_bank, party_bank_accounts: list[str], created=None
) -> tuple[str, bytes, object]:
	nacha = NachaFile(company_bank.company, company_bank, created)
	if not party_bank_accounts:
		frappe.throw(_("Select the bank accounts to send a prenote to."), title=_(TITLE))
	effective = ach.next_business_day(nacha.created.date())
	for name in party_bank_accounts:
		bank = frappe.get_doc("Bank Account", name)
		bank.check_permission("read")
		if bank.is_company_account or not bank.party:
			frappe.throw(_("A prenote goes to the bank account of a party."), title=_(TITLE))
		# As for a live entry: an enabled account of its party, and no change waits on it
		check_party_bank(bank.name, bank.party_type, bank.party, False, None)
		routing = ach.party_routing_number(bank)
		ach.validate_routing_number(routing, _("The routing number of bank account {0}").format(bank.name))
		if not bank.bank_account_no or not bank.us_account_type:
			frappe.throw(
				_("Set the Bank Account No and the Account Type of bank account {0}.").format(bank.name),
				title=_(TITLE),
			)
		# A customer account with a debit authorization gets a debit prenote (28 or 38)
		authorization = None
		if bank.party_type == "Customer":
			from usa_compliance.us_banking.doctype.ach_authorization.ach_authorization import (
				active_authorization,
			)

			authorization = active_authorization(bank.party_type, bank.party, bank.name, effective)
		nacha.add(
			Entry(
				party_type=bank.party_type,
				party=bank.party,
				name=frappe.db.get_value(bank.party_type, bank.party, party_name_field(bank.party_type))
				or bank.party,
				routing=routing,
				account_no=bank.bank_account_no,
				account_type=bank.us_account_type,
				amount=0,
				debit=bool(authorization),
				payment_type_code=authorization.payment_type_code if authorization else "",
				sec=authorization.entry_class
				if authorization
				else ("PPD" if bank.party_type == "Employee" else "CCD"),
				description=DESCRIPTIONS["prenote"],
				effective_date=effective,
				identification=bank.party[:15],
				prenote=True,
				bank_account=bank.name,
				source_doctype="Bank Account",
				source_name=bank.name,
			)
		)
	content = nacha.render()
	filename = f"NACHA-PRENOTE-{company_bank.name}-{nacha.created:%Y%m%d%H%M}.txt"
	return filename, content.encode("ascii"), nacha.created, nacha.traces
