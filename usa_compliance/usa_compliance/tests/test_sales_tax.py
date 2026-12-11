"""P07 (ST-01 to ST-10, MIG-02): sales and use tax. US-ST-02: use tax self-assessed, GL rows, no
change to the supplier payable, a line in the liability report. Fictitious data, fixed dates."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from usa_compliance.tests import ach_fixtures as fx
from usa_compliance.tests.payee_fixtures import make_bill, payee_company
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_sales_tax import exemption, liability, nexus, provider, registration, use_tax


def core_function(doctype_folder: str, name: str):
	"""A mapper function of ERPNext: in the module "mapper" on develop, in the DocType module on
	version-16 (the app runs on both, P13)."""
	for path in (
		f"erpnext.accounts.doctype.{doctype_folder}.mapper.{name}",
		f"erpnext.accounts.doctype.{doctype_folder}.{doctype_folder}.{name}",
	):
		try:
			return frappe.get_attr(path)
		except ImportError, AttributeError:
			continue
	raise ImportError(name)


def account(company: str, name: str, parent_root: str, account_type: str = "") -> str:
	abbr = frappe.get_cached_value("Company", company, "abbr")
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Account", full):
		parent = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": parent_root, "parent_account": ["is", "set"]},
			"name",
		)
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": name,
				"company": company,
				"parent_account": parent,
				"account_type": account_type,
			}
		).insert(ignore_permissions=True)
	return full


def address(title: str, state: str, link_doctype: str, link_name: str) -> str:
	name = frappe.db.get_value("Address", {"address_title": title})
	if name:
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": title,
				"address_line1": "1 Main St",
				"city": "Testville",
				"state": state,
				"pincode": "98101",
				"country": "United States",
				"links": [{"link_doctype": link_doctype, "link_name": link_name}],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def customer(name: str) -> str:
	if not frappe.db.exists("Customer", name):
		group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": name,
				"customer_group": group,
				"email_id": "buyer@example.com",
			}
		).insert(ignore_permissions=True)
	return name


class SalesTaxCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_area("enable_sales_tax", True)
		cls.company = payee_company()
		cls.tax_account = account(cls.company, "_Test Sales Tax Payable", "Liability", "Tax")
		cls.use_tax_account = account(cls.company, "_Test Use Tax Payable", "Liability", "Tax")
		frappe.db.set_value("Company", cls.company, "us_use_tax_payable_account", cls.use_tax_account)
		cls.suffix = frappe.generate_hash(length=5)

	def invoice(
		self, customer_name, state, amount=100, rate=6.0, posting_date="2026-03-10", submit=True, **values
	):
		addr = address(f"_T ST {customer_name} {state}", state, "Customer", customer_name)
		income = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Income", "is_group": 0}, "name"
		)
		doc = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": self.company,
				"customer": customer_name,
				"posting_date": posting_date,
				"due_date": posting_date,
				"set_posting_time": 1,
				"customer_address": addr,
				"shipping_address_name": addr,
				"items": [
					{
						"item_name": "Widget",
						"description": "Widget",
						"qty": 1,
						"rate": amount,
						"uom": "Nos",
						"income_account": income,
					}
				],
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": self.tax_account,
						"description": f"{state} state tax",
						"rate": rate,
					}
				]
				if rate
				else [],
				**values,
			}
		)
		doc.insert(ignore_permissions=True)
		if submit:
			doc.submit()
		return doc

	def certificate(self, customer_name, states, issued_on="2026-01-01", expires_on=None, **values):
		return frappe.get_doc(
			{
				"doctype": "Exemption Certificate",
				"customer": customer_name,
				"company": self.company,
				"reason": "Resale",
				"form": "SST F0003",
				"received": 1,
				"issued_on": issued_on,
				"expires_on": expires_on,
				"states": [{"state": s} for s in states],
				**values,
			}
		).insert(ignore_permissions=True)


class TestExemption(SalesTaxCase):
	@source("SRC-SST-03", "SRC-SST-04")
	def test_the_reasons_come_from_the_certificate_forms(self):
		"""ST-01: the 13 reasons of section 4 of Form F0003; the MTC certificate is for resale only."""
		from usa_compliance.us_sales_tax.doctype.exemption_certificate.exemption_certificate import (
			form_reasons,
		)

		options = frappe.get_meta("Exemption Certificate").get_field("reason").options.split("\n")[1:]
		self.assertEqual(options, form_reasons()["SST F0003"])
		self.assertEqual((len(options), options[6]), (13, "Resale"))
		buyer = customer(f"_Test ST Form {self.suffix}")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"cannot have the reason",
			self.certificate,
			buyer,
			["TX"],
			form="MTC uniform",
			reason="Direct mail",
		)
		self.assertTrue(self.certificate(buyer, ["TX"], form="MTC uniform").name)

	def test_a_certificate_exempts_its_state_on_its_dates_only(self):
		"""ST-01, ST-02: exempt with the certificate; taxed when it expired; taxable in another state."""
		buyer = customer(f"_Test ST Buyer {self.suffix}")
		cert = self.certificate(buyer, ["WA", "OR"], expires_on="2026-06-30")
		exempt = self.invoice(buyer, "WA", posting_date="2026-03-10")
		self.assertEqual(
			(exempt.us_exemption_certificate, flt(exempt.total_taxes_and_charges)), (cert.name, 0)
		)
		late = self.invoice(buyer, "WA", posting_date="2026-07-10")
		self.assertFalse(late.us_exemption_certificate)
		self.assertEqual(flt(late.total_taxes_and_charges), 6)
		self.assertEqual(exemption.tax_state(late)["kind"], "expired")
		other = self.invoice(buyer, "CA", posting_date="2026-03-10")
		self.assertEqual(exemption.tax_state(other)["kind"], "taxable")

	def test_an_exemption_removes_only_the_sales_tax_and_gives_it_back(self):
		"""ST-02 (review 1 B2, M1): a freight row stays; when the draft ships to a state with no
		certificate, its sales tax rows come back."""
		buyer = customer(f"_Test ST Freight {self.suffix}")
		self.certificate(buyer, ["WA"])
		freight = account(self.company, "_Test ST Freight", "Income")
		inv = self.invoice(
			buyer,
			"WA",
			submit=False,
			taxes=[
				{
					"charge_type": "Actual",
					"account_head": freight,
					"description": "Freight",
					"tax_amount": 25,
				},
				{
					"charge_type": "On Net Total",
					"account_head": self.tax_account,
					"description": "WA tax",
					"rate": 6,
				},
			],
		)
		self.assertEqual(([t.account_head for t in inv.taxes], flt(inv.grand_total)), ([freight], 125))
		inv.shipping_address_name = inv.customer_address = address(
			f"_T ST {buyer} OR", "OR", "Customer", buyer
		)
		inv.save(ignore_permissions=True)
		self.assertFalse(inv.us_exemption_certificate)
		self.assertEqual(
			(sorted(t.account_head for t in inv.taxes), flt(inv.grand_total)),
			(sorted([freight, self.tax_account]), 131),
		)
		self.assertFalse(inv.us_removed_taxes)

	def test_charges_on_other_rows_stay_and_the_tax_comes_back_in_place(self):
		"""Review 2 findings 4 and 5: a surcharge on freight stays; a tax on the freight total comes
		back in its place with its row; the tax never comes back twice."""
		buyer = customer(f"_Test ST Rows {self.suffix}")
		self.certificate(buyer, ["WA"])
		freight = account(self.company, "_Test ST Freight", "Income")
		taxes = [
			{"charge_type": "Actual", "account_head": freight, "description": "Freight", "tax_amount": 20},
			{
				"charge_type": "On Previous Row Amount",
				"row_id": "1",
				"account_head": freight,
				"description": "Fuel",
				"rate": 10,
			},
			{
				"charge_type": "On Previous Row Total",
				"row_id": "2",
				"account_head": self.tax_account,
				"description": "WA tax",
				"rate": 6,
			},
		]
		inv = self.invoice(buyer, "WA", submit=False, taxes=taxes)
		self.assertEqual(
			([t.description for t in inv.taxes], flt(inv.grand_total)), (["Freight", "Fuel"], 122)
		)
		wa, oregon = inv.customer_address, address(f"_T ST {buyer} OR", "OR", "Customer", buyer)
		inv.shipping_address_name = inv.customer_address = oregon
		inv.save(ignore_permissions=True)
		self.assertEqual([t.description for t in inv.taxes], ["Freight", "Fuel", "WA tax"])
		self.assertEqual((inv.taxes[2].charge_type, inv.taxes[2].row_id), ("On Previous Row Total", "2"))
		self.assertEqual(flt(inv.grand_total), 129.32)
		# Exempt again; the tax comes back on the form (a template, a tax rule) and is saved exempt
		inv.shipping_address_name = inv.customer_address = wa
		inv.save(ignore_permissions=True)
		inv.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.tax_account,
				"description": "WA tax",
				"rate": 6,
			},
		)
		inv.save(ignore_permissions=True)
		inv.shipping_address_name = inv.customer_address = oregon
		inv.save(ignore_permissions=True)
		# One tax row, not two
		self.assertEqual(
			([t.description for t in inv.taxes], flt(inv.grand_total)), (["Freight", "Fuel", "WA tax"], 128)
		)

	def test_an_item_tax_template_does_not_tax_an_exempt_sale(self):
		"""Review 4 M1."""
		buyer = customer(f"_Test ST ItemTax {self.suffix}")
		self.certificate(buyer, ["WA"])
		inv = self.invoice(buyer, "WA", rate=0, submit=False)
		inv.items[0].item_tax_rate = frappe.as_json({self.tax_account: 6})
		inv.save(ignore_permissions=True)
		self.assertEqual((flt(inv.total_taxes_and_charges), len(inv.taxes)), (0, 0))

	def test_an_untaxed_item_is_a_non_taxable_sale(self):
		"""Final review B-M1: an invoice of a taxed item of 100 and an item of 50 with no sales tax
		(item tax template of 0 percent) gives taxable sales of 100, not 150."""
		buyer = customer(f"_Test ST Mixed {self.suffix}")
		inv = self.invoice(buyer, "NM", amount=100, posting_date="2026-06-17", submit=False)
		template = f"_Test ST Zero {self.suffix}"
		if not frappe.db.exists("Item Tax Template", {"title": template}):
			frappe.get_doc(
				{
					"doctype": "Item Tax Template",
					"title": template,
					"company": self.company,
					"taxes": [{"tax_type": self.tax_account, "tax_rate": 0}],
				}
			).insert(ignore_permissions=True)
		zero = frappe.db.get_value("Item Tax Template", {"title": template})
		inv.append(
			"items",
			{
				"item_name": "Service",
				"description": "Service",
				"qty": 1,
				"rate": 50,
				"uom": "Nos",
				"income_account": inv.items[0].income_account,
				"item_tax_template": zero,
				"item_tax_rate": frappe.as_json({self.tax_account: 0}),
			},
		)
		inv.save(ignore_permissions=True)
		inv.submit()
		rows = [
			r
			for r in liability.liability(self.company, "2026-06-17", "2026-06-17", "NM")
			if not r["jurisdiction"]
		]
		self.assertEqual(
			(sum(r["gross_sales"] for r in rows), sum(r["taxable_sales"] for r in rows)), (150, 100)
		)
		self.assertEqual(sum(r["non_taxable_sales"] for r in rows), 50)
		# A full credit note of the invoice in the same period takes both back (review 2 B1)
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		note = make_return_doc("Sales Invoice", inv.name)
		note.posting_date = note.due_date = "2026-06-17"
		note.set_posting_time = 1
		note.insert(ignore_permissions=True)
		note.submit()
		rows = [
			r
			for r in liability.liability(self.company, "2026-06-17", "2026-06-17", "NM")
			if not r["jurisdiction"]
		]
		self.assertEqual(
			(
				sum(r["gross_sales"] for r in rows),
				sum(r["taxable_sales"] for r in rows),
				sum(r["non_taxable_sales"] for r in rows),
			),
			(0, 0, 0),
		)

	def test_tax_added_after_the_exemption_is_removed_again(self):
		"""Review 5 B2: a path that adds taxes after `before_validate` (the POS Profile of a POS
		invoice) does not tax an exempt sale."""
		buyer = customer(f"_Test ST POSX {self.suffix}")
		self.certificate(buyer, ["WA"])
		inv = self.invoice(buyer, "WA", submit=False)
		self.assertTrue(inv.us_exemption_certificate)
		inv.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.tax_account,
				"description": "WA tax",
				"rate": 6,
			},
		)
		inv.calculate_taxes_and_totals()
		self.assertEqual(flt(inv.grand_total), 106)
		exemption.validate_sales_invoice(inv)
		self.assertEqual((len(inv.taxes), flt(inv.grand_total)), (0, 100))

	def test_pos_credit_notes_consolidated_and_pos_invoices(self):
		"""Review 6 B1, B2: the credit note of an exempt sale adds no tax; a consolidated invoice of
		POS Invoices keeps what they charged; a POS Invoice is exempt like a Sales Invoice."""
		buyer = customer(f"_Test ST POSR {self.suffix}")
		self.certificate(buyer, ["WA"])
		inv = self.invoice(buyer, "WA")
		self.assertTrue(inv.us_exemption_certificate)
		note = frappe.new_doc("Sales Invoice")
		note.update({"company": self.company, "customer": buyer, "is_return": 1, "return_against": inv.name})
		exemption.before_validate_sales_invoice(note)
		self.assertTrue(note.flags.dont_auto_add_taxes)
		note.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.tax_account,
				"description": "WA tax",
				"rate": 6,
			},
		)
		note.append("items", {"item_name": "Widget", "qty": -1, "rate": 100, "uom": "Nos"})
		note.us_exemption_certificate = inv.us_exemption_certificate
		note.calculate_taxes_and_totals()
		exemption.validate_sales_invoice(note)
		self.assertEqual(len(note.taxes), 0)
		# A consolidated invoice keeps the tax rows of the POS Invoices
		merged = self.invoice(buyer, "WA", submit=False, is_consolidated=1)
		self.assertEqual(flt(merged.total_taxes_and_charges), 6)
		# The POS Invoice mode of the till is not exempted; it warns (DEC-161)
		self.assertFalse(frappe.get_meta("POS Invoice").has_field("us_exemption_certificate"))
		pos = frappe._dict(
			company=self.company,
			customer=buyer,
			shipping_address_name=inv.shipping_address_name,
			posting_date="2026-03-10",
		)
		with patch.object(frappe, "msgprint") as msgprint:
			exemption.warn_pos_invoice(pos)
		self.assertIn(inv.us_exemption_certificate, msgprint.call_args.args[0])

	def test_a_card_at_the_till_cannot_overpay_an_exempt_sale(self):
		"""Review 7 M1: the total fell when the sales tax went; a card gives no change."""
		card = f"_T ST Card {self.suffix}"
		frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": card, "type": "Bank"}).insert(
			ignore_permissions=True
		)
		sale = frappe._dict(
			is_pos=1,
			grand_total=100,
			rounded_total=100,
			paid_amount=106,
			currency="USD",
			payments=[frappe._dict(mode_of_payment=card, amount=106)],
		)
		self.assertRaisesRegex(
			frappe.ValidationError, "the total is", exemption.refuse_card_overpayment, sale
		)
		# Review 8 finding 4: cash 50 and card 60 on 100 is right (the change comes from the cash)
		cash = (
			frappe.db.get_value("Mode of Payment", {"type": "Cash"})
			or frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": f"_T ST Cash {self.suffix}", "type": "Cash"}
			)
			.insert(ignore_permissions=True)
			.name
		)
		sale.payments = [
			frappe._dict(mode_of_payment=cash, amount=50),
			frappe._dict(mode_of_payment=card, amount=60),
		]
		exemption.refuse_card_overpayment(sale)

	def test_an_invoice_with_no_address_takes_the_customer_default(self):
		"""Review 6 m1: the state before ERPNext fills the address."""
		buyer = customer(f"_Test ST NoAddr {self.suffix}")
		address(f"_T ST {buyer} WA", "WA", "Customer", buyer)
		self.assertEqual(exemption.ship_to_state(frappe._dict(customer=buyer)), "WA")

	def test_a_renewed_certificate_gets_a_new_renewal_request(self):
		"""Review 4 m4."""
		buyer = customer(f"_Test ST Renew2 {self.suffix}")
		cert = self.certificate(buyer, ["WA"], expires_on="2026-04-01")
		frappe.db.set_value("Exemption Certificate", cert.name, "renewal_requested_on", "2026-03-10")
		cert.reload()
		cert.expires_on = "2027-04-01"
		cert.save(ignore_permissions=True)
		self.assertIsNone(cert.renewal_requested_on)

	def test_a_credit_note_follows_its_invoice(self):
		"""Review 2 finding 1: a certificate made after a taxed sale does not take the tax out of its
		credit note."""
		make_sales_return = core_function("sales_invoice", "make_sales_return")

		buyer = customer(f"_Test ST Return CN {self.suffix}")
		inv = self.invoice(buyer, "WA", posting_date="2026-01-10")
		self.certificate(buyer, ["WA"], issued_on="2026-03-01", single_use=1)
		note = make_sales_return(inv.name)
		note.update({"posting_date": "2026-04-10", "set_posting_time": 1})
		note.insert(ignore_permissions=True)
		note.submit()
		self.assertEqual((flt(note.total_taxes_and_charges), note.us_exemption_certificate), (-6, None))

	def test_the_strip_method_takes_only_a_sales_invoice(self):
		"""Review 1 m1: the values are read as a Sales Invoice, whatever doctype the client sends."""
		buyer = customer(f"_Test ST Strip {self.suffix}")
		addr = address(f"_T ST {buyer} WA", "WA", "Customer", buyer)
		state = exemption.get_invoice_tax_state(
			{"doctype": "ToDo", "company": self.company, "customer": buyer, "shipping_address_name": addr}
		)
		self.assertEqual((state["kind"], state["state"]), ("taxable", "WA"))

	def test_a_single_use_certificate_covers_one_invoice(self):
		buyer = customer(f"_Test ST Single {self.suffix}")
		self.certificate(buyer, ["WA"], single_use=1)
		first = self.invoice(buyer, "WA")
		second = self.invoice(buyer, "WA")
		self.assertTrue(first.us_exemption_certificate)
		self.assertFalse(second.us_exemption_certificate)

	def test_a_certificate_not_received_exempts_nothing_and_status_follows_the_dates(self):
		buyer = customer(f"_Test ST Draft {self.suffix}")
		used = self.invoice(buyer, "OR").name
		draft = self.certificate(buyer, ["WA"], received=0, sales_invoice=used)
		self.assertEqual((draft.status, draft.sales_invoice), ("Not received", None))
		self.assertEqual(frappe.get_meta("Exemption Certificate").get_field("received").default, "0")
		self.assertFalse(self.invoice(buyer, "WA").us_exemption_certificate)
		self.assertEqual(exemption.status_of("2026-03-01", "2026-03-10"), "Expired")
		self.assertEqual(exemption.status_of("2026-04-15", "2026-03-10"), "Expiring")
		self.assertEqual(exemption.status_of("2026-12-31", "2026-03-10"), "Valid")

	def test_a_renewal_request_goes_before_the_expiry(self):
		buyer = customer(f"_Test ST Renew {self.suffix}")
		cert = self.certificate(buyer, ["WA"], expires_on="2026-04-01")
		with patch.object(frappe, "sendmail") as sendmail:
			exemption.update_statuses("2026-03-10")
		# Only the call of this certificate (other certificates of the site may get one too)
		mine = [c for c in sendmail.call_args_list if c.kwargs.get("reference_name") == cert.name]
		self.assertEqual(len(mine), 1)
		self.assertEqual(
			str(frappe.db.get_value("Exemption Certificate", cert.name, "renewal_requested_on")), "2026-03-10"
		)

	def test_a_marketplace_sale_charges_no_tax(self):
		"""ST-07."""
		buyer = customer(f"_Test ST Market {self.suffix}")
		inv = self.invoice(buyer, "TX", us_marketplace_sale=1)
		self.assertEqual(flt(inv.total_taxes_and_charges), 0)
		self.assertEqual(exemption.tax_state(inv)["kind"], "marketplace")


class TestUseTax(SalesTaxCase):
	@source("SRC-SST-06")
	def test_use_tax_is_self_assessed_without_a_change_to_the_payable(self):
		"""US-ST-02: Dr expense, Cr Use Tax Payable; the supplier payable stays; a line in the
		liability report."""
		supplier = fx.supplier(f"_Test ST Vendor {self.suffix}")
		pi = frappe.get_doc(
			"Purchase Invoice", make_bill(self.company, supplier, 200, posting_date="2026-03-12")
		)
		self.assertEqual(pi.us_use_tax_state, "Not reviewed")
		payable_before = flt(pi.outstanding_amount)
		entry = frappe.get_doc("Journal Entry", use_tax.self_assess(pi.name, rate=6))
		rows = {
			(r.account, flt(r.debit_in_account_currency), flt(r.credit_in_account_currency))
			for r in entry.accounts
		}
		self.assertIn((pi.items[0].expense_account, 12.0, 0.0), rows)
		self.assertIn((self.use_tax_account, 0.0, 12.0), rows)
		pi.reload()
		self.assertEqual(
			(pi.us_use_tax_state, flt(pi.us_use_tax_amount), flt(pi.outstanding_amount)),
			("Self-assessed", 12, payable_before),
		)
		lines = [
			r
			for r in liability.liability(self.company, "2026-03-12", "2026-03-12")
			if r["jurisdiction"] == liability.USE_TAX
		]
		self.assertEqual(sum(r["tax"] for r in lines), 12)
		self.assertRaisesRegex(frappe.ValidationError, "assessed already", use_tax.self_assess, pi.name, 6)

	def test_use_tax_on_a_stock_item_goes_to_the_use_tax_expense_account(self):
		"""Review 1 B5: not to Stock Received But Not Billed; and an assessment can be undone."""
		supplier = fx.supplier(f"_Test ST Vendor3 {self.suffix}")
		item = f"_Test ST Stock {self.suffix}"
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item,
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
				"stock_uom": "Nos",
				"is_stock_item": 1,
			}
		).insert(ignore_permissions=True)
		pi = frappe.get_doc(
			"Purchase Invoice", make_bill(self.company, supplier, 100, posting_date="2026-03-14")
		)
		frappe.db.set_value("Purchase Invoice Item", pi.items[0].name, "item_code", item)
		frappe.db.set_value("Company", self.company, "us_use_tax_expense_account", None)
		self.assertRaisesRegex(
			frappe.ValidationError, "Use Tax Expense Account", use_tax.self_assess, pi.name, 6
		)
		expense = account(self.company, "_Test ST Use Tax Expense", "Expense")
		frappe.db.set_value("Company", self.company, "us_use_tax_expense_account", expense)
		entry = frappe.get_doc("Journal Entry", use_tax.self_assess(pi.name, rate=6))
		self.assertEqual({(r.account, flt(r.debit)) for r in entry.accounts if flt(r.debit)}, {(expense, 6)})
		with patch.object(use_tax, "filed_return", lambda doc: "STR-FILED"):
			self.assertRaisesRegex(frappe.ValidationError, "STR-FILED", use_tax.undo_self_assessment, pi.name)
			self.assertRaisesRegex(
				frappe.ValidationError, "STR-FILED", frappe.get_doc("Purchase Invoice", pi.name).cancel
			)
		use_tax.undo_self_assessment(pi.name)
		self.assertEqual(frappe.db.get_value("Journal Entry", entry.name, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", pi.name, "us_use_tax_state"), "Not reviewed")

	def test_a_debit_note_takes_back_its_part_of_the_use_tax(self):
		"""Review 3 M2."""
		make_debit_note = core_function("purchase_invoice", "make_debit_note")

		supplier = fx.supplier(f"_Test ST Vendor DN {self.suffix}")
		bill = make_bill(self.company, supplier, 400, posting_date="2026-03-20")
		use_tax.self_assess(bill, rate=5)
		note = make_debit_note(bill)
		note.update({"posting_date": "2026-03-25", "set_posting_time": 1})
		note.items[0].rate = 200
		note.insert(ignore_permissions=True)
		note.submit()
		note.reload()
		self.assertEqual((note.us_use_tax_state, flt(note.us_use_tax_amount)), ("Self-assessed", -10))
		entry = frappe.get_doc("Journal Entry", note.us_use_tax_entry)
		self.assertIn(
			(self.use_tax_account, 10.0, 0.0),
			{(r.account, flt(r.debit), flt(r.credit)) for r in entry.accounts},
		)
		self.assertRaisesRegex(
			frappe.ValidationError, "Cancel the debit note first", use_tax.undo_self_assessment, bill
		)

	def test_use_tax_counts_only_the_goods_kept(self):
		"""Review 4 B2, M3: a debit note before the assessment; a debit note is not assessed."""
		make_debit_note = core_function("purchase_invoice", "make_debit_note")

		supplier = fx.supplier(f"_Test ST Vendor Kept {self.suffix}")
		bill = make_bill(self.company, supplier, 400, posting_date="2026-03-26")
		note = make_debit_note(bill)
		note.update({"posting_date": "2026-03-27", "set_posting_time": 1})
		note.items[0].rate = 200
		note.insert(ignore_permissions=True)
		note.submit()
		entry = frappe.get_doc("Journal Entry", use_tax.self_assess(bill, rate=5))
		self.assertEqual(flt(entry.total_debit), 10)
		self.assertRaisesRegex(
			frappe.ValidationError, "takes its use tax", use_tax.mark_not_taxable, note.name
		)

	def test_all_goods_back_leaves_no_use_tax(self):
		"""Review 5 B1: debit note, assessment, then a second debit note for the rest."""
		make_debit_note = core_function("purchase_invoice", "make_debit_note")

		supplier = fx.supplier(f"_Test ST Vendor All {self.suffix}")
		source = frappe.copy_doc(
			frappe.get_doc(
				"Purchase Invoice", make_bill(self.company, supplier, 500, posting_date="2026-03-28")
			)
		)
		source.items[0].qty = 2
		source.insert(ignore_permissions=True)
		source.reload()
		source.submit()
		bill = source.name
		notes = []
		for day in ("2026-03-29", "2026-03-30"):
			if notes:
				use_tax.self_assess(bill, rate=10)
			note = make_debit_note(bill)
			note.update({"posting_date": day, "set_posting_time": 1})
			note.items[0].qty = -1
			note.insert(ignore_permissions=True)
			note.submit()
			notes.append(note.name)
		self.assertEqual(flt(frappe.db.get_value("Purchase Invoice", bill, "us_use_tax_amount")), 50)
		# Review 8 finding 5: the review page shows the use tax net of the take-backs
		data = use_tax.get_use_tax_review(self.company, "2026-03-28", "2026-03-28", "Self-assessed")
		self.assertEqual({r.name: r.use_tax_net for r in data["rows"]}[bill], 0)
		taken = frappe.db.get_value("Purchase Invoice", notes[1], "us_use_tax_amount")
		self.assertEqual(flt(taken), -50)

	def test_a_real_filed_return_stops_a_self_assessment(self):
		"""Review 4 m6: the query of the filed return, with no mock."""
		frappe.db.delete("Sales Tax Return", {"company": self.company})
		frappe.db.delete("Tax Registration", {"company": self.company})
		supplier = fx.supplier(f"_Test ST Vendor Real {self.suffix}")
		bill = make_bill(self.company, supplier, 100, posting_date="2026-09-15")
		frappe.db.set_value(
			"Purchase Invoice",
			bill,
			"shipping_address",
			address(f"_T ST Dock {self.suffix}", "NM", "Company", self.company),
		)
		state = use_tax.use_tax_state(frappe.get_doc("Purchase Invoice", bill))
		self.assertEqual(state, "NM")
		reg = frappe.get_doc(
			{
				"doctype": "Tax Registration",
				"company": self.company,
				"state": state,
				"tax_type": "Sales and use",
				"frequency": "Monthly",
				"due_day": 20,
				"start_date": "2026-01-01",
				"accounts": [{"account": self.use_tax_account}],
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Sales Tax Return",
				"registration": reg.name,
				"period_start": "2026-09-01",
				"period_end": "2026-09-30",
				"filed_on": "2026-10-15",
			}
		).insert(ignore_permissions=True).submit()
		self.assertRaisesRegex(frappe.ValidationError, "is filed", use_tax.self_assess, bill, 5)

	def test_a_filed_return_stops_changes_to_its_use_tax(self):
		"""Review 3 M1, m2: no self-assessment, undo or cancel in a filed period."""
		supplier = fx.supplier(f"_Test ST Vendor Filed {self.suffix}")
		late = make_bill(self.company, supplier, 100, posting_date="2026-03-21")
		done = make_bill(self.company, supplier, 100, posting_date="2026-03-22")
		use_tax.self_assess(done, rate=5)
		with patch.object(use_tax, "filed_return", lambda doc: "STR-FILED"):
			self.assertRaisesRegex(frappe.ValidationError, "STR-FILED", use_tax.self_assess, late, 5)
			self.assertRaisesRegex(frappe.ValidationError, "STR-FILED", use_tax.undo_self_assessment, done)
			self.assertRaisesRegex(
				frappe.ValidationError, "STR-FILED", frappe.get_doc("Purchase Invoice", done).cancel
			)

	def test_the_server_owns_the_use_tax_fields(self):
		"""Review 8 finding 3: values that a client sends are not kept."""
		supplier = fx.supplier(f"_Test ST Vendor Fake {self.suffix}")
		pi = frappe.copy_doc(
			frappe.get_doc(
				"Purchase Invoice", make_bill(self.company, supplier, 50, posting_date="2026-03-31")
			)
		)
		pi.update({"us_use_tax_state": "Self-assessed", "us_use_tax_amount": 500, "us_use_tax_entry": None})
		pi.insert(ignore_permissions=True)
		self.assertNotEqual(pi.us_use_tax_state, "Self-assessed")
		self.assertEqual(flt(pi.us_use_tax_amount), 0)

	def test_freight_is_not_vendor_tax(self):
		"""Review 1 m5: a purchase whose only charge is freight still needs a use tax review."""
		freight = account(self.company, "_Test ST Freight In", "Expense", "Chargeable")
		tax = account(self.company, "_Test ST Vendor Tax", "Liability", "Tax")
		row = {"add_deduct_tax": "Add", "base_tax_amount": 9}
		self.assertTrue(use_tax.is_untaxed({"taxes": [{**row, "account_head": freight}]}))
		self.assertFalse(use_tax.is_untaxed({"taxes": [{**row, "account_head": tax}]}))
		self.assertTrue(
			use_tax.is_untaxed({"taxes": [{**row, "account_head": tax, "is_tax_withholding_account": 1}]})
		)

	def test_a_purchase_is_marked_not_taxable_and_the_page_counts_it(self):
		supplier = fx.supplier(f"_Test ST Vendor2 {self.suffix}")
		pi = make_bill(self.company, supplier, 50, posting_date="2026-03-13")
		use_tax.mark_not_taxable(pi)
		data = use_tax.get_use_tax_review(self.company, "2026-03-13", "2026-03-13", "Not taxable")
		self.assertIn(pi, [r.name for r in data["rows"]])
		self.assertGreaterEqual(data["counts"]["Not taxable"], 1)
		# Review 7 m4: a debit note is not a purchase to review
		self.assertNotIn(1, [r.get("is_return") for r in data["rows"]])
		# Review 6 m2: a wrong "Not taxable" is undone
		use_tax.mark_not_reviewed(pi)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", pi, "us_use_tax_state"), "Not reviewed")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Enter the use tax rate",
			use_tax.self_assess,
			make_bill(self.company, supplier, 10, posting_date="2026-03-13"),
		)


class TestLiabilityAndReturns(SalesTaxCase):
	def setUp(self):
		# The tests make their own registrations and returns (the delete rolls back)
		for doctype in ("Sales Tax Return", "Tax Registration"):
			for name in frappe.get_all(doctype, filters={"company": self.company}, pluck="name"):
				frappe.db.delete(doctype, name)

	def registration(self, state, basis="Accrual", **values):
		return frappe.get_doc(
			{
				"doctype": "Tax Registration",
				"company": self.company,
				"state": state,
				"tax_type": "Sales and use",
				"frequency": "Monthly",
				"due_day": 20,
				"reporting_basis": basis,
				"start_date": "2026-01-01",
				"accounts": [{"account": self.tax_account}],
				**values,
			}
		).insert(ignore_permissions=True)

	def test_liability_by_state_and_jurisdiction_ties_to_the_accounts(self):
		"""ST-04."""
		buyer = customer(f"_Test ST Liab {self.suffix}")
		self.invoice(buyer, "NV", amount=100, posting_date="2026-02-03")
		self.invoice(buyer, "NV", amount=50, posting_date="2026-02-04")
		rows = [r for r in liability.liability(self.company, "2026-02-01", "2026-02-28", "NV")]
		self.assertEqual(sum(r["tax"] for r in rows), 9)
		self.assertEqual(sum(r["taxable_sales"] for r in rows), 150)
		self.assertEqual({r["jurisdiction"] for r in rows if r["tax"]}, {"NV state tax"})
		self.assertEqual(liability.tie_out(self.company, "2026-02-03", "2026-02-04", [self.tax_account]), 9)

	@source("SRC-SST-06")
	def test_a_cash_basis_state_counts_the_part_paid(self):
		"""ST-06: Washington allows cash basis; half paid in the period is half the tax."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		self.assertIn("WA", liability.cash_basis_states())
		self.assertRaisesRegex(
			frappe.ValidationError, "does not allow cash basis", self.registration, "CA", "Cash"
		)
		self.registration("WA", "Cash")
		buyer = customer(f"_Test ST Cash {self.suffix}")
		inv = self.invoice(buyer, "WA", amount=200, posting_date="2026-04-05")
		pay = get_payment_entry("Sales Invoice", inv.name)
		pay.update(
			{
				"posting_date": "2026-05-10",
				"paid_amount": 106,
				"received_amount": 106,
				"reference_no": "C1",
				"reference_date": "2026-05-10",
			}
		)
		pay.references[0].allocated_amount = 106
		pay.insert(ignore_permissions=True)
		pay.submit()
		april = [r for r in liability.liability(self.company, "2026-04-01", "2026-04-30", "WA") if r["tax"]]
		may = [r for r in liability.liability(self.company, "2026-05-01", "2026-05-31", "WA") if r["tax"]]
		self.assertEqual(april, [])
		self.assertEqual(sum(r["tax"] for r in may), 6)

	def test_a_fee_is_cash_and_a_discount_is_not(self):
		"""Final review 4 B1: on the cash basis, a bank fee kept from the payment is still a payment
		of the full price; a discount (on the write-off account) is no payment."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		self.registration("WA", "Cash")
		expense = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Expense", "is_group": 0}, "name"
		)
		parent = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Expense", "is_group": 1}, "name"
		)
		fee_account = (
			frappe.db.get_value("Account", {"company": self.company, "account_name": "_Test ST Bank Fees"})
			or frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test ST Bank Fees",
					"company": self.company,
					"parent_account": parent,
					"root_type": "Expense",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		frappe.db.set_value("Company", self.company, "write_off_account", expense)
		frappe.clear_document_cache("Company", self.company)
		cost_center = frappe.get_cached_value("Company", self.company, "cost_center")
		totals = {}
		for key, account in (("fee", fee_account), ("discount", expense)):
			buyer = customer(f"_Test ST Fee {key} {self.suffix}")
			inv = self.invoice(buyer, "WA", amount=200, posting_date="2027-02-03")
			pay = get_payment_entry("Sales Invoice", inv.name)
			pay.update(
				{
					"posting_date": "2027-02-10",
					"paid_amount": 202,
					"received_amount": 202,
					"reference_no": f"FEE-{key}",
					"reference_date": "2027-02-10",
				}
			)
			pay.append("deductions", {"account": account, "cost_center": cost_center, "amount": 10})
			pay.insert(ignore_permissions=True)
			pay.submit()
			rows = liability.liability(self.company, "2027-02-10", "2027-02-10", "WA")
			totals[key] = flt(sum(r["tax"] for r in rows), 2) - sum(totals.values())
		# 212 owed: the fee keeps the full tax of 12, the discount of 10 lowers it to 12 * 202 / 212
		self.assertEqual(totals["fee"], 12)
		self.assertEqual(totals["discount"], flt(12 * 202 / 212, 2))

	def test_a_reversal_in_a_later_month_takes_the_tax_back(self):
		"""Final review 6 B-B1: on the cash basis, a receipt in one month and its reversal (a returned
		debit) in the next give the tax, then the tax back."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		self.registration("WA", "Cash")
		buyer = customer(f"_Test ST Reversal {self.suffix}")
		inv = self.invoice(buyer, "WA", amount=100, posting_date="2027-03-02")
		pay = get_payment_entry("Sales Invoice", inv.name)
		pay.update({"posting_date": "2027-03-30", "reference_no": "REV-1", "reference_date": "2027-03-30"})
		pay.insert(ignore_permissions=True)
		pay.submit()
		receivable = inv.debit_to
		bank = pay.paid_to
		cost_center = frappe.get_cached_value("Company", self.company, "cost_center")
		reversal = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Bank Entry",
				"company": self.company,
				"posting_date": "2027-04-02",
				"cheque_no": "RETURNED",
				"cheque_date": "2027-04-02",
				"accounts": [
					{
						"account": receivable,
						"party_type": "Customer",
						"party": buyer,
						"debit_in_account_currency": flt(inv.grand_total),
						"reference_type": "Sales Invoice",
						"reference_name": inv.name,
						"cost_center": cost_center,
					},
					{
						"account": bank,
						"credit_in_account_currency": flt(inv.grand_total),
						"cost_center": cost_center,
					},
				],
			}
		)
		reversal.insert(ignore_permissions=True)
		reversal.submit()
		march = sum(r["tax"] for r in liability.liability(self.company, "2027-03-01", "2027-03-31", "WA"))
		april = sum(r["tax"] for r in liability.liability(self.company, "2027-04-01", "2027-04-30", "WA"))
		self.assertEqual((flt(march, 2), flt(april, 2)), (6, -6))

	@source("SRC-SST-06")
	def test_the_registration_in_force_gives_the_basis(self):
		"""Review 2 finding 3: WA accrual to June, cash from July; an unpaid August sale has no tax
		on the cash return."""
		self.registration("WA", "Accrual", end_date="2026-06-30")
		cash = self.registration("WA", "Cash", start_date="2026-07-01").name
		buyer = customer(f"_Test ST Regs {self.suffix}")
		self.invoice(buyer, "WA", amount=1000, posting_date="2026-08-05")
		doc = frappe.get_doc(
			{
				"doctype": "Sales Tax Return",
				"registration": cash,
				"period_start": "2026-08-01",
				"period_end": "2026-08-31",
			}
		).insert(ignore_permissions=True)
		self.assertEqual((doc.basis, flt(doc.tax_collected)), ("Cash", 0))
		self.assertEqual(
			sum(r["tax"] for r in liability.liability(self.company, "2026-05-01", "2026-05-31", "WA")), 0
		)
		self.invoice(buyer, "WA", amount=100, posting_date="2026-05-05")
		self.assertEqual(
			sum(r["tax"] for r in liability.liability(self.company, "2026-05-01", "2026-05-31", "WA")), 6
		)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"not in the dates",
			frappe.get_doc(
				{
					"doctype": "Sales Tax Return",
					"registration": cash,
					"period_start": "2026-06-01",
					"period_end": "2026-06-30",
				}
			).insert,
		)

	@source("SRC-SST-06")
	def test_pos_and_bank_journal_receipts_are_cash(self):
		"""Review 2 findings 2 and 8: a POS sale is paid on its date; a Journal Entry with a bank
		line is cash whatever its type."""
		self.registration("WA", "Cash")
		buyer = customer(f"_Test ST POS {self.suffix}")
		pos = self.invoice(buyer, "WA", amount=100, posting_date="2026-12-05")
		frappe.db.set_value(
			"Sales Invoice", pos.name, {"is_pos": 1, "base_paid_amount": 110, "base_change_amount": 4}
		)
		inv = self.invoice(buyer, "WA", amount=200, posting_date="2026-12-06")
		_bank, ledger = fx.company_bank_account(f"_T ST Bank3 {self.suffix}")
		receivable = frappe.db.get_value("Sales Invoice", inv.name, "debit_to")
		je = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": self.company,
				"posting_date": "2026-12-07",
				"accounts": [
					{"account": ledger, "debit_in_account_currency": 106},
					{
						"account": receivable,
						"party_type": "Customer",
						"party": buyer,
						"credit_in_account_currency": 106,
						"reference_type": "Sales Invoice",
						"reference_name": inv.name,
					},
				],
			}
		).insert(ignore_permissions=True)
		je.submit()
		december = sum(r["tax"] for r in liability.liability(self.company, "2026-12-01", "2026-12-31", "WA"))
		self.assertEqual(december, 12)

	def test_the_tax_after_the_discount_is_reported(self):
		"""Review 3 B1: with a discount on the grand total, the report, the ledger and the return
		show the same tax."""
		reg = self.registration("NM").name
		buyer = customer(f"_Test ST Disc {self.suffix}")
		inv = self.invoice(
			buyer,
			"NM",
			amount=100,
			rate=10,
			posting_date="2026-02-25",
			apply_discount_on="Grand Total",
			discount_amount=20,
		)
		tax = flt(sum(flt(t.base_tax_amount_after_discount_amount) for t in inv.taxes), 2)
		self.assertNotEqual(tax, 10)
		lines = liability.liability(self.company, "2026-02-25", "2026-02-25", "NM")
		self.assertEqual(flt(sum(r["tax"] for r in lines), 2), tax)
		self.assertEqual(liability.tie_out(self.company, "2026-02-25", "2026-02-25", [self.tax_account]), tax)
		doc = frappe.get_doc(
			{
				"doctype": "Sales Tax Return",
				"registration": reg,
				"period_start": "2026-02-25",
				"period_end": "2026-02-25",
			}
		).insert(ignore_permissions=True)
		self.assertEqual(flt(doc.tax_collected), tax)

	def test_registrations_and_returns_of_a_state_do_not_overlap(self):
		"""Review 8 finding 2."""
		self.registration("NV", end_date="2026-12-31")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"overlap",
			self.registration,
			"NV",
			start_date="2026-06-01",
			end_date="2026-08-31",
		)
		self.registration("NV", start_date="2027-01-01")

	def test_a_sales_and_use_registration_needs_its_accounts(self):
		"""Review 4 B1."""
		self.assertRaisesRegex(
			frappe.ValidationError, "tax payable accounts", self.registration, "CA", accounts=[]
		)

	def test_the_tie_out_indicator(self):
		"""Review 1 m10: Gray when the totals cannot match (cash basis, a state filter, no accounts)."""
		from usa_compliance.us_sales_tax.report.sales_tax_liability.sales_tax_liability import (
			difference_indicator,
		)

		self.assertEqual(difference_indicator(9, 9, ["A"], None, False), "Green")
		self.assertEqual(difference_indicator(9, 8, ["A"], None, False), "Red")
		self.assertEqual(difference_indicator(9, 8, ["A"], "WA", False), "Gray")
		self.assertEqual(difference_indicator(9, 8, ["A"], None, True), "Gray")

	def test_a_credit_note_is_not_cash(self):
		"""Review 1 B4: on the cash basis, a credit note allocated to the invoice brings no tax; a
		refund paid on a credit note takes its tax back in the month of the refund."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		self.registration("WA", "Cash")
		buyer = customer(f"_Test ST CN {self.suffix}")
		inv = self.invoice(buyer, "WA", amount=200, posting_date="2026-08-05")
		note = frappe.copy_doc(inv)
		note.update(
			{
				"is_return": 1,
				"return_against": inv.name,
				"posting_date": "2026-09-10",
				"due_date": "2026-09-10",
			}
		)
		note.items[0].qty = -1
		note.insert(ignore_permissions=True)
		note.reload()
		note.submit()
		september = [
			r for r in liability.liability(self.company, "2026-09-01", "2026-09-30", "WA") if r["tax"]
		]
		self.assertEqual(september, [])
		paid = self.invoice(buyer, "WA", amount=100, posting_date="2026-10-01")
		pay = get_payment_entry("Sales Invoice", paid.name)
		pay.update({"posting_date": "2026-10-02", "reference_no": "C2", "reference_date": "2026-10-02"})
		pay.insert(ignore_permissions=True)
		pay.submit()
		refund_note = frappe.copy_doc(paid)
		refund_note.update(
			{
				"is_return": 1,
				"return_against": paid.name,
				"update_outstanding_for_self": 1,
				"posting_date": "2026-11-03",
				"due_date": "2026-11-03",
			}
		)
		refund_note.items[0].qty = -1
		refund_note.insert(ignore_permissions=True)
		refund_note.reload()
		refund_note.submit()
		refund = get_payment_entry("Sales Invoice", refund_note.name)
		refund.update({"posting_date": "2026-11-04", "reference_no": "R1", "reference_date": "2026-11-04"})
		refund.insert(ignore_permissions=True)
		refund.submit()
		october = sum(r["tax"] for r in liability.liability(self.company, "2026-10-01", "2026-10-31", "WA"))
		november = sum(r["tax"] for r in liability.liability(self.company, "2026-11-01", "2026-11-30", "WA"))
		self.assertEqual((october, november), (6, -6))

	def test_a_return_with_use_tax_pays_each_payable_account(self):
		"""Review 1 B3, B1: sales tax and use tax of one state; an Accounts Manager files and pays."""
		reg = self.registration(
			"NM", accounts=[{"account": self.tax_account}, {"account": self.use_tax_account}]
		).name
		buyer = customer(f"_Test ST Return2 {self.suffix}")
		self.invoice(buyer, "NM", amount=500, posting_date="2026-05-05")
		supplier = fx.supplier(f"_Test ST Vendor NM {self.suffix}")
		bill = make_bill(self.company, supplier, 1000, posting_date="2026-05-06")
		bank, ledger = fx.company_bank_account(f"_T ST Bank2 {self.suffix}")
		user = fx.make_user("st.manager@example.com", ["Accounts Manager"])
		with patch.object(liability, "use_tax_states", lambda invoices: {pi.name: "NM" for pi in invoices}):
			use_tax.self_assess(bill, rate=5)
			frappe.set_user(user)
			try:
				doc = frappe.get_doc(
					{
						"doctype": "Sales Tax Return",
						"registration": reg,
						"period_start": "2026-05-01",
						"period_end": "2026-05-31",
						"filed_on": "2026-06-15",
					}
				).insert()
				doc.submit()
				entry = frappe.get_doc("Journal Entry", doc.record_payment(bank))
			finally:
				frappe.set_user("Administrator")
		self.assertEqual(
			{(r.account, flt(r.tax)) for r in doc.tax_accounts},
			{(self.tax_account, 30), (self.use_tax_account, 50)},
		)
		rows = {(r.account, flt(r.debit), flt(r.credit)) for r in entry.accounts}
		self.assertEqual(rows, {(self.tax_account, 30, 0), (self.use_tax_account, 50, 0), (ledger, 0, 80)})

	def test_a_return_takes_its_tax_and_records_the_payment(self):
		"""ST-10, ST-05."""
		reg = self.registration(
			"NM", accounts=[{"account": self.tax_account}, {"account": self.use_tax_account}]
		).name
		buyer = customer(f"_Test ST Return {self.suffix}")
		self.invoice(buyer, "NM", amount=1000, posting_date="2026-06-05")
		doc = frappe.get_doc(
			{
				"doctype": "Sales Tax Return",
				"registration": reg,
				"period_start": "2026-06-01",
				"period_end": "2026-06-30",
				"vendor_discount": 5,
			}
		).insert(ignore_permissions=True)
		self.assertEqual((doc.tax_collected, doc.tax_due, str(doc.due_date)), (60, 55, "2026-07-20"))
		self.assertRaisesRegex(frappe.ValidationError, "date the return was filed", doc.submit)
		doc.reload()
		doc.filed_on = "2026-07-15"
		doc.submit()
		bank, ledger = fx.company_bank_account(f"_T ST Bank {self.suffix}")
		self.assertRaisesRegex(frappe.ValidationError, "vendor discount account", doc.record_payment, bank)
		income = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Income", "is_group": 0}
		)
		frappe.db.set_value("Tax Registration", reg, "vendor_discount_account", income)
		entry = frappe.get_doc("Journal Entry", doc.record_payment(bank))
		# Each payable account is cleared by its tax: 55 from the bank, 5 kept as income
		rows = {(r.account, flt(r.debit), flt(r.credit)) for r in entry.accounts}
		self.assertEqual(rows, {(self.tax_account, 60, 0), (ledger, 0, 55), (income, 0, 5)})
		again = frappe.get_doc(
			{
				"doctype": "Sales Tax Return",
				"registration": reg,
				"period_start": "2026-06-15",
				"period_end": "2026-07-15",
			}
		)
		self.assertRaisesRegex(frappe.ValidationError, "overlapping period", again.insert)
		# Review 2 finding 6: a wrong payment is undone, and a cancelled return cancels its payment
		doc.reload()
		doc.undo_payment()
		doc.reload()
		self.assertEqual((doc.status, doc.payment_journal_entry), ("Filed", None))
		self.assertEqual(frappe.db.get_value("Journal Entry", entry.name, "docstatus"), 2)
		second = doc.record_payment(bank, "2026-07-16")
		doc.reload()
		doc.cancel()
		self.assertEqual(frappe.db.get_value("Journal Entry", second, "docstatus"), 2)
		copy = frappe.copy_doc(doc, ignore_no_copy=False)
		self.assertEqual((copy.payment_journal_entry, copy.filed_on, doc.status), (None, None, "Cancelled"))

	def test_the_payment_of_a_return_is_not_tax_of_the_period(self):
		"""Review 2 finding 7: the credits row of a payment does not show in the tie-out."""
		reg = self.registration("NM").name
		buyer = customer(f"_Test ST Credits {self.suffix}")
		self.invoice(buyer, "NM", amount=1000, posting_date="2026-03-05")
		doc = frappe.get_doc(
			{
				"doctype": "Sales Tax Return",
				"registration": reg,
				"period_start": "2026-03-01",
				"period_end": "2026-03-31",
				"credits": 10,
				"filed_on": "2026-04-15",
			}
		).insert(ignore_permissions=True)
		doc.submit()
		bank, _ledger = fx.company_bank_account(f"_T ST Bank4 {self.suffix}")
		before = liability.tie_out(self.company, "2026-04-01", "2026-04-30", [self.tax_account])
		doc.record_payment(bank, "2026-04-20")
		self.assertEqual(
			liability.tie_out(self.company, "2026-04-01", "2026-04-30", [self.tax_account]), before
		)
		doc.reload()
		self.assertEqual(doc.status, "Paid")
		calendar = registration.filing_calendar(self.company, "2026-06-15")
		self.assertIn("2026-06-20", {str(r["date"]) for r in calendar if r["state"] == "NM"})
		self.assertTrue(registration.home_due_dates(self.company, "2026-06-15"))


class TestNexusAndProvider(SalesTaxCase):
	@source("SRC-SST-05")
	def test_the_rules_come_from_the_state_guidance(self):
		"""ST-08: 47 states; Alabama $250,000 in the prior calendar year; New York $500,000 and 100 sales."""
		self.assertEqual(frappe.db.count("Economic Nexus Rule"), 47)
		al = frappe.get_doc("Economic Nexus Rule", "AL")
		self.assertEqual((flt(al.amount_threshold), al.period_rule), (250000, "Previous calendar year"))
		ny = frappe.get_doc("Economic Nexus Rule", "NY")
		self.assertEqual((ny.join, ny.count_threshold), ("and", 101))
		self.assertTrue(
			nexus.exceeds(
				frappe._dict(amount_threshold=100000, amount_comparison=">", count_threshold=200, join="or"),
				50,
				200,
			)
		)
		self.assertFalse(
			nexus.exceeds(
				frappe._dict(amount_threshold=500000, amount_comparison=">", count_threshold=101, join="and"),
				600000,
				50,
			)
		)

	def test_the_tracker_flags_a_state_over_its_threshold(self):
		"""ST-08, US-ST-04: sales into New Mexico reach $100,000 in the previous calendar year."""
		buyer = customer(f"_Test ST Nexus {self.suffix}")
		for state, comparison, period in (
			("NM", ">=", "Previous calendar year"),
			("ID", ">", "Previous or current calendar year"),
		):
			frappe.db.set_value(
				"Economic Nexus Rule",
				state,
				{
					"amount_threshold": 100000,
					"amount_comparison": comparison,
					"count_threshold": 0,
					"join": "",
					"period_rule": period,
					"marketplace_included": 0,
				},
			)
		self.invoice(buyer, "NM", amount=100000, rate=0, posting_date="2025-11-10")
		self.invoice(buyer, "ID", amount=85000, rate=0, posting_date="2026-02-10")
		rows = {r["state"]: r for r in nexus.tracker(self.company, "2026-03-01")}
		registered = rows["NM"]["registered"]
		self.assertEqual(
			(rows["NM"]["status"], rows["NM"]["action"]),
			("Exceeded", "Registered" if registered else "Register now"),
		)
		self.assertEqual((rows["ID"]["status"], rows["ID"]["action"]), ("Near", "Watch"))
		self.assertEqual(nexus.action_of("Exceeded", False), "Register now")
		# Review 5 m5: a rule counts only for a period after it took effect
		frappe.db.set_value("Economic Nexus Rule", "NM", "effective_from", "2026-01-01")
		self.assertNotIn("NM", {r["state"] for r in nexus.tracker(self.company, "2026-03-01")})
		# Review 4 m5: a state whose source states no period is marked as assumed
		frappe.db.set_value("Economic Nexus Rule", "ID", "period_rule", "Not stated")
		rows = {r["state"]: r for r in nexus.tracker(self.company, "2026-03-01")}
		self.assertIn(nexus.ASSUMED, rows["ID"]["period"])

	@source("SRC-SST-05")
	def test_new_york_counts_its_own_sales_tax_quarters(self):
		"""Review 1 m4: the quarters run March to May, June to August, September to November and
		December to February."""
		rule = frappe._dict(state="NY", period_rule="Preceding four sales tax quarters")
		self.assertEqual(
			[(str(a), str(b)) for a, b in nexus.periods(rule, "2026-03-15")], [("2025-03-01", "2026-02-28")]
		)
		self.assertEqual(
			[(str(a), str(b)) for a, b in nexus.periods(rule, "2026-02-10")], [("2024-12-01", "2025-11-30")]
		)

	def test_the_provider_interface_and_the_taxjar_data(self):
		"""ST-09, ST-05, MIG-02: the providers, a manual quote, and the TaxJar data (as the TaxJar
		app keeps it) read only."""
		from usa_compliance.us_sales_tax import taxjar_data

		self.assertEqual(set(provider.providers()) >= {"Manual", "TaxJar"}, True)
		self.assertEqual(
			provider.ManualProvider().quote(self.company, [{"amount": 50}], {}, rate=8)["amount"], 4
		)
		buyer = customer(f"_Test ST TaxJar {self.suffix}")
		taxjar = provider.TaxJarProvider()
		real_get_all = frappe.get_all
		with (
			patch.object(provider.TaxJarProvider, "installed", staticmethod(lambda: True)),
			patch.object(
				provider.frappe,
				"get_all",
				side_effect=lambda doctype, *a, **k: (
					[
						frappe._dict(region_code="WA"),
						frappe._dict(region_code="OH"),
					]
					if doctype == "TaxJar Nexus"
					else real_get_all(doctype, *a, **k)
				),
			),
		):
			self.assertEqual(taxjar.nexus_states(self.company), ["OH", "WA"])
		# The TaxJar app keeps "Wholesale" and the exempt regions OR and WA for the customer
		with patch.object(
			taxjar_data,
			"get_taxjar_exemptions",
			return_value=[{"customer": buyer, "exemption_type": "Wholesale", "states": ["OR", "WA"]}],
		):
			made = taxjar_data.make_certificate_drafts(self.company)
		self.assertEqual(len(made), 1)
		draft = frappe.get_doc("Exemption Certificate", made[0])
		self.assertEqual(
			(draft.reason, draft.received, sorted(r.state for r in draft.states)), ("Resale", 0, ["OR", "WA"])
		)
