"""MNT-11: the in-app notice "Tax data updated" for Tax Managers.

At each migrate, the app reads its change records (CHANGES/<YYYY>/<change-id>.md, MNT-15). A record
that the site has not shown yet gives one notice to each Tax Manager with the text of its section
"User-facing text". The site keeps the IDs of the records it has shown (a default value), so a
record is shown once. A new site shows no old record: its install marks them all as shown. A site
that updates to the first release with this notice gets the notices of that release.
"""

import glob
import os
import re

import frappe
from frappe import _
from frappe.utils import escape_html, strip_html

SEEN_KEY = "usa_compliance_changes_shown"
ROLE = "Tax Manager"


def changes_dir() -> str:
	return os.path.join(os.path.dirname(frappe.get_app_path("usa_compliance")), "CHANGES")


def change_records(folder: str | None = None) -> list[dict]:
	"""[{change_id, title, user_text}] of the change records, oldest first."""
	out = []
	for path in sorted(glob.glob(os.path.join(folder or changes_dir(), "*", "CHG-*.md"))):
		# A file of the app itself (no user input in the path)
		with open(path, encoding="utf-8") as fh:  # nosemgrep
			text = fh.read()
		change_id = os.path.basename(path)[: -len(".md")]
		title = text.splitlines()[0].lstrip("# ").strip() if text else change_id
		match = re.search(r"^## User-facing text\s*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
		out.append(
			{"change_id": change_id, "title": title, "user_text": (match.group(1).strip() if match else "")}
		)
	return out


def shown() -> set:
	value = frappe.db.get_default(SEEN_KEY)
	return set(frappe.parse_json(value)) if value else set()


def notify(folder: str | None = None) -> list[str]:
	"""After migrate: one notice for each new change record. Returns the IDs shown now."""
	records = change_records(folder)
	seen = shown()
	new = [r for r in records if r["change_id"] not in seen]
	if new:
		users = frappe.get_all(
			"Has Role", filters={"role": ROLE, "parenttype": "User"}, pluck="parent", distinct=True
		)
		users = [u for u in users if frappe.db.get_value("User", u, "enabled")]
		for record in new:
			for user in users:
				frappe.get_doc(
					{
						"doctype": "Notification Log",
						"for_user": user,
						"type": "Alert",
						"document_type": "USA Compliance Settings",
						"document_name": "USA Compliance Settings",
						"subject": _("Tax data updated: {0}").format(strip_html(record["title"])),
						# The text of a change record is shown as text, not as HTML
						"email_content": escape_html(record["user_text"] or record["title"]),
					}
				).insert(ignore_permissions=True)
	frappe.db.set_default(SEEN_KEY, frappe.as_json(sorted(seen | {r["change_id"] for r in records})))
	return [r["change_id"] for r in new]


def mark_all_shown(folder: str | None = None):
	"""Install: a new site has seen the change records of its first release."""
	frappe.db.set_default(SEEN_KEY, frappe.as_json(sorted(r["change_id"] for r in change_records(folder))))
