// PTP-03: "Request W-9s" on the Supplier list, so a 1099 supplier with no profile can be selected.
// The ERPNext settings of the list stay; this adds to their onload.
(() => {
	const settings = (frappe.listview_settings["Supplier"] =
		frappe.listview_settings["Supplier"] || {});
	const core_onload = settings.onload;
	// The company that requests the W-9: the one US company, else the user selects it.
	function with_requester(callback) {
		frappe.db
			.get_list("Company", {
				filters: { country: "United States" },
				fields: ["name"],
				limit: 2,
			})
			.then((rows) => {
				if (rows.length === 1) return callback(rows[0].name);
				frappe.prompt(
					{
						fieldname: "company",
						fieldtype: "Link",
						options: "Company",
						label: __("Requested by"),
						reqd: 1,
						get_query: () => ({ filters: { country: "United States" } }),
					},
					(values) => callback(values.company),
					__("Request W-9s"),
					__("Send")
				);
			});
	}

	settings.onload = function (listview) {
		if (core_onload) core_onload.apply(this, arguments);
		if (
			!(frappe.boot.usa_compliance || {}).payee_tax ||
			!frappe.model.can_create("W-9 Request")
		)
			return;
		listview.page.add_action_item(__("Request W-9s"), () => {
			const names = listview.get_checked_items(true);
			with_requester((company) =>
				frappe
					.call({
						method: "usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request.request_w9s",
						args: { parties: names, party_type: "Supplier", company },
					})
					.then((r) => {
						const { sent, no_email } = r.message;
						let message = __("{0} W-9 requests sent.", [sent.length]);
						if (no_email.length) {
							message +=
								" " +
								__(
									"No email for: {0}. Add an email to each, then request again.",
									[no_email.join(", ")]
								);
						}
						frappe.msgprint({
							title: __("Request W-9s"),
							message: frappe.utils.escape_html(message),
						});
					})
			);
		});
	};
})();
