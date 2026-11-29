"""Positive Pay check issue files (PP-01 to PP-03).

The next file of a bank account holds:
- an Issue record for each issued check that no submitted file holds as an issue yet;
- a Void record for each check that a submitted file holds as an issue and that is cancelled now
  (voided, spoiled, lost, stale), once.
A check cancelled before any file held it is never sent (DEC-074). The file is stored through core
`store_bank_file`, so the SHA-256 and the Bank File Manager rule of core C5 apply. A file whose
Bank File was downloaded or sent cannot be cancelled, and its records count as sent even if it was.
"""

import csv
import io

import frappe
from frappe import _
from frappe.utils import cstr, flt, getdate, nowdate

from usa_compliance.scope import applies
from usa_compliance.sources import load_data

TITLE = "Positive Pay"
FORMAT = "Positive Pay"
DATE_FORMATS = {"MMDDYY": "%m%d%y", "MMDDYYYY": "%m%d%Y", "MM/DD/YYYY": "%m/%d/%Y", "YYYYMMDD": "%Y%m%d"}
# Fields that a fixed-width file may cut to fit; any other value that does not fit stops the file
TRUNCATABLE = ("payee", "memo")
# A Bank File in these states may be at the bank: its records count as sent
SENT_STATES = ("Downloaded", "Sent")


def lock_bank_account(bank_account: str):
	"""One Positive Pay file at a time for the bank account: lock its row until the transaction ends."""
	frappe.db.get_value("Bank Account", bank_account, "name", for_update=True)


def sent_records_query(bank_account: str, kind: str):
	"""The checks that a submitted file of the bank account holds as `kind`, with the cancelled
	files whose Bank File was downloaded or sent: a subquery."""
	record, ppf = frappe.qb.DocType("Positive Pay File Record"), frappe.qb.DocType("Positive Pay File")
	bank_file = frappe.qb.DocType("Bank File")
	return (
		frappe.qb.from_(record)
		.join(ppf)
		.on(ppf.name == record.parent)
		.left_join(bank_file)
		.on(bank_file.name == ppf.bank_file)
		.select(record.cheque)
		.where(ppf.bank_account == bank_account)
		.where(record.kind == kind)
		.where((ppf.docstatus == 1) | ((ppf.docstatus == 2) & bank_file.status.isin(SENT_STATES)))
	)


def next_records(bank_account: str, for_user: bool = False) -> list[dict]:
	"""The records of the next file, read in one query: the issued checks that no file holds as an
	issue, and the cancelled checks that a file holds as an issue but not yet as a void. For the
	page (`for_user`), only the checks the user may read (user permissions)."""
	cheque = frappe.qb.DocType("Cheque")
	issued = sent_records_query(bank_account, "Issue")
	voided = sent_records_query(bank_account, "Void")
	cheques = (
		frappe.qb.from_(cheque)
		.select(
			cheque.name,
			cheque.cheque_no,
			cheque.cheque_date,
			cheque.amount,
			cheque.party_name,
			cheque.status,
			cheque.modified,
		)
		.where(cheque.bank_account == bank_account)
		.where(cheque.docstatus != 0)
		.where(
			((cheque.status == "Issued") & cheque.name.notin(issued))
			| ((cheque.status == "Cancelled") & cheque.name.isin(issued) & cheque.name.notin(voided))
		)
		.orderby(cheque.cheque_no)
		.run(as_dict=True)
	)
	if for_user and cheques:
		readable = set(
			frappe.get_list(
				"Cheque", filters={"name": ["in", [c.name for c in cheques]]}, pluck="name", limit=0
			)
		)
		cheques = [c for c in cheques if c.name in readable]
	return [
		{
			"cheque": c.name,
			"kind": "Issue" if c.status == "Issued" else "Void",
			"cheque_no": c.cheque_no,
			"cheque_date": c.cheque_date,
			# A cancelled check cannot change after its cancel, so its last change is the void
			"void_date": getdate(c.modified) if c.status == "Cancelled" else None,
			"amount": c.amount,
			"payee": c.party_name,
		}
		for c in cheques
	]


def allow_void_of_reported_cheque(doc, method=None):
	"""A Positive Pay record keeps the check it reported; it must not stop the void of the check."""
	doc.ignore_linked_doctypes = (
		*(doc.get("ignore_linked_doctypes") or ()),
		"Positive Pay File",
		"Positive Pay File Record",
	)


def check_bank_account(bank_account: str):
	# Not the cached document: it may predate the custom fields of the app
	bank = frappe.get_doc("Bank Account", bank_account)
	if not bank.is_company_account or not applies(bank.company, "checks"):
		frappe.throw(
			_("Positive Pay is for a bank account of a company in the United States, with Checks turned on."),
			title=_(TITLE),
		)
	return bank


def amount_text(amount, amount_format: str) -> str:
	value = f"{flt(amount):.2f}"
	return value.replace(".", "") if amount_format == "Implied decimal" else value


def record_date(template, record):
	"""The date of a record: the check date, or the void date for a void record when the
	template asks for it (First Horizon: "Date of the issue or void")."""
	if record.kind == "Void" and template.get("void_record_date") == "Void date" and record.get("void_date"):
		return record.void_date
	return record.cheque_date


# The fields of the company bank account that a Positive Pay file reads
BANK_FIELDS = ("bank_account_no", "us_routing_number")


def record_values(template, bank, record) -> dict:
	return {
		"account_number": bank.bank_account_no or "",
		"routing_number": bank.us_routing_number or "",
		"bank_code": template.bank_code or "",
		"check_number": check_number_text(record.cheque_no),
		"amount": amount_text(record.amount, template.amount_format),
		"issue_date": getdate(record_date(template, record)).strftime(DATE_FORMATS[template.date_format]),
		"payee": record.payee or "",
		"memo": "",
		"record_type": template.issue_code if record.kind == "Issue" else template.void_code,
	}


def check_number_text(cheque_no) -> str:
	"""The check number without leading zeros; a number with other characters stops the file."""
	text = cstr(cheque_no).strip()
	if not text.isdigit():
		frappe.throw(
			_(
				"Check number {0} is not a number. A Positive Pay file holds check numbers of digits only."
			).format(frappe.bold(text)),
			title=_(TITLE),
		)
	return str(int(text))


def delimited_value(value: str, row) -> str:
	"""A value of a delimited file; a template field with a length is a maximum, as in a fixed file."""
	if row.length and len(value) > row.length:
		if row.field in TRUNCATABLE:
			return value[: row.length]
		frappe.throw(
			_("{0} {1} has more than the {2} characters of the Positive Pay file.").format(
				row.title or row.field, value, row.length
			),
			title=_(TITLE),
		)
	return value


def fixed_value(value: str, row) -> str:
	if len(value) > row.length:
		if row.field not in TRUNCATABLE:
			frappe.throw(
				_("{0} {1} does not fit in {2} positions of the Positive Pay file.").format(
					row.title or row.field, value, row.length
				),
				title=_(TITLE),
			)
		return value[: row.length]
	fill = "0" if row.pad == "Zero" else " "
	return value.rjust(row.length, fill) if row.align == "Right" else value.ljust(row.length, fill)


def required_fields(template) -> set[str]:
	"""The fields that the bank specification of the template's preset marks mandatory."""
	if not template.get("preset"):
		return set()
	# SRC: SRC-BNK-11 (data/positive_pay_presets.json, required_fields of a preset)
	presets = load_data("positive_pay_presets")["tables"]["presets"]
	preset = next((p for p in presets if p["preset"] == template.preset), None)
	return set((preset or {}).get("required_fields") or [])


def render(template, bank, records) -> str:
	"""The text of the file in the layout of the template; each line ends with a line feed."""
	fields = sorted(template.fields, key=lambda r: (r.start or 0, r.idx))
	values = [record_values(template, bank, r) for r in records]
	required = required_fields(template)
	for row in fields:
		if row.field in required and any(not v[row.field] for v in values):
			frappe.throw(
				_(
					"The Positive Pay file of {0} needs {1} on each record. Set it (the bank code on the template, the routing and account numbers on the bank account, the payee on the check)."
				).format(template.name, row.title or row.field),
				title=_(TITLE),
			)
	if template.layout == "Fixed width":
		lines = []
		for row_values in values:
			line, position = "", 1
			for row in fields:
				line += " " * (row.start - position) + fixed_value(row_values[row.field], row)
				position = row.start + row.length
			lines.append(line)
		text = "".join(line + "\n" for line in lines)
	else:
		out = io.StringIO()
		writer = csv.writer(out, delimiter=template.delimiter or ",", lineterminator="\n")
		if template.header_row:
			writer.writerow([row.title or row.field for row in fields])
		for row_values in values:
			writer.writerow([delimited_value(row_values[row.field], row) for row in fields])
		text = out.getvalue()
	if template.trailer:
		issues = [r for r in records if r.kind == "Issue"]
		total = amount_text(sum(flt(r.amount) for r in issues), template.amount_format)
		text += template.trailer.format(count=len(records), total=total) + "\n"
	return text


def validate_earlier_files_downloaded(bank_account: str):
	"""A submitted file counts as sent: one never downloaded must go to the bank, or be cancelled,
	before the next file, so a void in it is not lost."""
	ppf, bank_file = frappe.qb.DocType("Positive Pay File"), frappe.qb.DocType("Bank File")
	waiting = (
		frappe.qb.from_(ppf)
		.join(bank_file)
		.on(bank_file.name == ppf.bank_file)
		.select(ppf.name)
		.where((ppf.bank_account == bank_account) & (ppf.docstatus == 1) & (bank_file.status == "Created"))
		.limit(1)
		.run()
	)
	if waiting:
		frappe.throw(
			_(
				"Positive Pay file {0} is not downloaded yet. Download it and send it to the bank, or cancel it, first."
			).format(waiting[0][0]),
			title=_(TITLE),
		)


@frappe.whitelist(methods=["POST"])
def make_positive_pay_file(bank_account: str) -> str:
	"""Make and submit the next Positive Pay File of the bank account; return its name."""
	frappe.has_permission("Bank Account", "read", doc=bank_account, throw=True)
	check_bank_account(bank_account)
	frappe.has_permission("Positive Pay File", "submit", throw=True)
	lock_bank_account(bank_account)
	validate_earlier_files_downloaded(bank_account)
	records = next_records(bank_account)
	if not records:
		frappe.throw(
			_("No check was issued or voided since the last Positive Pay file of {0}.").format(bank_account),
			title=_(TITLE),
		)
	doc = frappe.get_doc({"doctype": "Positive Pay File", "bank_account": bank_account, "records": records})
	# Only this function makes a file: the controller rebuilds each record from its check
	doc.flags.from_make_positive_pay_file = True
	# A void record links a cancelled check, which the link check of Frappe refuses; the controller
	# checks the bank account, the template and each record instead
	doc.flags.ignore_links = True
	doc.insert()
	doc.submit()
	return doc.name


SEND_EACH_BUSINESS_DAY = "Each business day"


def make_scheduled_files():
	"""Daily job, Monday to Friday: the next Positive Pay File of each company bank account whose
	send rule is "Each business day", when checks were issued or voided since its last file. An
	account whose earlier file waits for its download gets no new file (the page says so). A disabled
	account gets its file while a void of its checks is due, so the void reaches the bank (DEC-133)."""
	if getdate(nowdate()).weekday() >= 5:
		return
	for name in frappe.get_all(
		"Bank Account",
		filters={
			"is_company_account": 1,
			"us_positive_pay_send_rule": SEND_EACH_BUSINESS_DAY,
			"us_positive_pay_template": ("is", "set"),
		},
		pluck="name",
		order_by="name",
	):
		if not applies(frappe.db.get_value("Bank Account", name, "company"), "checks"):
			continue
		records = next_records(name)
		if not records or has_file_waiting(name):
			continue
		if frappe.db.get_value("Bank Account", name, "disabled") and not any(
			record.get("kind") == "Void" for record in records
		):
			continue
		# A file that fails leaves no trace, and the next account still gets its file
		frappe.db.savepoint("positive_pay_file")
		try:
			make_positive_pay_file(name)
		except Exception:
			frappe.db.rollback(save_point="positive_pay_file")
			frappe.log_error(title=_("Positive Pay file of {0} not made").format(name))


def has_file_waiting(bank_account: str) -> bool:
	try:
		validate_earlier_files_downloaded(bank_account)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return True
	return False


@frappe.whitelist(methods=["GET"])
def get_positive_pay(company: str, bank_account: str | None = None) -> dict:
	"""The Positive Pay page: the checks waiting for the next file, the checks in files, the files."""
	frappe.has_permission("Company", "read", company, throw=True)
	if not applies(company, "checks"):
		return {"applies": False}
	accounts = frappe.get_list(
		"Bank Account",
		{"company": company, "is_company_account": 1},
		["name", "us_positive_pay_template", "disabled"],
		order_by="name asc",
	)
	# A disabled account stays on the page while checks of it wait for a file: a void must still
	# reach the bank
	accounts = [a for a in accounts if not a.disabled or next_records(a.name)]
	# Shown on the page only; the actions check the rights again
	can_make = frappe.has_permission("Positive Pay File", "submit")
	can_download = frappe.has_permission("Bank File", "read")
	result = {
		"applies": True,
		"bank_accounts": [a.name for a in accounts],
		"rows": [],
		"files": [],
		"template": None,
		"can_make": bool(can_make),
		"can_download": bool(can_download),
	}
	account = next((a for a in accounts if a.name == bank_account), None)
	if not account:
		return result
	result["template"] = account.us_positive_pay_template
	if frappe.has_permission("Cheque", "read"):
		result["rows"] = [{**r, "file": None} for r in next_records(account.name, for_user=True)]
	# The files are for the roles that read them (not Accounts User)
	if not frappe.has_permission("Positive Pay File", "read"):
		return result
	files = frappe.get_list(
		"Positive Pay File",
		filters={"bank_account": account.name, "docstatus": 1},
		fields=["name", "creation", "issue_count", "void_count", "total_amount", "bank_file"],
		order_by="creation desc",
		limit=50,
	)
	statuses = dict(
		frappe.get_all(
			"Bank File",
			{"name": ("in", [f.bank_file for f in files] or [""])},
			["name", "status"],
			as_list=True,
		)
	)
	for f in files:
		f["status"] = statuses.get(f.bank_file)
	result["files"] = files
	record = frappe.qb.DocType("Positive Pay File Record")
	if files:
		result["rows"] += (
			frappe.qb.from_(record)
			.select(
				record.cheque,
				record.kind,
				record.cheque_no,
				record.cheque_date,
				record.amount,
				record.payee,
				record.parent.as_("file"),
			)
			.where(record.parent.isin([f.name for f in files]))
			.orderby(record.parent, order=frappe.qb.desc)
			.orderby(record.idx)
			.run(as_dict=True)
		)
	return result
