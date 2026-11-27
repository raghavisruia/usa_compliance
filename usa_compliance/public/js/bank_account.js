// BNK-04: a party bank account that an ACH return stopped. An Accounts Manager who checked it with
// the party releases it with a reason; a change of its bank details releases it too.
frappe.ui.form.on("Bank Account", {
	refresh(frm) {
		if (
			frm.doc.us_ach_state !== "Returned" ||
			!(frappe.user.has_role("Accounts Manager") || frappe.user.has_role("System Manager"))
		)
			return;
		frm.set_intro(
			__(
				"The bank returned an ACH entry to this account ({0}). No ACH file pays it until its details change or it is released.",
				[frm.doc.us_ach_return_code || ""]
			),
			"red"
		);
		frm.add_custom_button(__("Release after ACH return"), () =>
			frappe.prompt(
				{ fieldname: "reason", fieldtype: "Small Text", label: __("Reason"), reqd: 1 },
				(values) =>
					frappe
						.xcall("usa_compliance.us_banking.returns.release_returned_account", {
							bank_account: frm.doc.name,
							reason: values.reason,
						})
						.then(() => frm.reload_doc()),
				__("Release bank account"),
				__("Release")
			)
		);
	},
});
