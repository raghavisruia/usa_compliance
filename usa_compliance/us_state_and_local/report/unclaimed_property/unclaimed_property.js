// SL-01: outstanding checks and customer credits by state, with the date each is presumed abandoned.
frappe.query_reports["Unclaimed Property"] = {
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
			fieldname: "on_date",
			label: __("As of"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.get_today(),
		},
		{
			fieldname: "state",
			label: __("State"),
			fieldtype: "Data",
			description: __("The 2-letter code. Empty: all states."),
		},
		{
			fieldname: "only_reportable",
			label: __("Only presumed abandoned"),
			fieldtype: "Check",
		},
	],
};
