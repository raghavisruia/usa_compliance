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
		{
			fieldname: "tax_year",
			label: __("Tax Year"),
			fieldtype: "Int",
			reqd: 1,
			// Form 945 is filed in January for the year before
			default: Number(frappe.datetime.get_today().slice(0, 4)) - 1,
		},
	],
};
