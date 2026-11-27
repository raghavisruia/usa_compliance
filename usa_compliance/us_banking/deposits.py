"""Guided setup, step "Bank deposits" (DEP-01): checks and cash that a US company receives wait in
the Undeposited Funds account until a Bank Deposit (core C8) takes them to the bank.
"""

import frappe
from frappe import _
from frappe.utils import cint


def receipt_modes() -> list[str]:
	"""The modes of payment of checks and cash: of type Cash, or that need a cheque book."""
	return frappe.get_all(
		"Mode of Payment",
		filters={"enabled": 1},
		or_filters=[["type", "=", "Cash"], ["requires_cheque_book", "=", 1]],
		pluck="name",
		order_by="name",
	)


def deposits_state(company: str) -> dict:
	account = frappe.db.get_value(
		"Account", {"company": company, "account_type": "Undeposited Funds", "is_group": 0}, "name"
	)
	modes = receipt_modes()
	held = frappe.get_all(
		"Mode of Payment Account",
		filters={"company": company, "parent": ["in", modes or [""]], "receipt_account": account or ""},
		pluck="parent",
	)
	return {
		"done": bool(cint(frappe.db.get_value("Company", company, "us_deposits_saved"))),
		"account": account,
		"modes": modes,
		"held": sorted(held),
		"use_undeposited_funds": bool(account and held),
	}


@frappe.whitelist(methods=["POST"])
def save_deposits_step(company: str, use_undeposited_funds: int | str = 1) -> dict:
	from erpnext.accounts.doctype.bank_deposit.bank_deposit import set_up_undeposited_funds

	from usa_compliance.usa_compliance.page.usa_compliance_setup.usa_compliance_setup import (
		check_can_set_up,
		check_us_company,
	)

	check_can_set_up()
	check_us_company(company)
	frappe.has_permission("Company", "write", company, throw=True)
	frappe.has_permission("Mode of Payment", "write", throw=True)
	modes = receipt_modes()
	if cint(use_undeposited_funds):
		if not modes:
			frappe.throw(
				_("No mode of payment of type Cash or for checks is enabled."), title=_("Bank deposits")
			)
		set_up_undeposited_funds(company, modes)
	else:
		# Only the Receipt Accounts that this step set (Undeposited Funds); one that a user set stays
		account = deposits_state(company)["account"]
		for row in frappe.get_all(
			"Mode of Payment Account",
			filters={"company": company, "parent": ["in", modes or [""]], "receipt_account": account or ""},
			fields=["name"],
		):
			frappe.db.set_value("Mode of Payment Account", row.name, "receipt_account", None)
	frappe.db.set_value("Company", company, "us_deposits_saved", 1)
	return deposits_state(company)
