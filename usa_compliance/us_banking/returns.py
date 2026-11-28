"""ACH returns and notifications of change (BNK-04).

The bank sends the entries that it could not post back in a NACHA file: an entry detail record (6)
with a return addenda (7, type 99: return reason code, original entry trace number) or a change
addenda (type 98: change code, original trace number, corrected data). The record layouts and
the codes come from SRC-BNK-01 (data/nacha_layout.json) and SRC-BNK-05
(data/nacha_return_codes.json).

Each original trace number names the entry of a NACHA file of the app (the Bank File keeps what each
trace number paid). A return reverses its payment with a Journal Entry that mirrors what the payment
settled, so the paid documents are open again, and the party bank account gets the ACH state
Returned: no file pays it again until its details change. A notification of change becomes a
pending Bank Detail Change (core C6) through `ach.record_change_notice`.
"""

import hashlib

# SRC: SRC-BNK-05 nacha-iso20022-camt053-returns-guide.pdf section 3 return (99) and change (98) addenda
# SRC: SRC-BNK-01 ach-file-layout.txt details: the entry detail record
import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, now_datetime

from usa_compliance.sources import load_data
from usa_compliance.us_banking import ach

TITLE = "ACH Return"
RETURNED = "Returned"


def codes() -> dict:
	return {row["code"]: row for row in load_data("nacha_return_codes")["tables"]["codes"]}


def addenda_fields(addenda: str) -> dict:
	return {
		row["field"]: (row["start"], row["end"])
		for row in load_data("nacha_return_codes")["tables"]["addenda"]
		if row["addenda"] == addenda
	}


def entry_fields() -> dict:
	return {
		row["field"]: (row["start"], row["start"] + row["length"] - 1)
		for row in load_data("nacha_layout")["tables"]["fields"]
		if row["record"] == "entry"
	}


def cut(line: str, span: tuple[int, int]) -> str:
	start, end = span
	return line[start - 1 : end]


def parse_return_file(text: str) -> list[dict]:
	"""The returned and changed entries of the file: each entry record with its 99 or 98 addenda."""
	lines = [line.rstrip("\r\n") for line in text.splitlines() if line.strip()]
	if not lines or not lines[0].startswith("1"):
		frappe.throw(_("A NACHA file starts with a file header record (1)."), title=_(TITLE))
	entry_layout = entry_fields()
	layouts = {"99": addenda_fields("99"), "98": addenda_fields("98")}
	found, entry = [], None
	for number, line in enumerate(lines, 1):
		# A bank may drop the spaces at the end of a record
		if len(line) < 94:
			line = line.ljust(94)
		if len(line) != 94:
			frappe.throw(
				_("Line {0} of the file is longer than 94 characters.").format(number), title=_(TITLE)
			)
		if line[0] == "6":
			entry = line
		elif line[0] == "7" and entry and line[1:3] in layouts:
			kind = line[1:3]
			layout = layouts[kind]
			code_field = "return_reason_code" if kind == "99" else "change_code"
			amount = cut(entry, entry_layout["amount"]).strip()
			if not amount.isdigit():
				frappe.throw(
					_("Line {0} of the file has no valid amount.").format(number - 1), title=_(TITLE)
				)
			found.append(
				{
					"kind": "Return" if kind == "99" else "Change",
					"code": cut(line, layout[code_field]).strip(),
					"trace_number": cut(line, layout["original_entry_trace_number"]).strip(),
					"amount": int(amount) / 100,
					"corrected_data": cut(line, layout["corrected_data"]).strip() if kind == "98" else "",
					"identification": cut(entry, entry_layout["identification_number"]).strip(),
					# A returned entry carries the routing number of the ODFI in positions 04-11; the
					# routing number of the payee of the original entry is in the addenda (28-35)
					"routing": cut(line, layout["original_receiving_dfi"]).strip(),
					"odfi": cut(entry, entry_layout["receiving_dfi_identification"]).strip(),
					"account_last4": cut(entry, entry_layout["dfi_account_number"]).strip()[-4:],
				}
			)
			entry = None
	return found


# The files that a return may name: those made in the days before the return file
RETURN_WINDOW_DAYS = 180


def original_entries(bank_account: str, found: dict, received_on) -> list[dict]:
	"""The entries of the files of the bank account that left for the bank and that the returned
	entry names: the same trace number, and the same amount, identification and routing number
	(trace numbers start again in each file, so the trace alone is not enough)."""
	from usa_compliance.us_banking.nacha import ascii_text

	matches = []
	for name, marks in frappe.get_all(
		"Bank File",
		filters={
			"bank_account": bank_account,
			"status": ["in", ["Downloaded", "Sent"]],
			# A bank returns an entry within weeks; older files are not read for each entry
			"creation": [">=", add_days(received_on, -RETURN_WINDOW_DAYS)],
		},
		fields=["name", "us_ach_marks"],
		as_list=True,
		order_by="creation desc",
	):
		original = ((frappe.parse_json(marks or "{}") or {}).get("traces") or {}).get(found["trace_number"])
		if not original:
			continue
		if found["kind"] == "Return" and int(original.get("amount") or 0) != round(found["amount"] * 100):
			continue
		if original.get("identification") and original["identification"].strip() != found["identification"]:
			continue
		if original.get("routing") and original["routing"] != found["routing"]:
			continue
		# The trace number starts with the routing number of the ODFI, which the return names
		if found.get("odfi") and not found["trace_number"].startswith(found["odfi"]):
			continue
		if original.get("account_last4") and original["account_last4"] != found["account_last4"]:
			continue
		matches.append({**original, "bank_file": name})
	# Two prenotes to one account are one match: the newest file
	newest = {}
	for match in matches:
		newest.setdefault(
			(match.get("doctype"), match.get("name")) if match.get("prenote") else match["bank_file"], match
		)
	return list(newest.values())


def process(doc) -> None:
	"""Read the file, then reverse each return and record each change. An entry that the app cannot
	match or act on with certainty stays for review with the reason; one entry that fails does not
	stop the others."""
	content = read_file(doc.file)
	doc.sha256 = hashlib.sha256(content.encode()).hexdigest()
	if frappe.db.exists(
		"ACH Return", {"sha256": doc.sha256, "name": ["!=", doc.name], "status": ["!=", "Draft"]}
	):
		frappe.throw(_("This file was processed already."), title=_(TITLE))
	known = codes()
	doc.set("entries", [])
	for found in parse_return_file(content):
		row = doc.append(
			"entries",
			{key: found[key] for key in ("kind", "code", "trace_number", "amount", "corrected_data")},
		)
		row.status = "Open"
		row.code_name = (known.get(found["code"]) or {}).get("name") or ""
		frappe.db.savepoint("ach_return_entry")
		try:
			act_on_entry(doc, row, found, known)
		except frappe.ValidationError as e:
			frappe.db.rollback(save_point="ach_return_entry")
			frappe.clear_last_message()
			review(row, _("It could not be done: {0}").format(str(e)))
		# The corrected details are in the return file (and a Bank Detail Change): the entry keeps
		# the last 4 characters, whatever path it took
		data = (row.corrected_data or "").strip()
		row.corrected_data = "*" * max(len(data) - 4, 0) + data[-4:]
	doc.status = "Review" if any(row.status == "Review" for row in doc.entries) else "Processed"
	doc.processed_on = now_datetime()
	doc.processed_by = frappe.session.user


def act_on_entry(doc, row, found, known):
	code = known.get(row.code)
	if not code or code["kind"] != row.kind:
		review(row, _("{0} is not a Nacha {1} code.").format(row.code, _(row.kind).lower()))
		return
	if row.kind == "Return" and code.get("answer"):
		review(row, _("{0} is a dishonored or contested return: check it with the bank.").format(row.code))
		return
	matches = original_entries(doc.bank_account, found, doc.received_on)
	if len(matches) != 1:
		review(
			row,
			_("No file of this bank account has an entry with trace number {0} and this amount.").format(
				row.trace_number
			)
			if not matches
			else _("More than one file of this bank account has trace number {0}.").format(row.trace_number),
		)
		return
	original = matches[0]
	row.bank_file = original["bank_file"]
	# One return of a file at a time: a second processing of the same entry waits for this one
	frappe.db.get_value("Bank File", row.bank_file, "name", for_update=True)
	key = (row.kind, row.bank_file, row.trace_number)
	if key in doc.flags.setdefault("entries_seen", set()):
		review(row, _("The entry with trace number {0} is in this file twice.").format(row.trace_number))
		return
	doc.flags.entries_seen.add(key)
	if row.kind == "Return" and returned_before(row.bank_file, row.trace_number, doc.name):
		review(
			row,
			_("The entry with trace number {0} of {1} was returned already.").format(
				row.trace_number, row.bank_file
			),
		)
		return
	row.party_bank_account = original.get("bank_account")
	row.source_doctype, row.source_name = original.get("doctype") or None, original.get("name") or None
	if row.party_bank_account:
		row.party_type, row.party = frappe.db.get_value(
			"Bank Account", row.party_bank_account, ["party_type", "party"]
		) or (None, None)
	if row.kind == "Return":
		act_on_return(doc, row, original, code)
	else:
		act_on_change(doc, row, code)


def returned_before(bank_file: str, trace_number: str, this_return: str) -> bool:
	# A reversal Journal Entry stays even when its return file is deleted
	journal_entry = frappe.qb.DocType("Journal Entry")
	# A locking read: it sees a reversal that another request committed
	if (
		frappe.qb.from_(journal_entry)
		.select(journal_entry.name)
		.where(journal_entry.docstatus == 1)
		.where(journal_entry.cheque_no == reversal_reference(trace_number, bank_file))
		.limit(1)
		.for_update()
		.run()
	):
		return True
	entry, parent = frappe.qb.DocType("ACH Return Entry"), frappe.qb.DocType("ACH Return")
	return bool(
		frappe.qb.from_(entry)
		.join(parent)
		.on(parent.name == entry.parent)
		.select(entry.name)
		.where(entry.bank_file == bank_file)
		.where(entry.trace_number == trace_number)
		.where(entry.kind == "Return")
		.where(entry.status == "Done")
		.where(parent.name != this_return)
		.limit(1)
		.run()
	)


def review(row, reason: str):
	row.status = "Review"
	row.action = reason


def stop_account(row):
	if row.party_bank_account:
		state = frappe.db.get_value("Bank Account", row.party_bank_account, "us_ach_state")
		values = {"us_ach_state": RETURNED, "us_ach_return_code": row.code}
		if state != RETURNED:
			values["us_ach_state_before_return"] = state or "None"
		frappe.db.set_value("Bank Account", row.party_bank_account, values, update_modified=False)


def act_on_return(doc, row, original, code):
	if original.get("prenote") or row.source_doctype == "Bank Account":
		stop_account(row)
		row.status = "Done"
		row.action = _(
			"Prenote returned ({0} {1}): bank account {2} is stopped until its details change or it is released."
		).format(row.code, code["name"], row.party_bank_account)
		return
	booked = booked_payment(row.source_doctype, row.source_name)
	if not booked:
		review(
			row,
			_("{0} {1} has no submitted payment to reverse yet.").format(
				_(row.source_doctype), row.source_name
			),
		)
		return
	if getdate(doc.received_on) < getdate(booked["entry"].posting_date):
		review(row, _("The return file is dated before the payment {0}.").format(booked["entry"].name))
		return
	rows, bank_amount = reversal_rows(
		booked, row, frappe.db.get_value("Bank Account", doc.bank_account, "account")
	)
	if flt(bank_amount, 2) != flt(row.amount, 2):
		review(
			row,
			_("The payment put {0} on the bank file, the bank returned {1}.").format(
				frappe.format(bank_amount, "Currency"), frappe.format(row.amount, "Currency")
			),
		)
		return
	reversal = make_reversal(doc, row, booked, rows, bank_amount)
	stop_account(row)
	row.document_type, row.document = "Journal Entry", reversal.name
	row.status = "Done"
	row.action = _(
		"Returned ({0} {1}): Journal Entry {2} reverses {3}; bank account {4} is stopped until its details change or it is released."
	).format(row.code, code["name"], reversal.name, booked["entry"].name, row.party_bank_account)


def booked_payment(doctype: str | None, name: str | None) -> dict | None:
	"""The submitted document that booked the payment: the Payment Entry itself, or the Journal
	Entry that records the order row of a Payment Request (with that row)."""
	if doctype == "Payment Entry":
		entry = frappe.get_doc("Payment Entry", name)
		return {"entry": entry} if entry.docstatus == 1 else None
	if doctype == "Payment Request":
		order_row = frappe.db.get_value(
			"Payment Order Reference",
			{"payment_request": name, "parenttype": "Payment Order", "docstatus": 1},
			["reference_doctype", "reference_name", "amount", "supplier", "payment_reference"],
			as_dict=True,
		)
		if (
			order_row
			and order_row.payment_reference
			and frappe.db.get_value("Journal Entry", order_row.payment_reference, "docstatus") == 1
		):
			return {
				"entry": frappe.get_doc("Journal Entry", order_row.payment_reference),
				"order_row": order_row,
			}
	return None


# The documents whose outstanding a reversal opens again; another reference (an order) becomes an
# unallocated amount of the party
OPEN_AGAIN = ("Purchase Invoice", "Sales Invoice", "Expense Claim", "Journal Entry")


def reversal_rows(booked: dict, row, bank_ledger: str) -> tuple[list[dict], float]:
	"""The rows that undo what the bank paid for the returned entry, and the bank amount. A Payment
	Entry: every row that it posted to the ledger, the other way round (the settled documents,
	the deducted taxes and the deductions), so the reversal undoes the payment exactly; the bank
	amount is what it posted to the bank ledger. A request order: only the row of the returned
	request."""
	entry = booked["entry"]
	if entry.doctype == "Payment Entry":
		rows, bank_amount = [], 0.0
		for gl in frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": entry.name, "is_cancelled": 0},
			fields=[
				"account",
				"party_type",
				"party",
				"cost_center",
				"against_voucher_type",
				"against_voucher",
				"debit_in_account_currency",
				"credit_in_account_currency",
			],
			order_by="creation, name",
		):
			debit, credit = flt(gl.debit_in_account_currency), flt(gl.credit_in_account_currency)
			if gl.account == bank_ledger:
				# Money out is a credit of the bank; a customer debit is a debit of it
				bank_amount += credit - debit
				continue
			reference = gl.against_voucher_type in OPEN_AGAIN and gl.against_voucher != entry.name
			rows.append(
				{
					"account": gl.account,
					"party_type": gl.party_type,
					"party": gl.party,
					"cost_center": gl.cost_center,
					"reference_type": gl.against_voucher_type if reference else None,
					"reference_name": gl.against_voucher if reference else None,
					# The other way round
					"debit": credit,
					"credit": debit,
				}
			)
		return rows, abs(bank_amount)
	order_row = booked["order_row"]
	account = next(
		(
			a.account
			for a in entry.accounts
			if a.party == order_row.supplier
			and a.reference_type == order_row.reference_doctype
			and a.reference_name == order_row.reference_name
		),
		None,
	)
	if not account:
		return [], 0
	reference = order_row.reference_doctype in OPEN_AGAIN
	return [
		{
			"account": account,
			"party_type": "Supplier",
			"party": order_row.supplier,
			"reference_type": order_row.reference_doctype if reference else None,
			"reference_name": order_row.reference_name if reference else None,
			"debit": 0.0,
			"credit": flt(order_row.amount),
		}
	], flt(order_row.amount)


def reversal_reference(trace_number: str, bank_file: str) -> str:
	"""The reference of the reversal of one entry of one file: one reversal for each entry."""
	return f"ACH RETURN {trace_number} {bank_file}"


def make_reversal(doc, row, booked, rows, bank_amount):
	"""A Bank Entry that undoes the payment: each row of the payment the other way round, and the
	money back to (or out of) the bank ledger."""
	entry = booked["entry"]
	bank_ledger = frappe.db.get_value("Bank Account", doc.bank_account, "account")
	accounts = [
		{
			"account": r["account"],
			"party_type": r.get("party_type"),
			"party": r.get("party"),
			"cost_center": r.get("cost_center"),
			"debit_in_account_currency": r["debit"],
			"credit_in_account_currency": r["credit"],
			"reference_type": r.get("reference_type"),
			"reference_name": r.get("reference_name"),
		}
		for r in rows
		if flt(r["debit"]) or flt(r["credit"])
	]
	# The bank row balances the entry: money back for a payment out, out again for a debit
	rest = sum(flt(r["debit"]) - flt(r["credit"]) for r in rows)
	accounts.append(
		{
			"account": bank_ledger,
			"bank_account": doc.bank_account,
			("credit_in_account_currency" if rest > 0 else "debit_in_account_currency"): abs(rest),
		}
	)
	if flt(abs(rest), 2) != flt(bank_amount, 2):
		frappe.throw(_("The reversal does not balance with the bank amount."), title=_(TITLE))
	journal_entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Bank Entry",
			"company": doc.company,
			"posting_date": doc.received_on,
			"cheque_no": reversal_reference(row.trace_number, row.bank_file),
			"cheque_date": doc.received_on,
			"user_remark": _("ACH return {0} ({1}) of {2} {3}, file {4}").format(
				row.code, row.code_name, _(entry.doctype), entry.name, doc.name
			),
			"accounts": accounts,
		}
	)
	journal_entry.insert()
	journal_entry.submit()
	return journal_entry


def act_on_change(doc, row, code):
	corrected = code.get("corrected") or {}
	if not corrected or not row.party_bank_account:
		review(
			row,
			_("Change {0} ({1}) needs a manual update of the party bank account.").format(
				row.code, code["name"]
			),
		)
		return
	data = row.corrected_data.ljust(29)
	values = {field: data[start - 1 : end].strip() for field, (start, end) in corrected.items()}
	change = ach.record_change_notice(
		row.party_bank_account,
		row.code,
		account_number=values.get("bank_account_no"),
		routing_number=values.get("branch_code"),
		reference=f"{doc.name} {row.trace_number}",
	)
	row.document_type, row.document = "Bank Detail Change", change.name
	row.status = "Done"
	row.action = _("Change {0} ({1}): Bank Detail Change {2} waits for approval.").format(
		row.code, code["name"], change.name
	)


@frappe.whitelist(methods=["POST"])
def release_returned_account(bank_account: str, reason: str) -> None:
	"""A user who checked a returned account with the party (for example after R01, insufficient
	funds) lets files pay it again; the reason stays on the account as a comment."""
	doc = frappe.get_doc("Bank Account", bank_account)
	doc.check_permission("write")
	if "Accounts Manager" not in frappe.get_roles() and "System Manager" not in frappe.get_roles():
		frappe.throw(
			_("Only an Accounts Manager releases a returned bank account."),
			frappe.PermissionError,
			title=_(TITLE),
		)
	if doc.get("us_ach_state") != RETURNED:
		frappe.throw(
			_("Bank account {0} is not stopped by an ACH return.").format(bank_account), title=_(TITLE)
		)
	if not (reason or "").strip():
		frappe.throw(_("Give the reason of the release."), title=_(TITLE))
	code = doc.get("us_ach_return_code")
	# Back to the state before the return (a prenote still waits its days)
	frappe.db.set_value(
		"Bank Account",
		bank_account,
		{
			"us_ach_state": doc.get("us_ach_state_before_return") or "None",
			"us_ach_return_code": None,
			"us_ach_state_before_return": None,
		},
		update_modified=False,
	)
	doc.add_comment("Info", _("Released after ACH return {0}: {1}").format(code or "", reason.strip()))


def read_file(file_url: str) -> str:
	file = frappe.get_doc("File", {"file_url": file_url})
	file.check_permission("read")
	content = file.get_content()
	return content.decode("ascii", errors="replace") if isinstance(content, bytes) else content


def reversed_payment_entries(company: str, tax_year: int | None = None) -> set[str]:
	"""The Payment Entries of the company that an ACH return reversed with a submitted Bank Entry:
	the payment did not reach the payee, so its withholding is not a tax withheld (the reversal
	undoes its ledger rows too). With `tax_year`, only a reversal in the year of the payment
	counts: a payment of December returned in January stays a payment of its year."""
	rows = frappe.get_all(
		"ACH Return Entry",
		filters={
			"source_doctype": "Payment Entry",
			"document_type": "Journal Entry",
			"document": ("is", "set"),
		},
		fields=["source_name", "document"],
	)
	found = set()
	for r in rows:
		entry = frappe.db.get_value(
			"Journal Entry", r.document, ["docstatus", "company", "posting_date"], as_dict=True
		)
		if not entry or entry.docstatus != 1 or entry.company != company:
			continue
		if tax_year is not None:
			paid_on = frappe.db.get_value("Payment Entry", r.source_name, "posting_date")
			if not paid_on or getdate(paid_on).year != getdate(entry.posting_date).year:
				continue
		found.add(r.source_name)
	return found


def payment_reversal_journals(company: str) -> set[str]:
	"""The Bank Entries that reverse a returned Payment Entry of the company. The 1099 engine leaves
	them out, and leaves out the returned payment itself in its year: a payment of December
	returned in January and paid again counts once, in the year of the payment that arrived."""
	rows = frappe.get_all(
		"ACH Return Entry",
		filters={
			"source_doctype": "Payment Entry",
			"document_type": "Journal Entry",
			"document": ("is", "set"),
		},
		pluck="document",
	)
	return {
		name
		for name in rows
		if frappe.db.get_value("Journal Entry", name, ["docstatus", "company"], as_dict=True)
		in ({"docstatus": 1, "company": company},)
	}
