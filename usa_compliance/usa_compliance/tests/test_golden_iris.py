"""US-INF-05: the IRIS CSV of 3 payees equals the golden file built from the IRS template.

The expected rows are written by hand below, one value for each column that the template
guidelines ask for; the golden file is those rows in the column order of the template. The template
of tax year 2026 is not posted (owner step X12): the columns are those of TY2025, and the sidecar
says PROVISIONAL.
"""

import csv
import io
import os

import frappe
from frappe.tests import IntegrationTestCase

from usa_compliance.tests.payee_fixtures import (
	give_company_ein_and_address,
	make_profile,
	make_supplier,
	payee_company,
)
from usa_compliance.tests.utils import set_area, source
from usa_compliance.us_information_returns import filing
from usa_compliance.us_payee_tax import withholding

GOLDEN = os.path.join(
	os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
	"tests",
	"golden",
	"2026",
	"iris_1099_nec.csv",
)
PAYEES = [
	("_Test Golden Alpha", "04-5550101", "2500.00"),
	("_Test Golden Bravo", "04-5550102", "3100.50"),
	("_Test Golden Charlie", "04-5550103", "12000.00"),
]
# The payer: the test company with the address of give_company_ein_and_address.
PAYER = {
	"Form Type": "1099-NEC",
	"Tax Year": "2026",
	"Payer TIN Type": "EIN",
	"Payer Taxpayer ID Number": "04-5550009",
	"Payer Name Type": "B",
	"Payer Business or Entity Name Line 1": "Test Payee Tax Co",
	"Payer Country": "US",
	"Payer Address Line 1": "100 Test Plaza",
	"Payer City/Town": "Denver",
	"Payer State/Province/Territory": "CO",
	"Payer ZIP/Postal Code": "80202",
	# Guidelines column R: "D" for Domestic; column S: 10 digits, 1231231234.
	"Payer Phone Type": "D",
	"Payer Phone": "3035550100",
}


def expected_row(i, name, tin, amount):
	return {
		**PAYER,
		"Recipient TIN Type": "EIN",
		"Recipient Taxpayer ID Number": tin,
		"Recipient Name Type": "B",
		"Recipient Business or Entity Name Line 1": f"{name[1:]} LLC",
		"Recipient Country": "US",
		"Recipient Address Line 1": f"{i} Test Way",
		"Recipient City/Town": "Denver",
		"Recipient State/Province/Territory": "CO",
		"Recipient ZIP/Postal Code": "80202",
		"Form Account Number": f"TESTREC{i}",
		# Guidelines column AK: "Y" for checked or "N" for unchecked.
		"2nd TIN Notice": "N",
		# TY2025 template: box 1a of tax year 2026 goes in "Box 1" (PROVISIONAL, X12).
		"Box 1 - Nonemployee Compensation": amount,
		"Box 4 - Federal income tax withheld": "0.00",
	}


class TestGoldenIris(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company = payee_company()
		set_area("enable_payee_tax", True)
		withholding.setup_withholding()
		give_company_ein_and_address(cls.company, "04-5550009")

	@source("SRC-IRS-90", "SRC-IRS-01")
	def test_csv_equals_the_golden_file(self):
		year = filing.filing_year(self.company, 2026, create=True)
		year.db_set("payer_tin", "04-5550009")
		records = []
		for i, (name, tin, amount) in enumerate(PAYEES, 1):
			supplier = make_supplier(name)
			profile = make_profile(
				supplier,
				tin=tin,
				address_line1=f"{i} Test Way",
				city="Denver",
				state="CO",
				pincode="80202",
				legal_name=f"{name} LLC",
			)
			record = filing.make_record(
				year,
				{
					"party": supplier,
					"form": "1099-NEC",
					"profile": profile,
					"amounts": {"1a": float(amount)},
					"withheld": 0.0,
				},
			)
			frappe.db.set_value(filing.RECORD, record, "record_id", f"TESTREC{i}")
			records.append(frappe.get_doc(filing.RECORD, record))
		text, provisional = filing.csv_text(records, "1099-NEC", 2026, self.company)
		self.assertTrue(provisional)
		self.assertEqual(filing.missing_required(text, "1099-NEC", 2026), [])

		with open(GOLDEN, newline="") as fh:
			golden = fh.read()
		columns = next(csv.reader(io.StringIO(golden)))
		tpl, _provisional = filing.template("1099-NEC", 2026)
		self.assertEqual(columns, [c["name"] for c in tpl["columns"]])
		by_hand = [
			[expected_row(i, *payee).get(column, "") for column in columns]
			for i, payee in enumerate(PAYEES, 1)
		]
		self.assertEqual(list(csv.reader(io.StringIO(golden)))[1:], by_hand)
		self.assertEqual(text, golden)
