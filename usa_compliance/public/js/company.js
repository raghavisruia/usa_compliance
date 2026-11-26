// LOC-04: the full EIN shows only to a Tax Manager, on request.
frappe.ui.form.on("Company", {
	refresh(frm) {
		if (frm.doc.country !== "United States" || !frm.doc.us_ein_masked) return;
		if (!frappe.user.has_role("Tax Manager")) return;
		frm.add_custom_button(__("Show EIN"), () => {
			frappe
				.call({
					method: "usa_compliance.us_locale.get_company_ein",
					args: { company: frm.doc.name },
					type: "GET",
				})
				.then((r) =>
					frappe.msgprint({
						title: __("EIN"),
						message: frappe.utils.escape_html(r.message),
					})
				);
		});
	},
});
