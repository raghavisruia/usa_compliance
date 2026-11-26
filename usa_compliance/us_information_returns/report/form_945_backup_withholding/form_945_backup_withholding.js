frappe.query_reports["Form 945 Backup Withholding"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "tax_year", label: __("Tax Year"), fieldtype: "Int", reqd: 1 },
	],
};
