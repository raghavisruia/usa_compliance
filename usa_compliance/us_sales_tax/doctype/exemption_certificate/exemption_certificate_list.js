// ST-01: the certificates in three views: Needs action (expiring, expired or not received), Valid, All.
frappe.listview_settings["Exemption Certificate"] = {
	add_fields: ["status", "received"],
	get_indicator(doc) {
		if (doc.status === "Not received")
			return [__("Not received"), "orange", "status,=,Not received"];
		if (doc.status === "Expired") return [__("Expired"), "red", "status,=,Expired"];
		if (doc.status === "Expiring") return [__("Expiring"), "orange", "status,=,Expiring"];
		return [__("Valid"), "green", "status,=,Valid"];
	},
	onload(listview) {
		const views = [
			[
				__("Needs action"),
				() =>
					listview.filter_area
						.clear()
						.then(() =>
							listview.filter_area.add([
								[
									"Exemption Certificate",
									"status",
									"in",
									["Expiring", "Expired", "Not received"],
								],
							])
						),
			],
			[
				__("Valid"),
				() =>
					listview.filter_area.clear().then(() =>
						listview.filter_area.add([
							["Exemption Certificate", "status", "=", "Valid"],
							["Exemption Certificate", "received", "=", 1],
						])
					),
			],
			[__("All"), () => listview.filter_area.clear()],
		];
		for (const [label, action] of views)
			listview.page.add_inner_button(label, action, __("View"));
		// MIG-02: drafts from the exemption data of the TaxJar app (read only)
		if (
			frappe.boot.versions &&
			frappe.boot.versions.taxjar_integration &&
			frappe.model.can_create("Exemption Certificate")
		) {
			listview.page.add_inner_button(__("Drafts from TaxJar"), () => {
				const company = frappe.defaults.get_user_default("Company");
				frappe
					.xcall("usa_compliance.us_sales_tax.taxjar_data.make_certificate_drafts", {
						company,
					})
					.then((made) => {
						frappe.ui.toast({
							message: made.length
								? __(
										"{0} certificate drafts made. Add the number, dates and file of each, then mark it received.",
										[made.length]
								  )
								: __("No customer of the TaxJar data waits for a certificate."),
							type: made.length ? "success" : "info",
						});
						listview.refresh();
					});
			});
		}
	},
};
