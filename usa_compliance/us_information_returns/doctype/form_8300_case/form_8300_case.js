// OTH-01: the data of the case is filed on the FinCEN BSA E-Filing site
frappe.ui.form.on("Form 8300 Case", {
	refresh(frm) {
		if (frm.doc.status === "Open" && frm.doc.due_on) {
			frm.dashboard.set_headline(
				__(
					"File Form 8300 on the FinCEN BSA E-Filing site by {0}, then enter the date and the BSA ID.",
					[frappe.datetime.str_to_user(frm.doc.due_on)]
				),
				"orange"
			);
		}
	},
});
