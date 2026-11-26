"""Demo data for a test site: fictitious payees of the UI company for tax year 2026, so that the
1099 workbench shows each status. Run on a site with allow_tests only:

    bench --site <site> execute usa_compliance.tests.demo_data.make_demo_data

All names, TINs and addresses are fictitious (DEC-031 test TINs). The data stays on the site.
"""

import frappe

from usa_compliance.tests.payee_fixtures import (
	give_company_ein_and_address,
	make_bill,
	make_profile,
	make_supplier,
	pay,
)
from usa_compliance.tests.ui_fixtures import US_COMPANY
from usa_compliance.tests.utils import set_area

NEC = "1099-NEC 1a Nonemployee compensation"
ATTORNEY = "1099-MISC 10 Gross proceeds paid to an attorney"
RENTS = "1099-MISC 1 Rents"
CARD_MODE = "Credit Card"
ADDRESS = {"address_line1": "200 Demo Street", "city": "Denver", "state": "CO", "pincode": "80202"}

# name, profile values (None: no profile), [(amount, box, date, mode)]
PAYEES = [
	(
		"Demo Alpine Design LLC",
		{"tin": "04-5550601", **ADDRESS},
		[(2500, NEC, "2026-03-10", None), (2000, NEC, "2026-07-14", None)],
	),
	("Demo Bravo Plumbing", {"tin": "04-5550602", **ADDRESS}, [(1200, NEC, "2026-05-02", None)]),
	("Demo Cedar Legal PC", {"tin": "04-5550603", **ADDRESS}, [(3000, ATTORNEY, "2026-04-20", None)]),
	(
		"Demo Dune Properties",
		{"tin": "04-5550604", **ADDRESS},
		[(1500, RENTS, "2026-02-01", None), (1500, RENTS, "2026-08-01", None)],
	),
	("Demo Ember Consulting", None, [(2500, NEC, "2026-06-05", None)]),
	(
		"Demo Fjord Photo",
		{"tin": "123-55-0605", "tin_type": "SSN", "legal_name": "Mary Ann Fjord", **ADDRESS},
		[(2200, NEC, "2026-09-09", None)],
	),
	(
		"Demo Granite Studio GmbH",
		{
			"form": "W-8BEN-E",
			"tin": None,
			"tin_type": None,
			"signed_on": "2026-01-05",
			"w8_country": "Germany",
			"address_line1": "Musterstrasse 1",
			"city": "Berlin",
			"state": "Berlin",
			"pincode": "10115",
			"income_code_1042s": "12 Other royalties (for example, copyright, software, broadcasting, endorsement payments)",
			"ch3_exemption_code": "04 Exempt or reduced withholding under tax treaty",
		},
		[(6000, NEC, "2026-05-15", None)],
	),
	("Demo Harbor Supplies", {"tin": "04-5550607", **ADDRESS}, [(5000, NEC, "2026-04-04", CARD_MODE)]),
]


def make_demo_data():
	if not frappe.conf.allow_tests:
		frappe.throw("Demo data runs only on a site with allow_tests.", title="USA Compliance demo data")
	from usa_compliance.us_payee_tax import withholding

	set_area("enable_payee_tax", True)
	withholding.setup_withholding()
	give_company_ein_and_address(US_COMPANY, "04-5550009")
	frappe.db.set_value("Mode of Payment", CARD_MODE, "us_payment_kind", "Card or payment processor")
	made = []
	for name, profile, payments in PAYEES:
		if frappe.db.exists("Supplier", name):
			continue
		make_supplier(name, email=f"{frappe.scrub(name)}@example.com")
		if profile is not None:
			make_profile(name, **{"legal_name": name, **profile})
		for amount, box, date, mode in payments:
			bill = make_bill(US_COMPANY, name, amount, posting_date=date)
			item = frappe.get_all("Purchase Invoice Item", {"parent": bill}, pluck="name")[0]
			frappe.db.set_value("Purchase Invoice Item", item, "us_1099_box", box)
			payment = pay(bill, posting_date=date)
			if mode:
				payment.mode_of_payment = mode
			payment.insert(ignore_permissions=True)
			payment.submit()
		made.append(name)
	frappe.db.commit()  # nosemgrep
	return made
