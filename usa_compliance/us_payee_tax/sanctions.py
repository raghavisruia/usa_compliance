"""Sanctions screening against the OFAC SDN list (PTP-07, addition A1).

OFAC has no screening API. Each day the app downloads the SDN and alternate-name files of the
Sanctions List Service (free, no key), keeps them as US Sanctions Entry rows, and matches names
itself. A possible match puts payments to the party on hold until a Tax Manager clears it with a
reason. A party is screened when it is made, when its name changes, and each week.
"""

import csv
import io
import re
import unicodedata
from difflib import SequenceMatcher

import frappe
from frappe import _
from frappe.utils import get_datetime, nowdate
from pypika.terms import ExistsCriterion

from usa_compliance import service_log
from usa_compliance.scope import area_enabled, is_us_company
from usa_compliance.sources import load_data

ENTRY = "US Sanctions Entry"
SCREENING = "Sanctions Screening"
SERVICE = "OFAC Sanctions List Service"
MATCH_SCORE = 0.9
TIMEOUT = 120
# Words of a legal form that do not tell two parties apart.
NOISE_WORDS = {
	"inc",
	"llc",
	"ltd",
	"co",
	"corp",
	"corporation",
	"company",
	"the",
	"sa",
	"limited",
	"plc",
	"gmbh",
}
SCREENED_PARTIES = ("Supplier", "Customer")


def sdn_format() -> dict:
	# SRC: SRC-BNK-12 dat_spec.txt (data/ofac_sdn_format.json)
	data = load_data("ofac_sdn_format")
	return {"files": {row["file"]: row for row in data["rows"]}, "null": data["tables"]["null"][0]["value"]}


def clean(value: str, null: str) -> str:
	value = (value or "").strip()
	return "" if value == null else value


def parse_sdn(text: str) -> list[dict]:
	spec = sdn_format()
	rows = []
	for record in csv.reader(io.StringIO(text)):
		if len(record) < 4 or not record[0].strip().isdigit():
			continue
		rows.append(
			{
				"ent_num": record[0].strip(),
				"entry_name": clean(record[1], spec["null"]),
				"entry_type": clean(record[2], spec["null"]),
				"program": clean(record[3], spec["null"]),
			}
		)
	return rows


def parse_alt(text: str) -> dict[str, list[str]]:
	"""{ent_num: [alternate names]}."""
	spec = sdn_format()
	names = {}
	for record in csv.reader(io.StringIO(text)):
		if len(record) < 4 or not record[0].strip().isdigit():
			continue
		name = clean(record[3], spec["null"])
		if name:
			names.setdefault(record[0].strip(), []).append(name)
	return names


def normalize(name: str) -> str:
	"""Lower case, no accents, no punctuation, no legal-form words, words in order."""
	text = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
	words = [w for w in re.split(r"[^a-z0-9]+", text) if w and w not in NOISE_WORDS]
	return " ".join(sorted(words))


# The normalized names of the stored list, by word, for each site and list version (process cache).
_INDEX = {}


VERSION_KEY = "usa_compliance:sdn_list_version"
SCOPE_KEY = "usa_compliance:has_us_company"


def stored_version() -> str:
	"""The version of the rows this transaction sees: the load time of the stored list."""
	created = frappe.db.get_value(ENTRY, {}, "creation", order_by="creation desc")
	return str(get_datetime(created)) if created else ""


def list_version() -> str:
	"""The version that load_entries announces after its commit (its load time). A cache miss
	reads it from the database."""
	version = frappe.cache.get_value(VERSION_KEY)
	if not version:
		version = stored_version()
		frappe.cache.set_value(VERSION_KEY, version)
	return version


def has_list() -> bool:
	return bool(frappe.db.exists(ENTRY, {}))


def list_index() -> dict:
	"""{"entries": {ent_num: row}, "words": {word: [(normalized name, name, ent_num)]}}. Built once
	for each list version, so a screening compares a name only with the names that share a word.

	The index is stored under the version of the rows it was built from (read in the same
	transaction), not under the announced one. A request whose snapshot is older than the
	announcement builds an index of the old rows, stores it under the old version, and the next
	request builds the new one."""
	site = frappe.local.site
	announced = (site, list_version())
	if announced in _INDEX:
		return _INDEX[announced]
	built = (site, stored_version())
	if built not in _INDEX:
		for key in [k for k in _INDEX if k[0] == site]:
			del _INDEX[key]
		entries, words = {}, {}
		for row in frappe.get_all(
			ENTRY, fields=["ent_num", "entry_name", "entry_type", "program", "aliases"]
		):
			entries[row.ent_num] = row
			for candidate in [row.entry_name, *(row.aliases or "").split("\n")]:
				key = normalize(candidate)
				for word in set(key.split()):
					words.setdefault(word, []).append((key, candidate, row.ent_num))
		_INDEX[built] = {"entries": entries, "words": words}
	return _INDEX[built]


# A word in more listed names than this is too common to find candidates by, when the name has a
# rarer word. A name of only common words still uses them.
COMMON_WORD = 500


def match_words(words: list[str], index_words: dict) -> list[str]:
	"""The words of a name that find its candidates: the rarer ones when there are any."""
	known = [w for w in words if w in index_words]
	rare = [w for w in known if len(index_words[w]) <= COMMON_WORD]
	return rare or known


def best_match(name: str) -> tuple[float, dict | None]:
	best, entry = 0.0, None
	key = normalize(name)
	if not key:
		return best, entry
	index = list_index()
	seen = set()
	for word in match_words(key.split(), index["words"]):
		for normalized, candidate, ent_num in index["words"].get(word, []):
			if (normalized, ent_num) in seen:
				continue
			seen.add((normalized, ent_num))
			value = SequenceMatcher(None, key, normalized).ratio()
			if value > best:
				best, entry = value, {**index["entries"][ent_num], "matched_name": candidate}
	return best, entry


def screen(party_type: str, party: str, name: str) -> str | None:
	"""Screen one party and record the result. Returns the status: Cleared or On hold, or None
	while no list is stored.

	A result that is the same as the last one (same name, no match, or the same listed entry that
	a Tax Manager cleared) updates the date of the last row, so a weekly run adds no rows and does
	not put a cleared party on hold again."""
	if not has_list():
		# Before the first download there is nothing to screen against: no row, so no status
		# says "Cleared". The first list download screens each party that has no row.
		return None
	value, entry = best_match(name)
	possible = value >= MATCH_SCORE
	list_date = frappe.db.get_value(ENTRY, {}, "list_date", order_by="list_date desc")
	last = last_screening(party_type, party)
	if last and last.screened_name == name and same_result(last, possible, entry):
		frappe.db.set_value(SCREENING, last.name, "list_date", list_date)
		return last.status
	doc = frappe.get_doc(
		{
			"doctype": SCREENING,
			"party_type": party_type,
			"party": party,
			"screened_name": name,
			"list_date": list_date,
			"result": "Possible match" if possible else "No match",
			"score": round(value, 3),
			"status": "On hold" if possible else "Cleared",
			"matched_entry": frappe.as_json(entry) if possible else None,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.status


def same_result(last, possible: bool, entry: dict | None) -> bool:
	"""No match again, or the same listed entry again (still on hold, or cleared before)."""
	if not possible:
		return last.result == "No match"
	matched = frappe.parse_json(last.matched_entry or "{}")
	return matched.get("ent_num") == entry["ent_num"]


def last_screening(party_type: str, party: str):
	rows = frappe.get_all(
		SCREENING,
		{"party_type": party_type, "party": party},
		["name", "status", "screened_name", "result", "matched_entry"],
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def is_on_hold(party_type: str, party: str) -> bool:
	"""On hold while any screening of the party is on hold. Only a Tax Manager lifts a hold
	(clear_match); a new screening, for example after a rename, does not."""
	return bool(frappe.db.exists(SCREENING, {"party_type": party_type, "party": party, "status": "On hold"}))


def party_name(doc) -> str:
	return doc.get("supplier_name") or doc.get("customer_name") or doc.name


def screen_on_save(doc, method=None):
	"""A new party, or a party whose name changed, is screened (only when a US company exists and
	the payee area is on)."""
	if not has_us_scope():
		return
	name = party_name(doc)
	last = last_screening(doc.doctype, doc.name)
	if last and last.screened_name == name:
		return
	screen(doc.doctype, doc.name, name)


def has_us_scope() -> bool:
	"""A US company exists and the payee area is on. Cached, so a save of a party on a site with
	no US company costs no query (spec 4.4); a Company save clears the cache."""
	has_company = frappe.cache.get_value(
		SCOPE_KEY, generator=lambda: bool(frappe.db.exists("Company", {"country": "United States"}))
	)
	return bool(has_company) and area_enabled("payee_tax")


def clear_scope_cache(doc=None, method=None):
	frappe.cache.delete_value(SCOPE_KEY)


def paid_parties(doc) -> list[tuple[str, str]]:
	"""The parties that a payment document pays or receives from."""
	if doc.doctype == "Journal Entry":
		return [(row.party_type, row.party) for row in doc.accounts if row.party_type and row.party]
	if doc.doctype == "Purchase Invoice":
		return [("Supplier", doc.supplier)] if doc.get("is_paid") else []
	return [(doc.party_type, doc.party)] if doc.party else []


def check_payment_hold(doc, method=None):
	"""On submit of a Payment Entry, a Journal Entry or a paid Purchase Invoice to a party with a
	possible match: stop, and name who can clear it."""
	if not is_us_company(doc.company) or not area_enabled("payee_tax"):
		return
	for party_type, party in paid_parties(doc):
		if party_type in SCREENED_PARTIES and is_on_hold(party_type, party):
			frappe.throw(
				_(
					"Payments to {0} are on hold: the name is a possible match on the OFAC sanctions list. A Tax Manager must clear the Sanctions Screening of {0} with a reason first."
				).format(party),
				title=_("Sanctions Screening"),
			)


def check_cheque_hold(doc, method=None):
	"""PTP-07: a check is not issued or printed for a party that went on hold after its payment was
	submitted (a Print Later check is printed later)."""
	if not doc.payment_entry or not (
		doc.has_value_changed("payment_entry") or (doc.printed_on and doc.has_value_changed("printed_on"))
	):
		return
	payment = frappe.db.get_value(
		"Payment Entry", doc.payment_entry, ["company", "party_type", "party"], as_dict=True
	)
	if not payment:
		return
	check_payment_hold(frappe._dict(doctype="Payment Entry", **payment))


@frappe.whitelist(methods=["POST"])
def clear_match(screening: str, reason: str) -> None:
	"""A Tax Manager clears a possible match with a reason; payments to the party may go on."""
	frappe.only_for("Tax Manager")
	if not (reason or "").strip():
		frappe.throw(_("Write why the listed name is not the same party."), title=_("Sanctions Screening"))
	doc = frappe.get_doc(SCREENING, screening)
	doc.check_permission("write")
	doc.status = "Cleared"
	doc.cleared_by = frappe.session.user
	doc.reason = reason.strip()
	doc.save(ignore_permissions=True)


def download(url: str) -> str:
	import requests

	def send():
		response = requests.get(url, timeout=TIMEOUT)
		response.raise_for_status()
		return response.text

	return service_log.call(SERVICE, url, f"GET {url}", send)


def refresh_list():
	"""Daily job: download the SDN and alternate-name files and replace the stored list. When a
	download fails, the stored list stays; the failure is logged and each Tax Manager is told, in
	a transaction of its own, so the rollback of the job does not lose it."""
	if not has_us_scope():
		return
	files = sdn_format()["files"]
	service_log.start_run()
	try:
		sdn = download(files["SDN.CSV"]["url"])
		alt = download(files["ALT.CSV"]["url"])
		load_entries(sdn, alt, nowdate())
		# The first screening of parties can be long: a job of its own, after the list commits.
		frappe.enqueue(f"{__name__}.screen_unscreened", queue="long", enqueue_after_commit=True)
	except Exception as exc:
		frappe.db.rollback()
		service_log.write_run_again()
		notify_tax_managers(
			_(
				"The OFAC sanctions list could not be updated ({0}). The stored list of {1} stays in use. See the US Service Log."
			).format(
				type(exc).__name__,
				frappe.db.get_value(ENTRY, {}, "list_date", order_by="list_date desc") or _("no date"),
			)
		)
		# Scheduled job; keeps the log rows and the notice after the failure.
		frappe.db.commit()  # nosemgrep
		raise


def notify_tax_managers(subject: str):
	users = frappe.get_all("Has Role", {"role": "Tax Manager", "parenttype": "User"}, pluck="parent")
	for user in set(users):
		if frappe.db.get_value("User", user, "enabled"):
			frappe.get_doc(
				{"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": subject}
			).insert(ignore_permissions=True)


def load_entries(sdn_text: str, alt_text: str, list_date: str) -> int:
	"""Replace the stored list with the downloaded one. A file with no rows keeps the old list."""
	rows = parse_sdn(sdn_text)
	if not rows:
		frappe.throw(_("The downloaded SDN file has no rows. The stored list stays."), title=_(SERVICE))
	aliases = parse_alt(alt_text)
	frappe.db.delete(ENTRY)
	now = frappe.utils.now()
	values = [
		(
			r["ent_num"],
			r["ent_num"],
			r["entry_name"][:350],
			r["entry_type"],
			r["program"][:140],
			"\n".join(aliases.get(r["ent_num"], [])),
			list_date,
			now,
			now,
			"Administrator",
			"Administrator",
		)
		for r in rows
	]
	# A new token only after the commit: before it, every other worker reads the old rows and
	# keeps the old token.
	frappe.db.after_commit.add(lambda: frappe.cache.set_value(VERSION_KEY, str(get_datetime(now))))
	frappe.db.bulk_insert(
		ENTRY,
		[
			"name",
			"ent_num",
			"entry_name",
			"entry_type",
			"program",
			"aliases",
			"list_date",
			"creation",
			"modified",
			"owner",
			"modified_by",
		],
		values,
	)
	return len(values)


SCREEN_CHUNK = 200


def screen_unscreened(commit: bool = True):
	"""Long job: each party that has no screening yet (it was made before the first list) is
	screened now, with a commit after each chunk."""
	if not has_us_scope() or not has_list():
		return
	screening = frappe.qb.DocType(SCREENING)
	for doctype in SCREENED_PARTIES:
		party = frappe.qb.DocType(doctype)
		name_field = "supplier_name" if doctype == "Supplier" else "customer_name"
		has_row = (
			frappe.qb.from_(screening)
			.select(screening.name)
			.where((screening.party_type == doctype) & (screening.party == party.name))
		)
		rows = (
			frappe.qb.from_(party)
			.select(party.name, party[name_field])
			.where((party.disabled == 0) & ~ExistsCriterion(has_row))
			.run(as_dict=True)
		)
		for start in range(0, len(rows), SCREEN_CHUNK):
			for row in rows[start : start + SCREEN_CHUNK]:
				screen(doctype, row.name, row.get(name_field) or row.name)
			if commit:
				# Long job; one commit for each chunk.
				frappe.db.commit()  # nosemgrep


def screen_all():
	"""Weekly long job: screen each enabled supplier and customer again. A commit after each chunk
	keeps the work of a long run."""
	if not has_us_scope():
		return
	for doctype in SCREENED_PARTIES:
		name_field = "supplier_name" if doctype == "Supplier" else "customer_name"
		rows = frappe.get_all(doctype, {"disabled": 0}, ["name", name_field], order_by="name")
		for start in range(0, len(rows), SCREEN_CHUNK):
			for row in rows[start : start + SCREEN_CHUNK]:
				screen(doctype, row.name, row.get(name_field) or row.name)
			# Long scheduled job; one commit for each chunk.
			frappe.db.commit()  # nosemgrep
