// FA-08: Form 4797 Part III, sections 1245 and 1250, for the assets disposed of in the year.
frappe.query_reports["Form 4797"] = {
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
			default: Number(frappe.datetime.get_today().slice(0, 4)),
		},
		{
			fieldname: "finance_book",
			label: __("Tax Book"),
			fieldtype: "Link",
			options: "Finance Book",
			get_query: () => ({ filters: { is_tax_book: 1 } }),
			description: __("Empty: the federal tax book."),
		},
	],
};
