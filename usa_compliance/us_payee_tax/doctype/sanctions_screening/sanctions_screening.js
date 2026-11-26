// PTP-07: a Tax Manager clears a possible match with a reason; payments to the party may go on.
frappe.ui.form.on("Sanctions Screening", {
	refresh(frm) {
		frm.disable_save();
		if (frm.doc.status !== "On hold") return;
		frm.set_intro(
			__(
				"Payments to {0} are on hold until a Tax Manager clears this match with a reason.",
				[frappe.utils.escape_html(frm.doc.party)]
			),
			"orange"
		);
		if (!frappe.user.has_role("Tax Manager")) return;
		frm.add_custom_button(__("Clear match"), () => {
			frappe.prompt(
				{
					fieldname: "reason",
					fieldtype: "Small Text",
					label: __("Why is the listed name not the same party?"),
					reqd: 1,
				},
				({ reason }) =>
					frappe
						.call({
							method: "usa_compliance.us_payee_tax.sanctions.clear_match",
							args: { screening: frm.doc.name, reason },
						})
						.then(() => frm.reload_doc()),
				__("Clear match"),
				__("Clear")
			);
		});
	},
});
