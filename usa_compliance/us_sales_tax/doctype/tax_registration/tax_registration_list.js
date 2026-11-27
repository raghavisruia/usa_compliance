// ST-05: the sales tax states of the TaxJar nexus list that have no registration yet.
frappe.listview_settings["Tax Registration"] = {
	onload(listview) {
		if (!(frappe.boot.versions && frappe.boot.versions.taxjar_integration)) return;
		listview.page.add_inner_button(__("States from TaxJar nexus"), () => {
			const company = frappe.defaults.get_user_default("Company");
			frappe
				.call({
					method: "usa_compliance.us_sales_tax.registration.get_nexus_states_to_register",
					args: { company },
					type: "GET",
				})
				.then((r) => {
					const states = r.message || [];
					if (!states.length) {
						frappe.ui.toast({
							message: __("Each state of the TaxJar nexus list has a registration."),
							type: "info",
						});
						return;
					}
					frappe.msgprint({
						title: __("States to register"),
						message: __(
							"The TaxJar nexus list has these states with no registration: {0}.",
							[states.map(frappe.utils.escape_html).join(", ")]
						),
					});
				});
		});
	},
};
