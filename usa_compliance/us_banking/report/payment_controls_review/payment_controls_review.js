// SEC-04: the yearly review of the payment controls (Nacha fraud monitoring rules).
frappe.query_reports["Payment Controls Review"] = {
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
			fieldname: "from_date",
			label: __("From Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.year_start(),
		},
		{
			fieldname: "to_date",
			label: __("To Date"),
			fieldtype: "Date",
			reqd: 1,
			default: frappe.datetime.year_end(),
		},
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "status" && data && data.status === "Review") {
			value = `<span class="text-ink-amber-7">${value}</span>`;
		}
		// A weak control links to the setting that fixes it
		if (column.fieldname === "fix_label" && data && data.fix_route) {
			const href = encodeURI(data.fix_route);
			value = `<a href="${href}">${frappe.utils.escape_html(data.fix_label)}</a>`;
		}
		return value;
	},
};
