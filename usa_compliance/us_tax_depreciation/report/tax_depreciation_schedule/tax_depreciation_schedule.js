// FA-02 to FA-06, FA-11, FA-12: the tax depreciation of each asset in a tax year.
frappe.query_reports["Tax Depreciation Schedule"] = {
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
