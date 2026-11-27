"""Exemption certificates (ST-01, ST-02).

An invoice is exempt in a state only when a certificate of the customer, given to the company,
covers the ship-to state of the invoice on the invoice date. A single-use certificate covers one
invoice. The Sales Invoice keeps the certificate that it used; its form shows a strip: exempt with
the certificate, taxed because the certificate expired, or taxable.
"""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, nowdate

from usa_compliance.scope import applies
from usa_compliance.us_locale import state_code_of

# A certificate is "Expiring" this many days before its expiry date (an app choice, DEC-152)
EXPIRING_DAYS = 60
# The renewal request goes this many days before the expiry
RENEWAL_DAYS = 30


def status_of(expires_on, on_date) -> str:
	if not expires_on:
		return "Valid"
	expires_on, on_date = getdate(expires_on), getdate(on_date)
	if expires_on < on_date:
		return "Expired"
	if expires_on <= add_days(on_date, EXPIRING_DAYS):
		return "Expiring"
	return "Valid"


def ship_to_state(invoice) -> str | None:
	"""The state that the invoice ships to: its shipping address, else the customer address."""
	address = invoice.get("shipping_address_name") or invoice.get("customer_address")
	if not address and invoice.get("customer"):
		# Before ERPNext fills the address (an invoice made through the API): the customer's default
		from frappe.contacts.doctype.address.address import get_default_address

		address = get_default_address(
			"Customer", invoice.customer, "is_shipping_address"
		) or get_default_address("Customer", invoice.customer)
	if not address:
		return None
	return state_code_of(frappe.db.get_value("Address", address, "state"))


def ship_to_states(invoices) -> dict:
	"""{invoice name: ship-to state} of many invoices, with one query for their addresses."""
	addresses = {
		inv.name: inv.get("shipping_address_name") or inv.get("customer_address") for inv in invoices
	}
	names = sorted({a for a in addresses.values() if a})
	states = {}
	for start in range(0, len(names), 1000):
		for row in frappe.get_all(
			"Address", filters={"name": ["in", names[start : start + 1000]]}, fields=["name", "state"]
		):
			states[row.name] = state_code_of(row.state)
	return {name: states.get(address) for name, address in addresses.items()}


def certificates(company: str, customer: str, state: str) -> list[dict]:
	cert, row = frappe.qb.DocType("Exemption Certificate"), frappe.qb.DocType("Exemption Certificate State")
	return (
		frappe.qb.from_(cert)
		.join(row)
		.on(row.parent == cert.name)
		.select(
			cert.name,
			cert.issued_on,
			cert.expires_on,
			cert.single_use,
			cert.sales_invoice,
		)
		.distinct()
		.where(cert.company == company)
		.where(cert.customer == customer)
		.where(row.state == state)
		.where(row.parenttype == "Exemption Certificate")
		# Only a certificate that the company has (a draft from TaxJar data waits)
		.where(cert.received == 1)
		.orderby(cert.issued_on, order=frappe.qb.desc)
		.run(as_dict=True)
	)


def certificate_for(company: str, customer: str, state: str, on_date, invoice: str | None = None):
	"""(the certificate that covers the state on the date, the latest expired one)."""
	on_date = getdate(on_date)
	valid = expired = None
	for cert in certificates(company, customer, state):
		if cert.single_use and cert.sales_invoice and cert.sales_invoice != invoice:
			continue
		if getdate(cert.issued_on) > on_date:
			continue
		if cert.expires_on and getdate(cert.expires_on) < on_date:
			expired = expired or cert.name
			continue
		valid = valid or cert.name
	return valid, expired


def tax_state(invoice) -> dict:
	"""What the strip of the Sales Invoice says: exempt, expired, marketplace or taxable."""
	if not applies(invoice.get("company"), "sales_tax"):
		return {"kind": None}
	if invoice.get("us_marketplace_sale"):
		return {"kind": "marketplace"}
	state = ship_to_state(invoice)
	if not state or not invoice.get("customer"):
		return {"kind": "taxable", "state": state}
	valid, expired = certificate_for(
		invoice.company,
		invoice.customer,
		state,
		invoice.get("posting_date") or nowdate(),
		invoice.get("name"),
	)
	if valid:
		return {"kind": "exempt", "state": state, "certificate": valid}
	if expired:
		return {
			"kind": "expired",
			"state": state,
			"certificate": expired,
			"expired_on": frappe.db.get_value("Exemption Certificate", expired, "expires_on"),
		}
	return {"kind": "taxable", "state": state}


# The fields of a tax row that are kept when an exemption removes it
TAX_ROW_FIELDS = (
	"charge_type",
	"row_id",
	"account_head",
	"description",
	"rate",
	"tax_amount",
	"cost_center",
	"included_in_print_rate",
	"account_currency",
	"dont_recompute_tax",
)


def sales_tax_accounts(company: str) -> set[str]:
	"""The accounts of sales tax rows: the tax payable accounts of the sales and use tax
	registrations of the company; when no registration names one, its liability accounts of type
	Tax."""
	reg, row = frappe.qb.DocType("Tax Registration"), frappe.qb.DocType("Tax Registration Account")
	accounts = {
		r[0]
		for r in frappe.qb.from_(row)
		.join(reg)
		.on(row.parent == reg.name)
		.select(row.account)
		.where(reg.company == company)
		.where(reg.tax_type == "Sales and use")
		.where(row.parenttype == "Tax Registration")
		.run()
	}
	if accounts:
		return accounts
	# No registration names its accounts yet: the liability accounts of type Tax
	return set(
		frappe.get_all(
			"Account",
			filters={"company": company, "account_type": "Tax", "root_type": "Liability", "is_group": 0},
			pluck="name",
		)
	)


def before_validate_sales_invoice(doc, method=None):
	"""Before the totals: an exempt or marketplace sale charges no sales tax (ST-02, ST-07). Only
	the sales tax rows go, with the rows that are figured on them; freight and other charges stay.
	The table as it was is kept on the invoice, and comes back when the invoice is taxable again
	(another state, a date after the expiry). A credit note follows the invoice that it returns."""
	if not applies(doc.company, "sales_tax"):
		return
	# A consolidated invoice of POS Invoices posts what those invoices charged, with no flags
	if doc.get("is_consolidated") or doc.flags.get("is_consolidated"):
		doc.us_exemption_certificate = None
		doc.us_marketplace_sale = 0
		return
	if doc.get("is_return") and doc.get("return_against"):
		original = frappe.db.get_value(
			doc.doctype,
			doc.return_against,
			["us_exemption_certificate", "us_marketplace_sale"],
			as_dict=True,
		)
		if original:
			doc.us_exemption_certificate = original.us_exemption_certificate
			doc.us_marketplace_sale = original.us_marketplace_sale
			if original.us_exemption_certificate or original.us_marketplace_sale:
				# The sale charged no sales tax, so its credit note refunds none
				doc.flags.dont_auto_add_taxes = True
		return
	state = tax_state(doc)
	doc.us_exemption_certificate = state.get("certificate") if state["kind"] == "exempt" else None
	accounts = sales_tax_accounts(doc.company)
	taxes = list(doc.get("taxes") or [])
	if state["kind"] in ("exempt", "marketplace"):
		# ERPNext adds the rows of item tax templates again to a table with no tax: not here
		doc.flags.dont_auto_add_taxes = True
		remove_sales_tax(doc, taxes, accounts)
	elif doc.get("us_removed_taxes"):
		if any(row.account_head in accounts for row in taxes):
			# The tax is on the invoice again (a template or a tax rule): nothing to give back
			doc.us_removed_taxes = None
		else:
			give_back_sales_tax(doc, taxes)


def validate_sales_invoice(doc, method=None):
	"""After ERPNext's validate: a path that adds taxes after `before_validate` (the POS Profile of a
	POS invoice) must not tax an exempt or marketplace sale."""
	if not applies(doc.company, "sales_tax"):
		return
	if doc.get("is_consolidated") or doc.flags.get("is_consolidated"):
		return
	if not (doc.get("us_exemption_certificate") or doc.get("us_marketplace_sale")):
		return
	accounts = sales_tax_accounts(doc.company)
	taxes = list(doc.get("taxes") or [])
	if any(row.account_head in accounts for row in taxes):
		remove_sales_tax(doc, taxes, accounts)
		doc.calculate_taxes_and_totals()
	refuse_card_overpayment(doc)


def refuse_card_overpayment(doc):
	"""At the till the total fell when the sales tax went: change can come only from cash, so the
	payments that are not cash must fit in the new total; else the cashier enters it."""
	if not doc.get("is_pos") or doc.get("is_return"):
		return
	total = flt(doc.get("rounded_total")) or flt(doc.grand_total)
	not_cash = [
		row
		for row in doc.get("payments") or []
		if flt(row.amount)
		and frappe.get_cached_value("Mode of Payment", row.mode_of_payment, "type") != "Cash"
	]
	if not_cash and sum(flt(row.amount) for row in not_cash) > total:
		frappe.throw(
			_("The sale is exempt from sales tax: the total is {0}. Change the payment of {1}.").format(
				frappe.format(total, {"fieldtype": "Currency", "options": doc.currency}),
				not_cash[0].mode_of_payment,
			),
			title=_("Sales Tax"),
		)


def warn_pos_invoice(doc, method=None):
	"""The POS Invoice mode of the till charges the tax of its profile; an exempt customer or a
	marketplace sale is made as a Sales Invoice (the default mode of the till)."""
	if not applies(doc.company, "sales_tax") or doc.get("is_return"):
		return
	state = ship_to_state(doc)
	if state and doc.get("customer"):
		valid, _expired = certificate_for(
			doc.company, doc.customer, state, doc.get("posting_date") or nowdate()
		)
		if valid:
			frappe.msgprint(
				_(
					"Customer {0} has exemption certificate {1} for {2}. Make the sale as a Sales Invoice to apply it."
				).format(doc.customer, valid, state),
				title=_("Sales Tax"),
				indicator="orange",
			)


def row_values(row) -> dict:
	return {field: row.get(field) for field in TAX_ROW_FIELDS}


def signature(row) -> tuple:
	return (row.get("account_head"), row.get("charge_type"), row.get("description"))


def remove_sales_tax(doc, taxes, accounts):
	removed = set()
	for n, row in enumerate(taxes):
		on_removed = (
			str(row.charge_type or "").startswith("On Previous Row") and int(row.row_id or 0) - 1 in removed
		)
		if row.account_head in accounts or on_removed:
			removed.add(n)
	if not removed:
		return
	snapshot = [row_values(row) for row in taxes]
	kept = [n for n in range(len(taxes)) if n not in removed]
	position = {old: new for new, old in enumerate(kept)}
	values = []
	for n in kept:
		row = row_values(taxes[n])
		if row["row_id"]:
			row["row_id"] = str(position[int(row["row_id"]) - 1] + 1)
		values.append(row)
	# The table as it was replaces any earlier copy, so a tax never comes back twice
	doc.us_removed_taxes = frappe.as_json({"template": doc.taxes_and_charges, "rows": snapshot, "kept": kept})
	doc.set("taxes", [])
	for row in values:
		doc.append("taxes", row)
	if not kept:
		doc.taxes_and_charges = None


def give_back_sales_tax(doc, taxes):
	stored = frappe.parse_json(doc.us_removed_taxes)
	snapshot, kept = stored.get("rows", []), stored.get("kept", [])
	if [signature(snapshot[n]) for n in kept] == [signature(row) for row in taxes]:
		# The other rows did not change: the table comes back in its order, with their amounts now
		now = dict(zip(kept, taxes, strict=True))
		rows = []
		for n, row in enumerate(snapshot):
			values = row_values(now[n]) if n in now else dict(row)
			values["row_id"] = row.get("row_id")
			rows.append(values)
		doc.set("taxes", [])
		for row in rows:
			doc.append("taxes", row)
	else:
		# The other rows changed: the sales tax rows that stand alone come back at the end
		for n, row in enumerate(snapshot):
			if n not in kept and not str(row.get("charge_type") or "").startswith("On Previous Row"):
				doc.append("taxes", {**row, "row_id": None})
		frappe.msgprint(
			_("The sales tax rows are back. Check the rows that are figured on other rows."),
			title=_("Sales Tax"),
			indicator="orange",
		)
	doc.taxes_and_charges = doc.taxes_and_charges or stored.get("template")
	doc.us_removed_taxes = None


def on_submit_sales_invoice(doc, method=None):
	"""A single-use certificate is used by the invoice that it exempts (not by a credit note). A
	sale dated in a period whose return is filed gets a warning: that return does not show it."""
	if applies(doc.company, "sales_tax"):
		warn_when_filed(doc)
	if doc.get("is_return") or not doc.get("us_exemption_certificate"):
		return
	# Locked, so two invoices submitted at the same time cannot both use one certificate
	cert = frappe.db.get_value(
		"Exemption Certificate",
		doc.us_exemption_certificate,
		["single_use", "sales_invoice"],
		as_dict=True,
		for_update=True,
	)
	if not cert or not cert.single_use:
		return
	if cert.sales_invoice and cert.sales_invoice != doc.name:
		frappe.throw(
			_("Single-use certificate {0} is used by {1}. Save the invoice again to tax it.").format(
				doc.us_exemption_certificate, cert.sales_invoice
			),
			title=_("Sales Tax"),
		)
	frappe.db.set_value("Exemption Certificate", doc.us_exemption_certificate, "sales_invoice", doc.name)


def warn_when_filed(doc, cancel=False):
	state = ship_to_state(doc)
	filed = state and frappe.db.get_value(
		"Sales Tax Return",
		{
			"company": doc.company,
			"state": state,
			"docstatus": 1,
			"basis": "Accrual",
			"period_start": ["<=", doc.posting_date],
			"period_end": [">=", doc.posting_date],
		},
	)
	if filed:
		message = (
			_("Sales Tax Return {0} for this date is filed and includes this invoice. Amend the return.")
			if cancel
			else _(
				"Sales Tax Return {0} for this date is filed and does not include this invoice. Amend the return."
			)
		)
		frappe.msgprint(
			message.format(filed),
			title=_("Sales Tax"),
			indicator="orange",
		)


def before_cancel_sales_invoice(doc, method=None):
	"""The cancel of a sale in a filed period changes the tax of that return: a warning."""
	if applies(doc.company, "sales_tax"):
		warn_when_filed(doc, cancel=True)


def on_cancel_sales_invoice(doc, method=None):
	if doc.get("us_exemption_certificate"):
		frappe.db.set_value(
			"Exemption Certificate",
			{"name": doc.us_exemption_certificate, "sales_invoice": doc.name},
			"sales_invoice",
			None,
		)


@frappe.whitelist(methods=["POST"])
def get_invoice_tax_state(invoice: str | dict) -> dict:
	"""For the strip of the Sales Invoice form (a draft is sent as its values)."""
	values = frappe.parse_json(invoice) if isinstance(invoice, str) else dict(invoice)
	values["doctype"] = "Sales Invoice"
	doc = frappe.get_doc(values)
	frappe.has_permission("Exemption Certificate", "read", throw=True)
	if doc.get("customer"):
		frappe.has_permission("Customer", "read", doc=doc.customer, throw=True)
	for field in ("shipping_address_name", "customer_address"):
		if doc.get(field):
			frappe.has_permission("Address", "read", doc=doc.get(field), throw=True)
	if doc.get("name") and frappe.db.exists("Sales Invoice", doc.name):
		frappe.has_permission("Sales Invoice", "read", doc=doc.name, throw=True)
	else:
		frappe.has_permission("Sales Invoice", "create", throw=True)
	frappe.has_permission("Company", "read", doc.company, throw=True)
	return tax_state(doc)


def update_statuses(on_date=None):
	"""Daily job: the status of each certificate from its dates, and the renewal requests."""
	on_date = getdate(on_date or nowdate())
	for cert in frappe.get_all(
		"Exemption Certificate",
		filters={"expires_on": ["is", "set"], "received": 1},
		fields=["name", "expires_on", "status", "renewal_requested_on"],
	):
		status = status_of(cert.expires_on, on_date)
		if status != cert.status:
			frappe.db.set_value("Exemption Certificate", cert.name, "status", status, update_modified=False)
		if (
			status != "Expired"
			and not cert.renewal_requested_on
			and getdate(cert.expires_on) <= add_days(on_date, RENEWAL_DAYS)
		):
			try:
				request_renewal(cert.name, on_date)
			except frappe.ValidationError:
				frappe.clear_last_message()


@frappe.whitelist(methods=["POST"])
def send_renewal_request(certificate: str) -> str:
	"""Email the customer a request for a new certificate before this one expires."""
	frappe.has_permission("Exemption Certificate", "write", doc=certificate, throw=True)
	return request_renewal(certificate, nowdate())


def request_renewal(certificate: str, on_date) -> str:
	cert = frappe.get_doc("Exemption Certificate", certificate)
	email = frappe.db.get_value("Customer", cert.customer, "email_id")
	if not email:
		frappe.throw(_("Customer {0} has no email address.").format(cert.customer), title=_("Renewal"))
	states = ", ".join(row.state for row in cert.states)
	frappe.sendmail(
		recipients=[email],
		subject=_("Your sales tax exemption certificate for {0} expires on {1}").format(
			cert.company, frappe.format(cert.expires_on, "Date")
		),
		message=_(
			"Dear customer,<br><br>Your exemption certificate {0} for {1} ({2}) expires on {3}. Please send us a new certificate before that date, so that we can keep your purchases exempt.<br><br>{4}"
		).format(
			frappe.utils.escape_html(cert.certificate_number or cert.name),
			frappe.utils.escape_html(states),
			frappe.utils.escape_html(cert.reason),
			frappe.format(cert.expires_on, "Date"),
			frappe.utils.escape_html(cert.company),
		),
		reference_doctype=cert.doctype,
		reference_name=cert.name,
	)
	frappe.db.set_value(
		"Exemption Certificate",
		cert.name,
		"renewal_requested_on",
		getdate(on_date or nowdate()),
		update_modified=False,
	)
	return email
