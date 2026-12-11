// The US Tax tab of a Supplier or a Shareholder: the full TIN shows only to a Tax Manager, on
// request (spec section 4.4).
for (const doctype of ["Supplier", "Shareholder"]) {
	frappe.ui.form.on(doctype, {
		refresh(frm) {
			if (frm.is_new() || !frm.doc.us_tin_masked || !frappe.user.has_role("Tax Manager")) return;
			frm.add_custom_button(
				__("Show full TIN"),
				() => {
					frappe
						.call({
							method: "usa_compliance.us_payee_tax.payee_tax.get_full_tin",
							type: "GET",
							args: { party_type: frm.doctype, party: frm.doc.name },
						})
						.then((r) => {
							frappe.msgprint({
								title: __("Full TIN"),
								message: frappe.utils.escape_html(r.message || ""),
							});
						});
				},
				__("US Tax")
			);
		},
	});
}
