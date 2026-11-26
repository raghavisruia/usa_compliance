// The full TIN shows only to a Tax Manager, on request (spec section 4.4).
frappe.ui.form.on("Payee Tax Profile", {
	refresh(frm) {
		if (frm.is_new() || !frm.doc.tin_masked || !frappe.user.has_role("Tax Manager")) return;
		frm.add_custom_button(__("Show Full TIN"), () => {
			frappe
				.call({
					method: "usa_compliance.us_payee_tax.payee_tax.get_full_tin",
					type: "GET",
					args: { profile: frm.doc.name },
				})
				.then((r) => {
					frappe.msgprint({
						title: __("Full TIN"),
						message: frappe.utils.escape_html(r.message || ""),
					});
				});
		});
	},
});
