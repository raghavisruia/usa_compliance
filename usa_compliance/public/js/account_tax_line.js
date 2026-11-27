// TAX-02: an account maps to a line of its company's federal return.
frappe.ui.form.on("Account", {
	setup(frm) {
		frm.set_query("us_tax_line", () => ({
			query: "usa_compliance.us_income_tax.tax_lines.get_tax_line_query",
			filters: { company: frm.doc.company },
		}));
	},
});
