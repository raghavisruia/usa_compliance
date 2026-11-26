"""Set up the test site of the spec (section 0.8): setup wizard with the company Ridgeline Outfitters Inc.

Run: bench --site usa-compliance.localhost execute usa_compliance.tests.site_setup.setup_test_site
"""

import frappe

COMPANY = "Ridgeline Outfitters Inc"


def setup_test_site():
	if frappe.is_setup_complete():
		print("setup already complete")
		return
	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	setup_complete(
		{
			"language": "English",
			"country": "United States",
			"timezone": "America/Denver",
			"currency": "USD",
			"company_name": COMPANY,
			"company_abbr": "RO",
			"chart_of_accounts": "Standard",
			"fy_start_date": "2026-01-01",
			"fy_end_date": "2026-12-31",
			"setup_demo": 0,
		}
	)
	frappe.db.commit()
	print("setup complete:", frappe.is_setup_complete())
