"""1099 filing (INF-07, INF-08, INF-10, INF-11): lock a year, export the IRIS CSV, correct a form.

The IRIS CSV follows the IRS template of the tax year (data/iris_csv_templates.json). The template
of tax year 2026 is not posted (owner step X12): the app uses the TY2025 columns, marks each file
as provisional, and the workbench says so.
"""

import csv
import io
import json
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime
from frappe.utils.password import get_decrypted_password

from usa_compliance.sources import load_data
from usa_compliance.us_information_returns import boxes, engine

YEAR = "US 1099 Filing Year"
RECORD = "US 1099 Form Record"
SUBMISSION = "IRIS Submission"
TITLE = "1099"
PROVISIONAL_NOTE = (
	"Columns of the IRS template of tax year {0}; the template of tax year {1} is not posted yet "
	"(owner step X12). Check the columns against the template of the IRIS Taxpayer Portal before the upload."
)


def filing_year(company: str, tax_year: int, create: bool = False):
	name = frappe.db.get_value(YEAR, {"company": company, "tax_year": tax_year})
	if name:
		return frappe.get_doc(YEAR, name)
	if not create:
		return None
	return frappe.get_doc({"doctype": YEAR, "company": company, "tax_year": tax_year}).insert()


@frappe.whitelist(methods=["POST"])
def lock_year(company: str, tax_year: int) -> dict:
	"""INF-07: freeze the Ready forms of the year as form records. Exceptions stay out and are
	counted; fix them and lock again adds them (a locked form is never changed)."""
	frappe.only_for(("Tax Manager", "System Manager"))
	frappe.has_permission("Company", "read", company, throw=True)
	tax_year = cint(tax_year)
	if not company_ein(company):
		# Each form prints the payer TIN in full; a lock keeps it (DEC-047).
		frappe.throw(
			_("Set the EIN on the company {0} before you lock the forms.").format(company),
			title=_(TITLE),
		)
	year = filing_year(company, tax_year, create=True)
	# A Filed year still takes a late original form (a payee missed before); the forms that are
	# used (in a submission or furnished) never change, so a lock only adds or refreshes unused forms.
	refresh, remove, exceptions = changes(year)
	# A rejected form stays (it is in a submission) as Withdrawn: the IRS holds no form of it, and
	# a later lock files it again if the books support it again
	withdrawn = [r for r in remove if r.status == "Rejected"]
	for record in withdrawn:
		frappe.db.set_value(RECORD, record.name, "status", "Withdrawn")
	remove = [r for r in remove if r.status != "Rejected"]
	for record in remove:
		# Not used: the books no longer support the form (below the threshold, or no payment)
		frappe.delete_doc(RECORD, record.name, ignore_permissions=True, force=True)
	added = 0
	for row, record in refresh:
		if record and record.status in ("Rejected", "Withdrawn"):
			refresh_rejected(year, row, record)
			added += 1
			continue
		if record:
			# Not filed, not furnished and not in a submission: the form takes the new values.
			frappe.delete_doc(RECORD, record.name, ignore_permissions=True, force=True)
		make_record(year, row)
		added += 1
	if year.status != "Filed" or added:
		year.db_set(
			{
				"status": "Locked",
				"locked_on": now_datetime(),
				"locked_by": frappe.session.user,
				"payer_tin": company_ein(company),
			}
		)
	if withdrawn and not added:
		# The last open form was withdrawn: the year may be Filed now
		update_year_status(year.name)
	return {
		"added": added,
		"removed": len(remove) + len(withdrawn),
		"exceptions": exceptions,
		"filing_year": year.name,
	}


def changes(year, results: list | None = None) -> tuple[list, list, int]:
	"""What a lock of the year changes: the Ready engine rows with no form or with an unused form
	that the books changed, the unused forms that no Ready row supports now, and the count of
	exceptions."""
	locked = {
		(r.party, r.form): r
		for r in frappe.get_all(
			RECORD,
			{"filing_year": year.name, "original": ("is", "not set")},
			[
				"name",
				"party",
				"form",
				"status",
				"submission",
				"furnished_on",
				"boxes",
				"federal_withheld",
				"legal_name",
				"tin_type",
				"tin_masked",
				"address",
				"state_rows",
			],
		)
	}
	refresh, ready, exceptions = [], set(), 0
	results = engine.results(year.company, year.tax_year) if results is None else [dict(r) for r in results]
	# INF-11: the state rows of a payee go on one form only (a filed form that has them, else its
	# 1099-NEC, else its first form), so a payee with two forms does not report them two times
	# A used form (filed, furnished or in a submission) that carries the state rows keeps them: a
	# later form of the payee gets none. A corrected form carries the rows of its latest version
	# (a Zero correction carries none).
	latest = {}
	for version in frappe.get_all(
		RECORD,
		{"filing_year": year.name, "original": ("is", "set")},
		["original", "version", "state_rows"],
		order_by="version asc",
	):
		latest[version.original] = version.state_rows
	state_form = {}
	for (party, form), record in locked.items():
		if is_unused(record) or record.status in ("Rejected", "Withdrawn"):
			continue
		rows = (
			latest.get(record.name, record.state_rows) if record.status == "Corrected" else record.state_rows
		)
		if any(flt(r.get("tax")) or flt(r.get("income")) for r in json.loads(rows or "[]")):
			state_form[party] = form
	used_state = set(state_form)
	for row in results:
		record = locked.get((row["party"], row["form"]))
		if record and not is_unused(record) and record.status not in ("Rejected", "Withdrawn"):
			# A used form that has no state rows cannot take them now
			continue
		if row["status"] == engine.STATUS_READY and row["party"] not in used_state:
			current = state_form.get(row["party"])
			if current is None or (row["form"] == "1099-NEC" and current != "1099-NEC"):
				state_form[row["party"]] = row["form"]
	for row in results:
		if row["status"] == engine.STATUS_READY and state_form.get(row["party"]) != row["form"]:
			row["state_rows"] = []
	for row in results:
		if row["status"] == engine.STATUS_EXCEPTION:
			exceptions += 1
		if row["status"] != engine.STATUS_READY:
			continue
		key = (row["party"], row["form"])
		ready.add(key)
		record = locked.get(key)
		if record and not is_open_and_changed(record, row, year.tax_year, year):
			continue
		refresh.append((row, record))
	remove = [r for key, r in locked.items() if key not in ready and is_unused(r)]
	# A rejected form that no Ready row supports now is not filed again as it was: it is withdrawn
	remove += [r for key, r in locked.items() if key not in ready and r.status == "Rejected"]
	return refresh, remove, exceptions


def record_values(year, row: dict) -> dict:
	"""The values of a form record from an engine row and the payee profile."""
	profile = frappe.get_doc("Payee Tax Profile", row["profile"])
	amounts = {
		boxes.form_box_of_year(row["form"], box, year.tax_year): amount
		for box, amount in row["amounts"].items()
	}
	return {
		"payee_profile": profile.name,
		"legal_name": profile.legal_name,
		"payer_tin": company_ein(year.company),
		"tin_type": profile.tin_type,
		"tin": get_decrypted_password("Payee Tax Profile", profile.name, "tin", raise_exception=False),
		"tin_masked": profile.tin_masked,
		"address": payee_address(profile),
		"boxes": json.dumps(amounts, sort_keys=True),
		"federal_withheld": row["withheld"],
		"state_rows": json.dumps(
			row["state_rows"] if "state_rows" in row else state_rows(year, row, profile)
		),
		"second_tin_notice": int(
			any(b.kind == "Second" and b.company in (year.company, None, "") for b in profile.b_notices)
		),
	}


def make_record(
	year, row: dict, original: str | None = None, version: int = 1, correction_kind: str | None = None
) -> str:
	doc = frappe.get_doc(
		{
			"doctype": RECORD,
			"filing_year": year.name,
			"company": year.company,
			"tax_year": year.tax_year,
			"form": row["form"],
			"party_type": "Supplier",
			"party": row["party"],
			**record_values(year, row),
			"version": version,
			"original": original,
			"correction_kind": correction_kind,
			"status": "Ready",
		}
	)
	doc.insert(ignore_permissions=True)
	doc.db_set("record_id", record_id(doc))
	return doc.name


def refresh_rejected(year, row: dict, record) -> None:
	"""A form that the IRS rejected is filed again: it takes the values of the books now and keeps
	its record, its submission history and its status."""
	doc = frappe.get_doc(RECORD, record.name)
	doc.update(record_values(year, row))
	# A withdrawn form that the books support again is filed again
	doc.status = "Rejected"
	doc.flags.ignore_permissions = True
	doc.save()


def is_unused(record) -> bool:
	"""A locked form that nothing has used yet: not in a submission, no Copy B furnished."""
	return record.status == "Ready" and not record.submission and not record.furnished_on


def payee_address(profile) -> str:
	return "\n".join(
		line for line in [profile.address_line1, f"{profile.city}, {profile.state} {profile.pincode}"] if line
	)


def is_open_and_changed(record, row, tax_year: int, year=None) -> bool:
	"""A locked form that nothing has used yet, or that the IRS rejected, whose amounts (review
	P03-3) or payee (name, TIN, address, state rows) changed since the lock."""
	if record.status == "Withdrawn":
		return True
	if not (is_unused(record) or record.status == "Rejected"):
		return False
	amounts = {boxes.form_box_of_year(row["form"], b, tax_year): flt(a, 2) for b, a in row["amounts"].items()}
	kept = {b: flt(a, 2) for b, a in json.loads(record.boxes or "{}").items()}
	if amounts != kept or flt(row["withheld"], 2) != flt(record.federal_withheld, 2):
		return True
	profile = frappe.get_doc("Payee Tax Profile", row["profile"])
	payee = (profile.legal_name, profile.tin_type, profile.tin_masked, payee_address(profile))
	if payee != (record.legal_name, record.tin_type, record.tin_masked, record.address):
		return True
	# A TIN with other digits and the same last 4
	tin = get_decrypted_password("Payee Tax Profile", profile.name, "tin", raise_exception=False)
	if tin != get_decrypted_password(RECORD, record.name, "tin", raise_exception=False):
		return True
	if year is None:
		return False
	rows = row["state_rows"] if "state_rows" in row else state_rows(year, row, profile)
	return json.loads(json.dumps(rows)) != json.loads(record.state_rows or "[]")


def record_id(doc) -> str:
	"""A record ID that is unique in the company and stays the same for the form and its
	corrections (the original's)."""
	return re.sub(r"[^A-Za-z0-9]", "", f"{doc.tax_year}{doc.form}{doc.original or doc.name}")[:20]


def state_rows(year, row, profile) -> list[dict]:
	"""INF-11: the state of a state withholding rule of the payee, with the state income and tax."""
	from usa_compliance.us_payee_tax.withholding import RULE

	if not profile.state_withholding_rule:
		return []
	rule = frappe.get_cached_doc(RULE, profile.state_withholding_rule)
	from usa_compliance.us_banking.returns import reversed_payment_entries

	# A payment that the bank returned (ACH-03) withholds nothing, as in the federal box
	returned = sorted(reversed_payment_entries(year.company))
	withheld = frappe.get_all(
		"Tax Withholding Entry",
		{
			"party_type": "Supplier",
			"party": row["party"],
			"tax_withholding_category": rule.tax_withholding_category,
			"company": year.company,
			"docstatus": 1,
			"withholding_date": ["between", engine.year_range(year.tax_year)],
			"status": ("!=", "Duplicate"),
			**({"parent": ("not in", returned)} if returned else {}),
		},
		[{"SUM": "withholding_amount", "as": "tax"}, {"SUM": "taxable_amount", "as": "income"}],
	)
	if not withheld or not withheld[0].tax:
		return []
	return [
		{
			"state": rule.state,
			"state_id": "",
			"income": flt(withheld[0].income, 2),
			"tax": flt(withheld[0].tax, 2),
		}
	]


# IRIS CSV ---------------------------------------------------------------------------------------


def template(form: str, tax_year: int) -> tuple[dict, bool]:
	"""The template of the tax year, else the latest earlier one (provisional)."""
	# SRC: SRC-IRS-90 TY2025 template formatting guidelines (data/iris_csv_templates.json)
	rows = [
		r for r in load_data("iris_csv_templates")["rows"] if r["form"] == form and r["tax_year"] <= tax_year
	]
	if not rows:
		frappe.throw(_("No IRIS CSV template of {0} is stored.").format(form), title=_(TITLE))
	best = max(rows, key=lambda r: r["tax_year"])
	return best, best["tax_year"] != tax_year


def limits() -> dict:
	# SRC: SRC-IRS-15 p5717.pdf pages 20 and 28 (data/iris_portal.json)
	return {row["limit"]: row["value"] for row in load_data("iris_portal")["rows"]}


def cfsf_states() -> set[str]:
	# SRC: SRC-IRS-16 p5718.pdf page 65 table 9-1 (data/cfsf_states.json, DEC-042)
	return {row["state"] for row in load_data("cfsf_states")["rows"]}


def company_ein(company: str) -> str:
	"""The full EIN of the company. A filer's TIN is printed in full on each form (Pub 1099), so the
	lock keeps it on the year and its records (DEC-047): a print cannot read encrypted values."""
	return get_decrypted_password("Company", company, "us_ein", raise_exception=False) or ""


def payer(company: str, tin: str | None = None) -> dict:
	"""The payer block of a form. `tin`: the EIN kept on a locked record; else it is read here."""
	from usa_compliance.us_locale import state_code_of

	doc = frappe.get_doc("Company", company)
	ein = tin if tin is not None else company_ein(company)
	address = (
		frappe.db.get_value(
			"Address",
			{"is_your_company_address": 1, "name": ("in", company_addresses(company))},
			["address_line1", "address_line2", "city", "us_state_code", "state", "pincode", "phone"],
			as_dict=True,
			order_by="is_primary_address desc",
		)
		or frappe._dict()
	)
	return {
		"tin": ein,
		"name": doc.company_name,
		"address_line1": address.address_line1,
		"address_line2": address.address_line2,
		"city": address.city,
		"state": address.us_state_code or state_code_of(address.state) or "",
		"zip": re.sub(r"[^0-9]", "", address.pincode or ""),
		"phone": address.phone or doc.phone_no,
	}


def company_addresses(company: str) -> list[str]:
	return frappe.get_all(
		"Dynamic Link",
		{"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
		pluck="parent",
	) or [""]


def column_value(name: str, record, payer_data: dict, cfsf: set, template_year: int) -> str:
	"""The value of one template column for a form record. The boxes are numbered as on the form
	of the template's year (box 1a of 2026 is box 1 of the TY2025 template)."""
	profile = frappe.get_doc("Payee Tax Profile", record.payee_profile)
	amounts = {
		boxes.form_box_of_year(record.form, box, template_year): value
		for box, value in json.loads(record.boxes or "{}").items()
	}
	states = json.loads(record.state_rows or "[]")
	lower = name.lower()
	box = re.match(r"box (\d{1,2}[a-d]?) - ", lower)
	if box:
		number = box.group(1)
		if "withheld" in lower and "state" not in lower:
			return money(record.federal_withheld)
		return money(amounts.get(number)) if number in amounts else ""
	state = re.match(r"state (\d) - (.+)", lower)
	if state:
		index = int(state.group(1)) - 1
		if index >= len(states):
			return ""
		key = {
			"state tax withheld": "tax",
			"state/payer state number": "state_id",
			"state income": "income",
		}.get(state.group(2))
		return money(states[index][key]) if key in ("tax", "income") else (states[index].get(key) or "")
	if re.fullmatch(r"state (\d)", lower):
		index = int(lower[-1]) - 1
		return states[index]["state"] if index < len(states) else ""
	values = {
		"form type": record.form,
		"tax year": str(record.tax_year),
		"payer tin type": "EIN",
		"payer taxpayer id number": payer_data["tin"],
		"payer name type": "B",
		"payer business or entity name line 1": clean_name(payer_data["name"]),
		"payer country": "US",
		"payer address line 1": clean_address(payer_data["address_line1"]),
		"payer address line 2": clean_address(payer_data["address_line2"]),
		"payer city/town": clean_city(payer_data["city"]),
		"payer state/province/territory": payer_data["state"],
		"payer zip/postal code": payer_data["zip"],
		"payer phone type": "D" if payer_data["phone"] else "",
		"payer phone": re.sub(r"[^0-9]", "", payer_data["phone"] or ""),
		"recipient tin type": record.tin_type or "",
		"recipient taxpayer id number": get_decrypted_password(
			RECORD, record.name, "tin", raise_exception=False
		)
		or "",
		"recipient name type": "I"
		if profile.federal_tax_classification == "Individual/sole proprietor"
		else "B",
		"recipient country": "US",
		"recipient address line 1": clean_address(profile.address_line1),
		"recipient city/town": clean_city(profile.city),
		"recipient state/province/territory": profile.state or "",
		"recipient zip/postal code": re.sub(r"[^0-9]", "", profile.pincode or ""),
		"form account number": record.record_id or "",
		# Guidelines TY2025 column AK: "Y" for checked or "N" for unchecked.
		"2nd tin notice": "Y" if record.second_tin_notice else "N",
		"combined federal/state filing (cf/sf) check all states that apply.": ",".join(
			s["state"] for s in states if s["state"] in cfsf
		),
	}
	if values["recipient name type"] == "I":
		# The last word is the surname: "Mary Ann Smith" is first "Mary Ann", last "Smith".
		first, _sep, last = (record.legal_name or "").strip().rpartition(" ")
		values.update(
			{"recipient first name": clean_person(first), "recipient last name (surname)": clean_person(last)}
		)
	else:
		values["recipient business or entity name line 1"] = clean_name(record.legal_name)
	return values.get(lower, "")


def money(value) -> str:
	return f"{flt(value, 2):.2f}" if value not in (None, "") else ""


def clean_name(text: str | None) -> str:
	# SRC: SRC-IRS-90 template guidelines, Name Line 1: letters, numbers, space, - # ( ) & ', max 40
	text = re.sub(r"[^A-Za-z0-9 \-#()&']", "", text or "")
	return re.sub(r"\s+", " ", text).strip()[:40]


def clean_person(text: str | None) -> str:
	# SRC: SRC-IRS-90 template guidelines, First and Last Name: letters, space and hyphen, max 20
	return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z \-]", "", text or "")).strip()[:20]


def clean_address(text: str | None) -> str:
	# SRC: SRC-IRS-90 template guidelines, Address Line: letters, digits, hyphen, slash, space, max 35
	return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 \-/]", "", text or "")).strip()[:35]


def clean_city(text: str | None) -> str:
	# SRC: SRC-IRS-90 template guidelines, City/Town: letters and space, max 40
	return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z ]", "", text or "")).strip()[:40]


def csv_text(
	records: list, form: str, tax_year: int, company: str, payer_tin: str | None = None
) -> tuple[str, bool]:
	tpl, provisional = template(form, tax_year)
	names = [c["name"] for c in tpl["columns"]]
	# The payer TIN that the lock kept (DEC-047), so the return and Copy B agree.
	payer_data = payer(company, tin=payer_tin or None)
	cfsf = cfsf_states()
	out = io.StringIO()
	writer = csv.writer(out, lineterminator="\r\n")
	writer.writerow(names)
	for record in records:
		writer.writerow([column_value(name, record, payer_data, cfsf, tpl["tax_year"]) for name in names])
	return out.getvalue(), provisional


@frappe.whitelist(methods=["POST"])
def export_iris_csv(company: str, tax_year: int, form: str) -> list[str]:
	"""INF-08: the Ready records of a locked year in IRIS submissions of at most 100 forms; each
	submission holds one CSV file of at most 250 records. Returns the submissions."""
	frappe.only_for(("Tax Manager", "System Manager"))
	frappe.has_permission("Company", "read", company, throw=True)
	tax_year = cint(tax_year)
	year = filing_year(company, tax_year)
	if not year or year.status == "Preparing":
		frappe.throw(_("Lock the 1099 year {0} first.").format(tax_year), title=_(TITLE))
	refresh, remove, _exceptions = changes(year)
	# A rejected form that the books no longer support is not filed again (it stays as the IRS
	# rejected it); it does not stop the other forms
	withdrawn = {r.name for r in remove if r.status == "Rejected"}
	stale = sorted({row["party"] for row, _record in refresh if row["form"] == form})
	stale += sorted(r.party for r in remove if r.form == form and r.name not in withdrawn)
	if stale:
		# The books changed after the lock: the file would hold forms they no longer support
		frappe.throw(
			_("The books changed after the lock for: {0}. Lock the year again, then export.").format(
				", ".join(stale[:10]) + (" ..." if len(stale) > 10 else "")
			),
			title=_(TITLE),
		)
	# Corrections are made on the form in the IRIS Taxpayer Portal (no CSV column for them, DEC-045).
	# Ready forms not in a submission yet, and forms the IRS rejected (filed again after the fix).
	records = frappe.get_all(
		RECORD,
		{"filing_year": year.name, "form": form, "original": ("is", "not set")},
		["name", "status", "submission"],
		order_by="legal_name",
	)
	records = [
		r.name
		for r in records
		if (r.status == "Rejected" and r.name not in withdrawn) or (r.status == "Ready" and not r.submission)
	]
	if not records:
		frappe.throw(_("No {0} form of {1} is ready to file.").format(form, tax_year), title=_(TITLE))
	size = min(limits()["forms_per_submission"], limits()["records_per_file"])
	submissions = []
	for start in range(0, len(records), size):
		chunk = [frappe.get_doc(RECORD, name) for name in records[start : start + size]]
		submissions.append(make_submission(year, form, chunk, "Original"))
	return submissions


def missing_required(text: str, form: str, tax_year: int) -> list[str]:
	"""The required columns of the template (marked * in the guidelines) that a row leaves empty.
	Columns that are required only for one name type are not counted here."""
	tpl, _provisional = template(form, tax_year)
	required = [c["name"] for c in tpl["columns"] if c["required"] and "Name Line" not in c["name"]]
	rows = list(csv.DictReader(io.StringIO(text)))
	return sorted({name for row in rows for name in required if not (row.get(name) or "").strip()})


def make_submission(year, form, records, kind) -> str:
	text, provisional = csv_text(records, form, year.tax_year, year.company, payer_tin=year.payer_tin)
	missing = missing_required(text, form, year.tax_year)
	if missing:
		frappe.throw(
			_(
				"The IRIS file needs: {0}. Set the EIN and the address of the company (or of the payee) and export again."
			).format(", ".join(missing)),
			title=_(TITLE),
		)
	tpl, _provisional = template(form, year.tax_year)
	doc = frappe.get_doc(
		{
			"doctype": SUBMISSION,
			"company": year.company,
			"tax_year": year.tax_year,
			"form": form,
			"kind": kind,
			"channel": "CSV",
			"status": "Draft",
			"template_note": PROVISIONAL_NOTE.format(tpl["tax_year"], year.tax_year) if provisional else "",
			"records": [{"form_record": r.name, "record_id": r.record_id} for r in records],
		}
	).insert()
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{form} {year.tax_year} {doc.name}.csv",
			"content": text,
			"is_private": 1,
			"attached_to_doctype": SUBMISSION,
			"attached_to_name": doc.name,
		}
	).insert(ignore_permissions=True)
	doc.db_set("file", file.file_url)
	for record in records:
		# A rejected form filed again is Ready in its new submission (review P03-3).
		frappe.db.set_value(RECORD, record.name, {"submission": doc.name, "status": "Ready"})
	return doc.name


def update_year_status(filing_year_name: str):
	"""INF-07: a locked year is Filed when each of its original forms is Sent or Accepted (or was
	corrected after that); it goes back to Locked when a submission is cancelled."""
	year = frappe.get_doc(YEAR, filing_year_name)
	if year.status == "Preparing":
		return
	statuses = frappe.get_all(
		RECORD, {"filing_year": year.name, "original": ("is", "not set")}, pluck="status"
	)
	filed = bool(statuses) and all(s in ("Sent", "Accepted", "Corrected", "Withdrawn") for s in statuses)
	status = "Filed" if filed else "Locked"
	if year.status != status:
		year.db_set("status", status)


@frappe.whitelist(methods=["POST"])
def record_portal_filing(record: str, receipt_id: str, status: str) -> None:
	"""INF-10: a correction is filed on the form in the IRIS Taxpayer Portal (DEC-045); its receipt ID
	and result are recorded here, so each filed form keeps its receipt (review P03-2)."""
	frappe.only_for(("Tax Manager", "System Manager"))
	doc = frappe.get_doc(RECORD, record)
	frappe.has_permission("Company", "read", doc.company, throw=True)
	if not doc.original:
		frappe.throw(_("Record the IRS result of an original form on its IRIS Submission."), title=_(TITLE))
	if status not in ("Sent", "Accepted", "Rejected") or not (receipt_id or "").strip():
		frappe.throw(_("Enter the receipt ID and the result that the IRIS portal shows."), title=_(TITLE))
	doc.db_set({"status": status, "receipt_id": receipt_id.strip()})


# Corrections (INF-10) ---------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def correct_record(record: str, kind: str, boxes_json: str | None = None) -> str:
	"""A correction is a new version of a filed form; the original stays with its receipt.
	"Amount" takes new box amounts; "TIN or name" takes the current TIN and name of the profile;
	"Zero" files the form with all amounts at zero."""
	frappe.only_for(("Tax Manager", "System Manager"))
	original = frappe.get_doc(RECORD, record)
	frappe.has_permission("Company", "read", original.company, throw=True)
	if kind not in ("Amount", "TIN or name", "Zero"):
		frappe.throw(_("Select the kind of correction: Amount, TIN or name, or Zero."), title=_(TITLE))
	if original.status not in ("Accepted", "Sent"):
		frappe.throw(
			_(
				"Only a filed form is corrected. A locked form that is not in a submission yet takes the new amounts when you lock the year again."
			),
			title=_(TITLE),
		)
	amounts = json.loads(original.boxes or "{}")
	withheld = original.federal_withheld
	if kind == "Amount":
		amounts = {k: flt(v) for k, v in json.loads(boxes_json or "{}").items()}
	# The state rows of the filed form (review P03-3), at zero for a Zero correction.
	states = json.loads(original.state_rows or "[]")
	if kind == "Zero":
		amounts, withheld = dict.fromkeys(amounts, 0.0), 0.0
		states = [{**s, "income": 0.0, "tax": 0.0} for s in states]
	year = frappe.get_doc(YEAR, original.filing_year)
	row = {
		"party": original.party,
		"form": original.form,
		"profile": original.payee_profile,
		"amounts": amounts,
		"withheld": withheld,
		"state_rows": states,
	}
	new = make_record(
		year,
		row,
		original=original.original or original.name,
		version=cint(original.version) + 1,
		correction_kind=kind,
	)
	if kind == "Amount":
		frappe.db.set_value(RECORD, new, "boxes", json.dumps(amounts, sort_keys=True))
	frappe.db.set_value(RECORD, original.name, "status", "Corrected")
	return new
