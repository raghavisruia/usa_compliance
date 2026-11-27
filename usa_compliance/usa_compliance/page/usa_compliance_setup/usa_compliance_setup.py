"""Guided setup of the US features (LOC-11): one card for each US company at the end.

Steps of this release: company (tax classification) and tax IDs with the address. Later phases
add their steps (bank accounts, checks, 1099 accounts, sales tax, payroll) to STEPS.
"""

import frappe
from frappe import _

from usa_compliance import tin
from usa_compliance.scope import US_COUNTRY, area_enabled, is_us_company
from usa_compliance.sources import load_data
from usa_compliance.us_banking import ach, checks, deposits
from usa_compliance.us_locale import state_codes, tax_return_of

STEPS = [
	{"key": "company", "label": "Company"},
	{"key": "tax_ids", "label": "Tax IDs and address"},
	{"key": "checks", "label": "Checks", "area": "checks"},
	{"key": "payment_controls", "label": "Payment controls", "area": "ach"},
	{"key": "deposits", "label": "Bank deposits"},
]
US_TERMS_LANGUAGE = "en-US"


def check_can_set_up():
	if not frappe.has_permission("Company", "write"):
		frappe.throw(
			_("Only a user who can edit the Company can run the guided setup. Ask an Accounts Manager."),
			frappe.PermissionError,
			title=_("USA Compliance Setup"),
		)


@frappe.whitelist(methods=["GET"])
def get_state() -> dict:
	"""The US companies with the values of each step, and the choices of the inputs."""
	check_can_set_up()
	companies = []
	controls = ach.payment_controls_state()
	for name in frappe.get_list("Company", {"country": US_COUNTRY}, pluck="name", order_by="name"):
		doc = frappe.get_doc("Company", name)
		if not doc.has_permission("read"):
			continue
		address = company_address(name)
		companies.append(
			{
				"name": name,
				"tax_classification": doc.get("us_tax_classification"),
				"tax_return": doc.get("us_tax_return"),
				"ein_masked": doc.get("us_ein_masked"),
				"address": address,
				"steps": {
					"company": bool(doc.get("us_tax_classification")),
					"tax_ids": bool(doc.get("us_ein_masked") and address),
					"checks": checks.checks_state(name)["done"],
					"payment_controls": controls["done"],
					"deposits": deposits.deposits_state(name)["done"],
				},
				"deposits": deposits.deposits_state(name),
				"checks": checks.checks_state(name),
				"payment_controls": controls,
			}
		)
	return {
		"steps": [
			{"key": step["key"], "label": _(step["label"])}
			for step in STEPS
			if not step.get("area") or area_enabled(step["area"])
		],
		"companies": companies,
		"classifications": [row["classification"] for row in load_data("tax_classifications")["rows"]],
		"state_codes": [{"value": code, "label": f"{code} {name}"} for code, name in state_codes().items()],
		"us_terms_users": len(us_terms_candidates()) if "System Manager" in frappe.get_roles() else 0,
	}


def company_address(company: str) -> dict | None:
	"""The head office address of a company: its primary address, else its billing address. With
	neither, the step makes a new address; it never takes over another address of the company."""
	names = frappe.get_all(
		"Dynamic Link",
		{"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
		pluck="parent",
	)
	fields = ["name", "address_line1", "address_line2", "city", "us_state_code", "pincode"]
	base = {"name": ("in", names), "is_your_company_address": 1, "country": US_COUNTRY}
	for extra in ({"is_primary_address": 1}, {"address_type": "Billing"}):
		rows = frappe.get_list("Address", {**base, **extra}, fields, order_by="name asc", limit=1)
		if rows:
			return rows[0]
	return None


def has_primary_address(company: str) -> bool:
	"""A primary address of the company, also one the user cannot read or of another country."""
	names = frappe.get_all(
		"Dynamic Link",
		{"link_doctype": "Company", "link_name": company, "parenttype": "Address"},
		pluck="parent",
	)
	return bool(names) and bool(frappe.db.exists("Address", {"name": ("in", names), "is_primary_address": 1}))


def check_us_company(company: str):
	if not is_us_company(company):
		frappe.throw(
			_("{0} is not a company in the United States. The guided setup is for US companies.").format(
				company
			),
			title=_("USA Compliance Setup"),
		)


@frappe.whitelist(methods=["POST"])
def save_company_step(company: str, tax_classification: str) -> dict:
	check_can_set_up()
	check_us_company(company)
	doc = frappe.get_doc("Company", company)
	doc.check_permission("write")
	doc.us_tax_classification = tax_classification
	doc.save()
	return {"tax_return": tax_return_of(tax_classification)}


@frappe.whitelist(methods=["POST"])
def save_tax_ids_step(
	company: str,
	ein: str,
	address_line1: str,
	city: str,
	state_code: str,
	pincode: str,
	address_line2: str = "",
) -> dict:
	check_can_set_up()
	check_us_company(company)
	doc = frappe.get_doc("Company", company)
	doc.check_permission("write")
	if ein and not set(ein) <= {"*"}:
		doc.us_ein = tin.validate_tin(ein, tin.EIN)
		doc.save()
	address = company_address(company)
	addr = frappe.get_doc("Address", address.name) if address else frappe.new_doc("Address")
	if not address:
		addr.update(
			{
				"address_title": company,
				"address_type": "Billing",
				"is_primary_address": 0 if has_primary_address(company) else 1,
			}
		)
	addr.update(
		{
			"address_line1": address_line1,
			"address_line2": address_line2,
			"city": city,
			"us_state_code": state_code,
			"pincode": pincode,
			"country": US_COUNTRY,
			"is_your_company_address": 1,
		}
	)
	if not address:
		addr.append("links", {"link_doctype": "Company", "link_name": company})
	addr.save()
	return {"ein_masked": frappe.db.get_value("Company", company, "us_ein_masked"), "address": addr.name}


def us_terms_candidates() -> list[str]:
	"""Enabled system users whose region is the United States (the rule of the US sidebar) and whose
	language is English (their own, or the system language when they set none). A user who chose
	another language keeps it."""
	from frappe.desk.doctype.sidebar.sidebar import get_desk_country

	system_language = frappe.db.get_single_value("System Settings", "language") or "en"
	users = frappe.get_all(
		"User",
		{"enabled": 1, "user_type": "System User", "name": ("not in", ("Administrator", "Guest"))},
		["name", "language"],
	)
	return [
		u.name
		for u in users
		if (u.language or system_language) == "en" and get_desk_country(u.name) == US_COUNTRY
	]


@frappe.whitelist(methods=["POST"])
def apply_us_terms() -> int:
	"""TR-03: set the language en-US for the users of US companies. Returns the count of users changed."""
	if "System Manager" not in frappe.get_roles():
		frappe.throw(
			_("Only a System Manager can change the language of other users."),
			frappe.PermissionError,
			title=_("USA Compliance Setup"),
		)
	users = us_terms_candidates()
	for user in users:
		frappe.db.set_value("User", user, "language", US_TERMS_LANGUAGE)
		frappe.clear_cache(user=user)
	return len(users)
