// PAY-01: the lines of the file and the Journal Entry of the run
frappe.ui.form.on("Payroll Journal Import", {
	refresh(frm) {
		if (frm.doc.journal_entry) {
			frm.add_custom_button(__("Journal Entry"), () =>
				frappe.set_route("Form", "Journal Entry", frm.doc.journal_entry)
			);
		}
		frm.set_query("provider_map", () => ({ filters: { company: frm.doc.company } }));
	},
});
