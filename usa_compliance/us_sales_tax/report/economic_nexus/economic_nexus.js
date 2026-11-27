// ST-08: economic nexus tracker. A state "Exceeded" without a registration needs one.
frappe.query_reports["Economic Nexus"] = {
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
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "action" && data && data.action === "Register now") {
			value = `<span class="text-ink-red-6">${value}</span>`;
		}
		return value;
	},
};
