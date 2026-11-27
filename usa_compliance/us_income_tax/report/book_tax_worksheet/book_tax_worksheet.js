// TAX-06, TAX-07: Schedule M-1 and M-2 worksheets.
frappe.query_reports["Book-Tax Worksheet"] = {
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
			fieldname: "tax_year",
			label: __("Tax Year"),
			fieldtype: "Int",
			reqd: 1,
			default: Number(frappe.datetime.get_today().slice(0, 4)) - 1,
		},
	],
};
