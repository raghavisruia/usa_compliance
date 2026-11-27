# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import hashlib
import secrets

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, get_url, now_datetime

# The spec sets the life of a W-9 link (PTP-03).
LINK_DAYS = 30
TITLE = "W-9 Request"


def token_hash(token: str) -> str:
	return hashlib.sha256((token or "").encode()).hexdigest()


class W9Request(Document):
	_DOCTYPE_NAME = "W-9 Request"

	def before_insert(self):
		# The token lives only in memory (flags) until the email holds it; only its hash is saved.
		self.flags.link_token = secrets.token_urlsafe(32)
		self.token_hash = token_hash(self.flags.link_token)
		self.sent_on = now_datetime()
		self.expires_on = add_days(self.sent_on, LINK_DAYS)
		self.status = "Sent"

	def validate(self):
		"""The link fields change only through the app (open_request, submit_w9, expire_requests),
		which write them with db_set; a saved request keeps them."""
		previous = self.get_doc_before_save()
		if previous:
			for field in ("status", "expires_on", "token_hash", "sent_on", "party", "party_type"):
				if str(self.get(field) or "") != str(previous.get(field) or ""):
					frappe.throw(_("A sent W-9 request keeps its link, dates and status."), title=_(TITLE))
		if not frappe.db.exists(self.party_type, self.party):
			frappe.throw(_("{0} {1} does not exist.").format(_(self.party_type), self.party), title=_(TITLE))

	def after_insert(self):
		"""The link holds the token; only its hash is stored, so the link cannot be sent again."""
		link = get_url(f"/w9?token={self.flags.link_token}")
		frappe.sendmail(
			recipients=[self.email],
			subject=_("Form W-9 requested by {0}").format(self.company),
			message=_(
				'<p>{2} asks you to fill in and sign Form W-9 online. The link works once and expires on {0}.</p><p><a href="{1}">{1}</a></p>'
			).format(
				frappe.format(self.expires_on, "Datetime"), link, frappe.utils.escape_html(self.company)
			),
			reference_doctype=self.doctype,
			reference_name=self.name,
		)

	def is_open(self) -> bool:
		return self.status == "Sent" and now_datetime() <= frappe.utils.get_datetime(self.expires_on)


def open_request(token: str, for_update: bool = False):
	"""The request of a link, or None when the link is unknown, used or expired. With for_update,
	the row is locked, so two submits of one link cannot both pass."""
	name = (
		frappe.db.get_value(TITLE, {"token_hash": token_hash(token)}, for_update=for_update)
		if token
		else None
	)
	if not name:
		return None
	doc = frappe.get_doc(TITLE, name)
	if doc.status == "Sent" and not doc.is_open():
		doc.db_set("status", "Expired")
	return doc if doc.is_open() else None


def expire_requests():
	"""Daily job: a request past its date is Expired."""
	frappe.db.set_value(
		TITLE,
		{"status": "Sent", "expires_on": ("<", now_datetime())},
		"status",
		"Expired",
		update_modified=False,
	)


def party_email(party_type: str, party: str) -> str | None:
	if party_type == "Supplier":
		email = frappe.db.get_value("Supplier", party, "email_id")
		if email:
			return email
	from frappe.contacts.doctype.contact.contact import get_default_contact

	contact = get_default_contact(party_type, party)
	return frappe.db.get_value("Contact", contact, "email_id") if contact else None


@frappe.whitelist(methods=["POST"])
def request_w9s(parties: list[str] | str, party_type: str = "Supplier", company: str | None = None) -> dict:
	"""PTP-03 bulk: one request for each selected payee with an email. A name can be a party or a
	Payee Tax Profile. `company` is the requester; with none, the one US company of the site.
	Returns the parties sent to and the parties with no email."""
	frappe.has_permission(TITLE, "create", throw=True)
	company = company or only_us_company()
	if not company:
		frappe.throw(_("Select the company that requests the W-9."), title=_(TITLE))
	frappe.has_permission("Company", "read", company, throw=True)
	from usa_compliance.scope import US_COUNTRY

	if frappe.get_cached_value("Company", company, "country") != US_COUNTRY:
		frappe.throw(_("A W-9 request is for a US company: select a US company."), title=_(TITLE))
	names = frappe.parse_json(parties) if isinstance(parties, str) else parties
	sent, no_email = [], []
	for name in names or []:
		kind, party = party_type, name
		if frappe.db.exists("Payee Tax Profile", name):
			kind, party = frappe.db.get_value("Payee Tax Profile", name, ["party_type", "party"])
		frappe.has_permission(kind, "read", party, throw=True)
		email = party_email(kind, party)
		if not email:
			no_email.append(party)
			continue
		frappe.get_doc(
			{"doctype": TITLE, "party_type": kind, "party": party, "email": email, "company": company}
		).insert()
		sent.append(party)
	return {"sent": sent, "no_email": no_email}


def only_us_company() -> str | None:
	"""The US company of a site with exactly one; else None (the user selects it)."""
	from usa_compliance.scope import US_COUNTRY

	names = frappe.get_all("Company", {"country": US_COUNTRY}, pluck="name", limit=2)
	return names[0] if len(names) == 1 else None
