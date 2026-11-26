// LOC-02: the USPS state code of a US address also sets the State field.
frappe.ui.form.on("Address", {
	us_state_code(frm) {
		if (frm.doc.country === "United States" && frm.doc.us_state_code) {
			frm.set_value("state", frm.doc.us_state_code);
		}
	},
});
