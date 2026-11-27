"""PAY-01 to PAY-03: import the journal export of a payroll provider as one Journal Entry.

The providers do not publish the layout of their journal export on a page that the app can store
(DEC-187): the Payroll Provider Map holds the names of the columns of the company's own export (from
its header row) and maps each provider category (and department) to an account, a cost center and a
project, or leaves it out. A file of one payroll run makes one Journal Entry on the pay date; the run
key of the provider run is unique (PAY-02).
"""

import csv
import hashlib
import io
import re
from datetime import date, datetime

import frappe
from frappe import _
from frappe.utils import flt

IMPORT = "Payroll Journal Import"
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y")
# A number with groups of three digits and at most two decimals, with $, a sign, parentheses or CR
DIGITS = r"(\d{1,3}(,\d{3})+|\d+)(\.\d{1,2})?"
# One $ and one sign at most: a leading or trailing minus, parentheses or CR
AMOUNT = re.compile(
	rf"^(-?\$?{DIGITS}|\$-{DIGITS}|\$?{DIGITS}-|\$?{DIGITS} ?CR|\(\$?{DIGITS}\))$", re.IGNORECASE
)


def file_content(doc) -> tuple[bytes, str]:
	"""The content of the file of the import. The file must be attached to this import, or be a file
	of the user that is not attached, or one the user may read: an import never reads the private
	file of another document."""
	# Files with the same bytes share one URL: any File record of the URL that the user may use
	file = None
	for name in frappe.get_all(
		"File", filters={"file_url": doc.file}, pluck="name", order_by="creation desc"
	):
		candidate = frappe.get_doc("File", name)
		own = (candidate.attached_to_doctype == IMPORT and candidate.attached_to_name == doc.name) or (
			not candidate.attached_to_doctype and candidate.owner == frappe.session.user
		)
		if own or frappe.has_permission("File", "read", doc=candidate):
			file = candidate
			break
		file = file or False
	if file is None:
		frappe.throw(_("Attach the journal file again."), title=_("Payroll import"))
	if file is False:
		frappe.throw(_("You cannot read this file."), frappe.PermissionError, title=_("Payroll import"))
	content = file.get_content()
	if isinstance(content, str):
		content = content.encode("utf-8")
	return content, (file.file_name or doc.file).lower()


def cell(value) -> str:
	"""The text of a cell; a date cell of a spreadsheet as YYYY-MM-DD."""
	if isinstance(value, datetime | date):
		return value.strftime("%Y-%m-%d")
	return str(value if value is not None else "").strip()


def read_rows(content: bytes, name: str, header_row: int) -> tuple[list[dict], list[str]]:
	"""The rows of the file as {column: value} from the header row, and the header."""
	numbers = None
	try:
		if name.endswith(".xlsx"):
			from frappe.utils.xlsxutils import read_xlsx_file_from_attached_file

			table = read_xlsx_file_from_attached_file(fcontent=content)
		else:
			reader = csv.reader(io.StringIO(content.decode("utf-8-sig", errors="replace")))
			table, numbers = [], []
			for record in reader:
				table.append(record)
				# The line of the file where the record ends (a quoted cell can hold a line break)
				numbers.append(reader.line_num)
	except frappe.ValidationError:
		raise
	except Exception:
		frappe.throw(
			_("The file is not a CSV or an XLSX file. Export the journal again."), title=_("Payroll import")
		)
	if len(table) < header_row:
		frappe.throw(_("The file has no header row {0}.").format(header_row), title=_("Payroll import"))
	header = [cell(c) for c in table[header_row - 1]]
	twice = sorted({c for c in header if c and header.count(c) > 1})
	if twice:
		frappe.throw(
			_("The header row has these columns more than one time: {0}. Rename them in the file.").format(
				", ".join(twice)
			),
			title=_("Payroll import"),
		)
	rows = []
	for index, raw in enumerate(table[header_row:], start=header_row):
		number = numbers[index] if numbers else index + 1
		values = [cell(c) for c in raw]
		if not any(values):
			continue
		row = dict(zip(header, values + [""] * (len(header) - len(values)), strict=False))
		# The line number of the file, for the messages
		row["\0line"] = number
		rows.append(row)
	return rows, header


def amount(text: str, line: int | None = None) -> float:
	"""$1,234.50, (1,234.50), -1234.50, $-1,234.50, 1,234.50- and 1,234.50 CR."""
	text = (text or "").strip()
	if not text:
		return 0.0
	number = re.sub(r"[^\d.]", "", text)
	if not AMOUNT.match(text):
		frappe.throw(
			_("Line {0}: {1} is not an amount.").format(line or "?", frappe.bold(text)),
			title=_("Payroll import"),
		)
	negative = "-" in text or (text.startswith("(") and text.endswith(")")) or text.upper().endswith("CR")
	value = flt(number, 2)
	return -value if negative else value


def parse_date(text: str):
	for fmt in DATE_FORMATS:
		try:
			return datetime.strptime(text.strip(), fmt).date()
		except ValueError:
			continue
	frappe.throw(
		_("The date {0} of the file is not a date (use YYYY-MM-DD or MM/DD/YYYY).").format(text),
		title=_("Payroll import"),
	)


def column(row: dict, name: str | None) -> str:
	return row.get(name, "") if name else ""


def map_row(provider_map, category: str, department: str):
	"""The row of the map for the category: a row for the department first, then a row for any
	department."""
	key = category.strip().lower()
	rows = [r for r in provider_map.rows if r.provider_category.strip().lower() == key]
	for r in rows:
		if r.department and r.department.strip().lower() == (department or "").strip().lower():
			return r
	return next((r for r in rows if not r.department), None)


def check_columns(provider_map, header: list):
	needed = [provider_map.date_column, provider_map.category_column]
	needed += (
		[provider_map.amount_column]
		if provider_map.amount_column
		else [provider_map.debit_column, provider_map.credit_column]
	)
	optional = [
		provider_map.run_column,
		provider_map.department_column,
		provider_map.employee_column,
		provider_map.project_column,
	]
	for col in needed + optional:
		if col and col not in header:
			frappe.throw(
				_("The file has no column {0}. The map names the columns of the header row {1}.").format(
					frappe.bold(col), provider_map.header_row or 1
				),
				title=_("Payroll import"),
			)


def parse(doc) -> dict:
	"""Read the file of an import with its map: {pay_date, run_label, run_key, lines, totals}."""
	provider_map = frappe.get_doc("Payroll Provider Map", doc.provider_map)
	if provider_map.company != doc.company:
		frappe.throw(
			_("The provider map {0} is for another company.").format(provider_map.name),
			title=_("Payroll import"),
		)
	content, name = file_content(doc)
	header_row = int(provider_map.header_row or 1)
	rows, header = read_rows(content, name, header_row)
	check_columns(provider_map, header)
	if not rows:
		frappe.throw(
			_("The file has no lines under the header row. Check the Header Row of the provider map."),
			title=_("Payroll import"),
		)
	dates = {
		parse_date(column(r, provider_map.date_column)) for r in rows if column(r, provider_map.date_column)
	}
	if len(dates) != 1:
		frappe.throw(
			_("The file has no pay date, or more than one: import one payroll run at a time."),
			title=_("Payroll import"),
		)
	runs = {column(r, provider_map.run_column) for r in rows} - {""} if provider_map.run_column else set()
	if len(runs) > 1:
		frappe.throw(
			_("The file has more than one payroll run: import one run at a time."), title=_("Payroll import")
		)
	pay_date = dates.pop()
	lines, unmapped, projects = [], set(), {}
	for r in rows:
		number = r["\0line"]
		category = column(r, provider_map.category_column).strip()
		department = column(r, provider_map.department_column).strip()
		if provider_map.amount_column:
			value = amount(column(r, provider_map.amount_column), number)
			debit, credit = max(value, 0.0), max(-value, 0.0)
		else:
			debit = amount(column(r, provider_map.debit_column), number)
			credit = amount(column(r, provider_map.credit_column), number)
		# A negative debit is a credit, a negative credit a debit
		debit, credit = max(debit, 0.0) + max(-credit, 0.0), max(credit, 0.0) + max(-debit, 0.0)
		if not debit and not credit:
			continue
		if not category:
			# An amount with no category is not left out without a word
			unmapped.add(_("no category on line {0}").format(number))
			continue
		target = map_row(provider_map, category, department)
		if not target:
			unmapped.add(f"{category} ({department})" if department else category)
			continue
		if target.ignore:
			continue
		project = target.project
		value = column(r, provider_map.project_column)
		if value:
			if value not in projects:
				# The file names a project by its ID or its name
				projects[value] = frappe.db.exists("Project", value) or frappe.db.get_value(
					"Project", {"project_name": value, "company": doc.company}
				)
			project = projects[value]
			if not project or frappe.get_cached_value("Project", project, "company") != doc.company:
				frappe.throw(
					_(
						"Line {0}: project {1} is not a project of {2}. Correct the file or the project."
					).format(number, value, doc.company),
					title=_("Payroll import"),
				)
		lines.append(
			{
				"provider_category": category,
				"department": department,
				"employee": column(r, provider_map.employee_column),
				"account": target.account,
				"cost_center": target.cost_center,
				"project": project or None,
				"debit": debit,
				"credit": credit,
			}
		)
	if unmapped:
		frappe.throw(
			_("Map these categories of the file in {0}: {1}.").format(
				frappe.get_desk_link("Payroll Provider Map", provider_map.name), ", ".join(sorted(unmapped))
			),
			title=_("Payroll import"),
		)
	if not lines:
		frappe.throw(
			_(
				"The file has no amounts to import. Check the amount columns and the Ignore rows of the provider map."
			),
			title=_("Payroll import"),
		)
	total_debit = flt(sum(line["debit"] for line in lines), 2)
	total_credit = flt(sum(line["credit"] for line in lines), 2)
	if total_debit != total_credit:
		frappe.throw(
			_("The debits ({0}) and the credits ({1}) of the file are not equal.").format(
				frappe.format(total_debit, {"fieldtype": "Currency"}),
				frappe.format(total_credit, {"fieldtype": "Currency"}),
			),
			title=_("Payroll import"),
		)
	if runs:
		label = runs.pop()
	else:
		# No run column: the run is the pay date and the content of its lines, so a new download or
		# a save in a spreadsheet of the same run gives the same key
		canonical = sorted(
			(
				line["provider_category"],
				line["department"],
				line["employee"],
				line["project"] or "",
				f"{line['debit']:.2f}",
				f"{line['credit']:.2f}",
			)
			for line in lines
		)
		label = f"{pay_date}:{hashlib.sha256(repr(canonical).encode()).hexdigest()[:16]}"
	# The key does not use the provider label of the map (a user can change it): one run of a
	# company is one import, whatever map reads it
	key = hashlib.sha256(f"{doc.company}\n{label}".encode()).hexdigest()
	return {
		"pay_date": pay_date,
		"run_label": label,
		"run_key": key,
		"lines": lines,
		"total_debit": total_debit,
		"total_credit": total_credit,
	}


def journal_rows(lines: list, company: str) -> list:
	"""The Journal Entry rows: one for each account, cost center, project and side (PAY-03: the
	lines of a project stay apart)."""
	default_cc = frappe.get_cached_value("Company", company, "cost_center")
	grouped = {}
	for line in lines:
		key = (line.account, line.cost_center or default_cc, line.project or None)
		debit, credit = grouped.get(key, (0.0, 0.0))
		grouped[key] = (flt(debit + flt(line.debit), 2), flt(credit + flt(line.credit), 2))
	rows = []
	for (account, cost_center, project), (debit, credit) in grouped.items():
		for side, value in (("debit_in_account_currency", debit), ("credit_in_account_currency", credit)):
			if value:
				rows.append({"account": account, "cost_center": cost_center, "project": project, side: value})
	return rows
