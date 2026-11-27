// OTH-02: Form 5472 Part IV amounts with each foreign related party, for a 25% foreign-owned company.
frappe.query_reports["Related Party Transactions"] = {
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
			fieldname: "year",
			label: __("Year"),
			fieldtype: "Int",
			reqd: 1,
			default: Number(frappe.datetime.get_today().slice(0, 4)),
		},
	],
};
