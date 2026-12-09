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
			label: __("As Of"),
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
			label: __("Abandoned Only"),
			fieldtype: "Check",
		},
	],
	onload(report) {
		// The report of a state is the next step: it moves the property to the liability and makes
		// the NAUPA II file
		report.page.add_inner_button(__("Make State Report"), () => {
			const filters = report.get_values() || {};
			frappe.new_doc("Unclaimed Property Report", {
				company: filters.company,
				state: (filters.state || "").toUpperCase() || undefined,
			});
		});
	},
};
