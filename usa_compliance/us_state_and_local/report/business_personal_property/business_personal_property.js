// SL-02: assets in service on January 1 by location and county, cost by year of acquisition.
frappe.query_reports["Business Personal Property"] = {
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
