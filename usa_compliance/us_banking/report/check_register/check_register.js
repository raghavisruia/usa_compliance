// CHK-09: the checks of a bank account by status, with aging and skipped numbers.
frappe.query_reports["Check Register"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "bank_account",
			label: __("Bank Account"),
			fieldtype: "Link",
			options: "Bank Account",
			get_query: () => ({
				filters: {
					company: frappe.query_report.get_filter_value("company"),
					is_company_account: 1,
				},
			}),
		},
		{
			fieldname: "view",
			label: __("Show"),
			fieldtype: "Select",
			options: ["All", "Outstanding", "Cleared", "Stopped", "Stale", "Voided", "Spoiled"],
			default: "All",
		},
		{
			fieldname: "as_on",
			label: __("As On"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
		},
	],
};
