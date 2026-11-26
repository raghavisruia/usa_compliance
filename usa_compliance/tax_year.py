"""Values that change by tax year or effective date (spec section 11, MNT-05, MNT-06).

`get_value(key, on_date)` is the only way the app reads such a value. A row has a tax year
or an effective date. For a tax year row, the row of the year of `on_date` applies. For an
effective date row, the latest row with `effective_from` on or before `on_date` applies.
With no row for the date, the latest row applies and the result carries a warning.
A row that is not confirmed at its source also carries a warning.
"""

from dataclasses import dataclass, field
from datetime import date

import frappe
from frappe import _
from frappe.utils import getdate

from usa_compliance.value_rules import row_identity

DOCTYPE = "US Tax Year Value"


@dataclass
class TaxYearValue:
	key: str
	value: object
	row: str
	tax_year: int | None
	effective_from: date | None
	confirmed: bool
	source_document: str | None
	source_url: str | None
	warnings: list[str] = field(default_factory=list)


class TaxYearValueMissing(frappe.ValidationError):
	pass


def get_value(key: str, on_date, jurisdiction: str = "") -> TaxYearValue:
	if not on_date:
		frappe.throw(
			_(
				"A date is needed to read the US Tax Year Value {0}. Set the date of the document first."
			).format(key),
			title=_("US Tax Year Value"),
		)
	on_date = getdate(on_date)
	rows = frappe.get_all(
		DOCTYPE,
		filters={"key": key, "jurisdiction": jurisdiction or ("is", "not set")},
		fields=["name", "value", "tax_year", "effective_from", "confirmed", "source_document"],
	)
	if not rows:
		frappe.throw(
			_(
				"No US Tax Year Value exists for the key {0}. Add a row for the key in US Tax Year Value."
			).format(frappe.bold(key + (f" ({jurisdiction})" if jurisdiction else ""))),
			exc=TaxYearValueMissing,
			title=_("US Tax Year Value"),
		)
	row, covers = _pick(rows, on_date)
	result = TaxYearValue(
		key=key,
		value=frappe.parse_json(row.value),
		row=row.name,
		tax_year=row.tax_year or None,
		effective_from=getdate(row.effective_from) if row.effective_from else None,
		confirmed=bool(row.confirmed),
		source_document=row.source_document,
		source_url=frappe.db.get_value("US Source Document", row.source_document, "url")
		if row.source_document
		else None,
	)
	if not covers:
		result.warnings.append(
			_("No value of {0} covers {1}. The latest value is used. Check the source.").format(
				key, frappe.format(on_date, "Date")
			)
		)
	if not result.confirmed:
		result.warnings.append(_("The value of {0} is not confirmed at its source.").format(key))
	return result


def _pick(rows, on_date: date):
	"""Return (row, covers_the_date)."""
	by_year = [r for r in rows if r.tax_year]
	by_date = [r for r in rows if r.effective_from]
	for r in by_year:
		if r.tax_year == on_date.year:
			return r, True
	started = [r for r in by_date if getdate(r.effective_from) <= on_date]
	if started:
		return max(started, key=lambda r: getdate(r.effective_from)), True
	return max(rows, key=_row_start), False


def _row_start(row) -> date:
	if row.tax_year:
		return date(row.tax_year, 1, 1)
	return getdate(row.effective_from)


def sync_shipped_values():
	"""Create or update the rows of data/tax_year_values.json (idempotent, on install and migrate).

	A shipped row links to the US Source Document of its source. With no fetched file for the
	source, the row is not confirmed and has a note. A row that a user edited keeps the edit.
	"""
	from usa_compliance.sources import load_data, load_manifest

	manifest = load_manifest()
	rows = load_data("tax_year_values")["rows"]
	for spec in rows:
		sync_row(spec, manifest)
	remove_unshipped_values({row_identity(spec) for spec in rows})


def sync_row(spec: dict, manifest: list[dict]):
	"""Create or update the stored row of one shipped row, unless a user owns the stored row."""
	from usa_compliance.sources import document_for_source, source_id_of

	filters = {
		"key": spec["key"],
		"jurisdiction": spec.get("jurisdiction") or ("is", "not set"),
		"tax_year": spec.get("tax_year") or 0,
		"effective_from": spec.get("effective_from") or ("is", "not set"),
	}
	if row_identity(spec) in removed_values():
		return
	existing = frappe.get_all(DOCTYPE, filters=filters, fields=["name", "from_app", "value"], limit=1)
	if existing and not existing[0].from_app:
		note_shipped_value(existing[0], spec)
		return
	source_document = document_for_source(source_id_of(spec["source"]), manifest, spec.get("source_file"))
	doc = frappe.get_doc(DOCTYPE, existing[0].name) if existing else frappe.new_doc(DOCTYPE)
	doc.update(
		{
			"key": spec["key"],
			"jurisdiction": spec.get("jurisdiction"),
			"tax_year": spec.get("tax_year"),
			"effective_from": spec.get("effective_from"),
			"value_type": spec["value_type"],
			"value": frappe.as_json(spec["value"]),
			"unit": spec.get("unit"),
			"source_document": source_document,
			"source_section": " ".join(spec["source"].split()[1:]),
			"confirmed": 1 if (spec.get("confirmed") and source_document) else 0,
			"notes": spec.get("notes")
			or (None if source_document else f"The source {spec['source']} is not fetched yet."),
			"from_app": 1,
		}
	)
	doc.flags.from_app_sync = True
	doc.save(ignore_permissions=True)


REMOVED_KEY = "usa_compliance_removed_values"


def removed_values() -> set:
	"""Identities of shipped rows that a user deleted: the sync does not make them again."""
	return {tuple(row) for row in frappe.parse_json(frappe.db.get_default(REMOVED_KEY) or "[]")}


def remember_removed(identity: tuple):
	rows = removed_values() | {identity}
	frappe.db.set_default(REMOVED_KEY, frappe.as_json(sorted(rows)))


def note_shipped_value(row, spec: dict):
	"""Show on a row that a user owns the value that the app ships, when the two differ."""
	shipped = frappe.as_json(spec["value"])
	differs = frappe.parse_json(row.value) != spec["value"]
	frappe.db.set_value(
		DOCTYPE, row.name, "shipped_value", shipped if differs else None, update_modified=False
	)


def remove_unshipped_values(shipped: set):
	"""Delete the app rows that the data file no longer ships (a row dropped or corrected)."""
	fields = ["name", "key", "jurisdiction", "tax_year", "effective_from"]
	for row in frappe.get_all(DOCTYPE, {"from_app": 0, "shipped_value": ("is", "set")}, fields):
		if row_identity(row) not in shipped:
			frappe.db.set_value(DOCTYPE, row.name, "shipped_value", None, update_modified=False)
	for row in frappe.get_all(DOCTYPE, {"from_app": 1}, fields):
		if row_identity(row) not in shipped:
			frappe.flags.usa_compliance_sync = True
			try:
				frappe.delete_doc(DOCTYPE, row.name, ignore_permissions=True, force=True)
			finally:
				frappe.flags.usa_compliance_sync = False
