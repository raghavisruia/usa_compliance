"""P13: the reports on 50,000 sales invoices. A dev tool, not a test of the gate:

    bench --site <site> execute usa_compliance.tests.perf_50k.run

It writes 50,000 submitted Sales Invoices with one item and one tax row each, in 4 states, and their
GL Entries and Payment Ledger Entries with bulk inserts in one transaction, times the reports that
read them, and rolls back: nothing stays on the site.
"""

import time
from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate

COUNT = 50_000
COMPANY = "_Test Perf Co"
STATES = ("TX", "WA", "OH", "CO")


def timed(label, fn, out):
	start = time.monotonic()
	result = fn()
	rows = len(result[1]) if isinstance(result, tuple) else len(result or [])
	out.append((label, round(time.monotonic() - start, 2), rows))


def setup():
	from usa_compliance.tests.utils import make_company, set_area

	set_area("enable_sales_tax", True)
	set_area("enable_state_local", True)
	make_company(COMPANY, abbr="_TPF")
	group = frappe.db.get_value("Customer Group", {"is_group": 0})
	customers = []
	for state in STATES:
		name = f"_Test Perf Customer {state}"
		if not frappe.db.exists("Customer", name):
			frappe.get_doc({"doctype": "Customer", "customer_name": name, "customer_group": group}).insert()
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": name,
				"address_type": "Shipping",
				"address_line1": "1 Perf Road",
				"city": "Perf",
				"country": "United States",
				"us_state_code": state,
				"pincode": "75001"
				if state == "TX"
				else "98001"
				if state == "WA"
				else "43001"
				if state == "OH"
				else "80201",
				"links": [{"link_doctype": "Customer", "link_name": name}],
			}
		).insert()
		customers.append((name, address.name))
	item = "_Test Perf Item"
	if not frappe.db.exists("Item", item):
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
				"is_stock_item": 0,
			}
		).insert()
	return customers, item


def bulk(customers, item):
	debtors = frappe.get_cached_value("Company", COMPANY, "default_receivable_account")
	income = frappe.get_cached_value("Company", COMPANY, "default_income_account")
	tax = frappe.db.get_value("Account", {"company": COMPANY, "account_type": "Tax", "is_group": 0})
	cost_center = frappe.get_cached_value("Company", COMPANY, "cost_center")
	now = frappe.utils.now()
	start = getdate("2026-01-01")
	si, items, taxes, gl, ple = [], [], [], [], []
	for i in range(COUNT):
		customer, address = customers[i % len(customers)]
		name = f"PERF-SI-{i:06d}"
		date = add_days(start, i % 365)
		si.append(
			(
				name,
				now,
				now,
				"Administrator",
				"Administrator",
				1,
				COMPANY,
				customer,
				customer,
				date,
				date,
				address,
				address,
				"USD",
				1,
				1,
				100.0,
				100.0,
				8.0,
				108.0,
				108.0,
				108.0,
				debtors,
				"Unpaid",
			)
		)
		items.append(
			(
				f"{name}-I",
				now,
				now,
				"Administrator",
				"Administrator",
				1,
				name,
				"Sales Invoice",
				"items",
				1,
				item,
				item,
				1,
				100.0,
				100.0,
				100.0,
				100.0,
				income,
				cost_center,
				"Nos",
				1,
			)
		)
		taxes.append(
			(
				f"{name}-T",
				now,
				now,
				"Administrator",
				"Administrator",
				1,
				name,
				"Sales Invoice",
				"taxes",
				1,
				"On Net Total",
				tax,
				"Sales tax",
				8.0,
				8.0,
				8.0,
				cost_center,
			)
		)
		for j, (account, debit, credit) in enumerate(
			((debtors, 108.0, 0.0), (income, 0.0, 100.0), (tax, 0.0, 8.0))
		):
			gl.append(
				(
					f"{name}-G{j}",
					now,
					now,
					"Administrator",
					"Administrator",
					1,
					COMPANY,
					date,
					account,
					debit,
					credit,
					debit,
					credit,
					"Sales Invoice",
					name,
					"Customer" if account == debtors else None,
					customer if account == debtors else None,
					cost_center,
					0,
					"USD",
				)
			)
		ple.append(
			(
				f"{name}-P",
				now,
				now,
				"Administrator",
				"Administrator",
				1,
				COMPANY,
				date,
				debtors,
				"Customer",
				customer,
				"Sales Invoice",
				name,
				"Sales Invoice",
				name,
				108.0,
				108.0,
				"USD",
				0,
				date,
			)
		)
	frappe.db.bulk_insert(
		"Sales Invoice",
		(
			"name",
			"creation",
			"modified",
			"owner",
			"modified_by",
			"docstatus",
			"company",
			"customer",
			"customer_name",
			"posting_date",
			"due_date",
			"customer_address",
			"shipping_address_name",
			"currency",
			"conversion_rate",
			"plc_conversion_rate",
			"net_total",
			"base_net_total",
			"total_taxes_and_charges",
			"grand_total",
			"base_grand_total",
			"outstanding_amount",
			"debit_to",
			"status",
		),
		si,
		chunk_size=5000,
	)
	frappe.db.bulk_insert(
		"Sales Invoice Item",
		(
			"name",
			"creation",
			"modified",
			"owner",
			"modified_by",
			"docstatus",
			"parent",
			"parenttype",
			"parentfield",
			"idx",
			"item_code",
			"item_name",
			"qty",
			"rate",
			"amount",
			"net_amount",
			"base_net_amount",
			"income_account",
			"cost_center",
			"uom",
			"conversion_factor",
		),
		items,
		chunk_size=5000,
	)
	frappe.db.bulk_insert(
		"Sales Taxes and Charges",
		(
			"name",
			"creation",
			"modified",
			"owner",
			"modified_by",
			"docstatus",
			"parent",
			"parenttype",
			"parentfield",
			"idx",
			"charge_type",
			"account_head",
			"description",
			"rate",
			"tax_amount",
			"base_tax_amount",
			"cost_center",
		),
		taxes,
		chunk_size=5000,
	)
	frappe.db.bulk_insert(
		"GL Entry",
		(
			"name",
			"creation",
			"modified",
			"owner",
			"modified_by",
			"docstatus",
			"company",
			"posting_date",
			"account",
			"debit",
			"credit",
			"debit_in_account_currency",
			"credit_in_account_currency",
			"voucher_type",
			"voucher_no",
			"party_type",
			"party",
			"cost_center",
			"is_cancelled",
			"account_currency",
		),
		gl,
		chunk_size=5000,
	)
	frappe.db.bulk_insert(
		"Payment Ledger Entry",
		(
			"name",
			"creation",
			"modified",
			"owner",
			"modified_by",
			"docstatus",
			"company",
			"posting_date",
			"account",
			"party_type",
			"party",
			"voucher_type",
			"voucher_no",
			"against_voucher_type",
			"against_voucher_no",
			"amount",
			"amount_in_account_currency",
			"account_currency",
			"delinked",
			"due_date",
		),
		ple,
		chunk_size=5000,
	)


def run():
	out = []
	try:
		with patch.object(frappe.db, "commit"):
			customers, item = setup()
			t0 = time.monotonic()
			bulk(customers, item)
			out.append(("bulk insert of 50,000 invoices", round(time.monotonic() - t0, 2), COUNT))
			from usa_compliance.us_income_tax import tax_lines
			from usa_compliance.us_sales_tax.report.economic_nexus import economic_nexus
			from usa_compliance.us_sales_tax.report.sales_tax_liability import sales_tax_liability
			from usa_compliance.us_state_and_local.report.gross_receipts_by_state import (
				gross_receipts_by_state,
			)

			timed(
				"Sales Tax Liability, one year",
				lambda: sales_tax_liability.execute(
					{"company": COMPANY, "from_date": "2026-01-01", "to_date": "2026-12-31"}
				),
				out,
			)
			timed(
				"Economic Nexus",
				lambda: economic_nexus.execute({"company": COMPANY, "on_date": "2026-12-31"}),
				out,
			)
			timed(
				"Gross Receipts by State",
				lambda: gross_receipts_by_state.execute({"company": COMPANY, "year": 2026}),
				out,
			)
			timed(
				"Unclaimed property list",
				lambda: __import__("usa_compliance.us_state_and_local.unclaimed", fromlist=["x"]).properties(
					COMPANY, "2029-12-31"
				),
				out,
			)
			if hasattr(tax_lines, "trial_balance"):
				timed(
					"Tax lines trial balance, one year",
					lambda: tax_lines.trial_balance(COMPANY, "2026-01-01", "2026-12-31"),
					out,
				)
	finally:
		frappe.db.rollback()
	for label, seconds, rows in out:
		print(f"{seconds:8.2f} s  {rows:7d} rows  {label}")
	return out
