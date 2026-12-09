// TAX-08: Form 3115 worksheet (section 481(a) adjustment and spread) and section 448(c) test.
frappe.query_reports["Accounting Method Change"] = {
	onload(report) {
		// The year of change that the company recorded, when it has one
		const company = report.get_filter_value("company");
		if (!company) return;
		frappe.db.get_value("Company", company, "us_method_change_year").then(({ message }) => {
			if (message && message.us_method_change_year)
				report.set_filter_value("year_of_change", message.us_method_change_year);
		});
	},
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
			fieldname: "year_of_change",
			label: __("Year of Change"),
			fieldtype: "Int",
			reqd: 1,
			default: Number(frappe.datetime.get_today().slice(0, 4)),
		},
		{
			fieldname: "elect_one_year",
			label: __("Elect a 1-Year Period"),
			fieldtype: "Check",
			description: __(
				"Only for a positive adjustment below the amount of the Form 3115 instructions."
			),
		},
	],
};
